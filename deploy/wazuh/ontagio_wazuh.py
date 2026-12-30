#!/usr/bin/env python3
"""Ontagio intake for Wazuh 4.x: reads the manager's alerts.json and sends only recognised facts. Python 3.9+, no packages.
It uses the Ontagio agent (folder agent/ of this repository, or ontagio_agent.py beside it).

    python3 ontagio_wazuh.py wazuh.json            run
    python3 ontagio_wazuh.py wazuh.json --show     print what the last alerts would send, and send nothing

What is sent: kind of event, time, service, remote address, port, and the Wazuh agent's name if "send_agent_names" is true.
Log text, user names and commands never leave. Alerts without a translation are only counted, on this machine.

"central": true in the settings: this Wazuh belongs to Ontagio itself and runs on the same computer. Then only changed system files,
possible malicious programs and a Wazuh agent that stopped are handed over, each with the tunnel address of its machine, and Ontagio finds the service.
Each alert also carries a few words for the Wazuh page: see for_page().

Another product: write a function like translate() and give it to main().
"""
import collections
import datetime
import glob
import ipaddress
import json
import os
import re
import sys
import time

sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agent"))
import ontagio_agent as oa  # noqa: E402

ALERTS = "/var/ossec/logs/alerts/alerts.json"
COUNT_EVERY = 3600

# --- Wazuh alert -> event. Groups and rule numbers were read in the ruleset of Wazuh 4.14.12.
FAILED = {"authentication_failed", "authentication_failures", "invalid_login"}
# Faults of the ssh server itself (5728, 5738, 5755), and the second report of a sign-in that its own program also logs.
IGNORED = {"5728", "5738", "5755", "pam", "access_control"}
# kind, service ("" = see PROGRAMS), a mark the alert must have ("" = none), and one of these marks. The first match wins.
# The marks of an alert are its rule number, its rule groups and its decoder.
TABLE = (
    ("ssh.accepted", "ssh", "sshd", {"authentication_success"}),
    ("ssh.failed", "ssh", "sshd", FAILED),
    ("sip.failed", "asterisk", "asterisk", FAILED | {"6250", "6251", "6252", "6254", "6257"}),
    ("service.down", "wazuh-agent", "ossec", {"504", "506"}),
    ("service.up", "wazuh-agent", "ossec", {"501", "503"}),
    ("port.new", "host", "ossec", {"533"}),
    ("disk.high", "disk", "", {"low_diskspace"}),
    ("service.down", "", "", {"3333", "12109", "50120", "50521"}),
    ("service.up", "", "", {"50121"}),
    ("service.failed_start", "", "", {"40703"}),
    ("signin.refused", "", "", FAILED),
    ("service.error", "", "", {"system_error", "service_availability", "6203", "40704"}),
)
# rule group: service name shown in Ontagio
PROGRAMS = {"nginx": "nginx", "apache": "apache", "web": "web", "mysql_log": "mysql", "postgresql_log": "postgresql",
            "postfix": "postfix", "dovecot": "dovecot", "named": "dns", "asterisk": "asterisk", "vsftpd": "ftp",
            "proftpd": "ftp", "wordpress": "wordpress", "nextcloud": "nextcloud", "windows": "windows"}
WITH_ADDRESS = {"ssh.accepted", "ssh.failed", "sip.failed", "signin.refused"}
# Only for "central". Rule numbers of syscheck (550 changed, 553 deleted, 554 new; 594-598 the Windows registry) and rootcheck (510).
MACHINE = (("file.changed", {"550", "553", "554", "594", "597", "598"}), ("malware.suspected", {"510"}),
           ("service.down", {"504", "506"}), ("service.up", {"501", "503"}))           # the Wazuh agent of that machine
SYSTEM_PLACES = re.compile(r"(?:/(?:etc|usr|bin|sbin|boot|Library)/|[A-Za-z]:\\(?:windows|programdata)\\|HKEY_)", re.I)      # no names of people in there
LISTENING = re.compile(r"^(tcp|udp)6? (\S+):(\d{1,5}) ", re.M)


def part(d, *keys):
    """A nested value, or None when anything on the way is not an object."""
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def address(v):
    """A clean IP address, or "". Asterisk may write it with its port."""
    if not isinstance(v, str) or len(v) > 60 or "%" in v:
        return ""
    for text in (v, v.rpartition(":")[0].strip("[]")):
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            continue
    return ""


def when(v):
    """The alert's time; now if it is missing, unreadable or in the future."""
    now = time.time()
    try:
        return min(now, datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%S.%f%z").timestamp())
    except (TypeError, ValueError, OverflowError):
        return now


def new_port(alert):
    """The lowest public port in the new `netstat` list that is not in the one before."""
    def ports(text):
        return {(proto, int(port)) for proto, local, port in LISTENING.findall(text)
                if not local.startswith("127.") and local != "::1" and 0 < int(port) < (65536 if proto == "tcp" else 10000)}
    before, now = alert.get("previous_log"), alert.get("full_log")
    if not isinstance(before, str) or not isinstance(now, str):
        return None
    return min((port for _, port in ports(now) - ports(before)), default=None)


def marks_of(alert):
    groups = part(alert, "rule", "groups")
    found = [part(alert, "rule", "id"), *(groups if isinstance(groups, list) else []),
             part(alert, "decoder", "name"), part(alert, "decoder", "parent")]
    return {m for m in found if isinstance(m, str)}


def translate(alert):
    """One alert as {kind, service, ts, src_ip, host, data}, or None if Ontagio has no word for it."""
    marks = marks_of(alert)
    if marks & IGNORED:
        return None
    for kind, service, needed, any_of in TABLE:
        if marks & any_of and (not needed or needed in marks):
            break
    else:
        return None
    data = {}
    if kind == "port.new":
        data["port"] = new_port(alert)
        if not data["port"]:
            return None                                             # a port was closed, or is not public
    source = part(alert, "data", "srcip") or part(alert, "data", "win", "eventdata", "ipAddress")
    return {"kind": kind, "service": service or next((name for g, name in PROGRAMS.items() if g in marks), "server"),
            "ts": when(alert.get("timestamp")), "src_ip": address(source) if kind in WITH_ADDRESS else "",
            "host": part(alert, "agent", "name"), "data": data}


def of_machine(alert):
    """For "central": {kind, service, ts, src_ip, machine, data}, or None."""
    number, machine, page = part(alert, "rule", "id"), address(part(alert, "agent", "ip")), for_page(alert)
    kind = next((k for k, numbers in MACHINE if number in numbers), ONLY_SHOWN if page else None)
    if not kind or not machine:
        return None
    path = part(alert, "syscheck", "path")
    data = {"reason": path[:80]} if kind == "file.changed" and isinstance(path, str) and SYSTEM_PLACES.match(path) else {}
    return {"kind": kind, "service": "wazuh-agent" if kind.startswith("service.") else "files", "ts": when(alert.get("timestamp")), "src_ip": "", "machine": machine, "data": data, "alert": page}


# Titles that Wazuh itself wrote, without a word of the machine in them: its rules 500 to 599, except "Syscheck Audit: ...".
OWN_RULES, NOT_FIXED = range(500, 600), "Syscheck Audit"
ONLY_SHOWN = "wazuh.other"


def for_page(alert):
    """What the Wazuh page of Ontagio shows: rule, level, title, a system path and which properties changed. Never the log line, contents or users."""
    number, level, title = part(alert, "rule", "id"), part(alert, "rule", "level"), part(alert, "rule", "description")
    if not isinstance(number, str) or not re.fullmatch(r"[0-9]{1,7}", number) or type(level) is not int:
        return None
    about = next((k for k, numbers in (("file", MACHINE[0][1]), ("malware", MACHINE[1][1]), ("agent", {"501", "503", "504", "505", "506"})) if number in numbers), "other")
    if int(number) not in OWN_RULES or not isinstance(title, str) or title.startswith(NOT_FIXED):
        title = label(alert)
    elif about == "malware" and isinstance(part(alert, "data", "title"), str):
        title = part(alert, "data", "title")                        # "Trojaned version of file detected.", from Wazuh's own list
        if re.search(r"['\"]|/(?!dev\b)", title):
            title = part(alert, "rule", "description")
    path = part(alert, "syscheck", "path") or part(alert, "data", "file")
    changed = part(alert, "syscheck", "changed_attributes")
    return {"about": about, "rule": int(number), "level": level, "title": title[:160], "path": path[:200] if isinstance(path, str) and (SYSTEM_PLACES.match(path) or path.startswith("/dev/")) else "",
            "changed": [x for x in changed if isinstance(x, str) and re.fullmatch(r"[a-z0-9_]{1,20}", x)][:20] if isinstance(changed, list) else []}


def label(alert):
    """Groups and number of an alert, safe to print."""
    groups = part(alert, "rule", "groups")
    words = [*(groups[:3] if isinstance(groups, list) else []), part(alert, "rule", "id")]
    return " ".join(w for w in words if isinstance(w, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", w)) or "no rule"


class Intake(oa.Agent):
    """The agent's queue, state file and sending, with an alert file as its only source."""

    def __init__(self, config, state_path, translate=translate):
        super().__init__(config, state_path)
        self.central = config.get("central") is True
        translate = of_machine if self.central else translate
        self.path_in, self.translate = config.get("alerts_file", ALERTS), translate
        self.skipped, self.counted = collections.Counter(), time.time()

    def lines(self):
        """New lines, a limited part each time."""
        out, problem, _ = self.tail(self.path_in, self.room())
        self.watch(self.path_in, "wazuh", problem)
        return out

    def rotated(self, path, old):
        """Wazuh keeps the old file as YEAR/Month/ossec-alerts-DD.json."""
        folder = glob.escape(os.path.dirname(os.path.abspath(path)))
        return next((p for p in glob.glob(folder + "/*") + glob.glob(folder + "/*/*/*.json") if oa.inode(p) == old[0]), None)

    def read_logs(self):
        self.more = self.room() <= 0
        for _, _, line in [] if self.more else self.lines():
            if not line:
                continue
            try:
                alert = json.loads(line)
                if not isinstance(alert, dict):
                    raise ValueError("not an object")
                e = self.translate(alert)
            except Exception:                                       # whatever is in a line, the next one must be read
                self.skip("unreadable")
                continue
            host = e and self.host(e)
            # Without a name (and not "central", where the address says it), "back" from one machine would close the ticket of another one.
            if not e or e["kind"] == "service.up" and not host and not self.central:
                self.skip(label(alert))
                continue
            before = len(self.queue)
            self.add(e["kind"], e["service"] + (f"@{host}" if host else ""), e["src_ip"], e["ts"], "alert:" + line, **e["data"])
            if self.central and len(self.queue) > before:
                self.queue[-1].update({k: e[k] for k in ("machine", "alert") if e[k]})

    def host(self, e):
        name = e.get("host")
        ok = self.c.get("send_agent_names") is True and isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,45}", name)
        return name if ok else ""

    def skip(self, what):
        self.skipped[what if what in self.skipped or len(self.skipped) < 500 else "others"] += 1

    def print_skipped(self):
        for what, n in self.skipped.most_common():
            print(f"not sent: {n} x {what}", file=sys.stderr, flush=True)
        self.skipped.clear()
        self.counted = time.time()

    def send(self, msg):
        return oa.ask(self.c, "/ingest/wazuh", {"events": msg["events"], "reads": self.path_in not in self.state.get("unread", {})}, self.c["key"]) if self.central else super().send(msg)

    def message(self):
        self.read_logs()
        if time.time() - self.counted > COUNT_EVERY:
            self.print_skipped()
        return {"version": oa.VERSION, "snapshot": {"host": self.c.get("name", "wazuh")}, "events": self.queue[:400]}


def main(translate=translate):
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        config = json.load(f)
    if "--show" in sys.argv:
        a = Intake(config, os.devnull + ".none", translate)
        try:
            st = os.stat(a.path_in)
        except OSError as exc:
            sys.exit(f"cannot read {a.path_in}: {exc.strerror}")
        a.state["files"] = {a.path_in: [st.st_ino, max(0, st.st_size - oa.MAX_READ)]}
        print(json.dumps(a.message(), indent=1))
        a.print_skipped()
        return
    oa.check_url(config["url"])
    os.umask(0o077)
    Intake(config, config.get("state", os.path.splitext(sys.argv[1])[0] + ".state.local.json"), translate).forever()


if __name__ == "__main__":
    main()
