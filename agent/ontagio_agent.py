#!/usr/bin/env python3
"""Ontagio agent: reads this server's logs and state, and sends only recognised facts. Python 3.9+, no packages.

    python3 ontagio_agent.py agent.json            run
    python3 ontagio_agent.py agent.json --show     print one message and send nothing

Raw log lines, user names and session ids never leave this server. What is sent: the kind of event, the time, the
service, the remote address, open ports, disk/CPU/memory use, and what you declare in agent.json.
It only reads; it cannot change anything here and takes no orders from Ontagio.
"""
import hashlib
import json
import os
import platform
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.1.1"
MAX_QUEUE = 5000
KEEP_FREE = 500                 # of the queue, for what is not read from a log
MAX_LINES = 5000                # of all logs in one round
MAX_READ = 4 * 1024 * 1024      # the same in bytes; also the longest line
SECONDS = 20                    # for one journal
ROUND_SECONDS = 40              # for all of them, so that signs of life keep coming

# --- log lines -> events. A remote person controls parts of these lines (user names, SIP headers), so the address is
# --- taken only from the place where the program itself writes it.
SSH_FAILED = re.compile(r"^Failed \S+ for .* from (\S+) port \d+(?: ssh2.*)?$")
SSH_CLOSED = re.compile(r"^Connection (?:closed|reset) by (?:authenticating|invalid) user .* (\S+) port \d+ \[preauth\]$")
SSH_ACCEPTED = re.compile(r"^Accepted \S+ for .* from (\S+) port \d+ ssh2(?:: .*)?$")
SIP_FAILED = re.compile(r"failed for '([^']+)' \(callid: ")
LAB = re.compile(r"\b(INFO|WARNING|ERROR|CRITICAL) lab\.\w+ (.*)$")


def parse_ssh(line):
    m = SSH_FAILED.match(line) or SSH_CLOSED.match(line)
    if m:
        return "ssh.failed", m.group(1)
    m = SSH_ACCEPTED.match(line)
    return ("ssh.accepted", m.group(1)) if m else None


def parse_asterisk(line):
    found = SIP_FAILED.findall(line)
    if not found:
        return None
    # More than one match: somebody wrote a false one into a header. Count it, without an address.
    return "sip.failed", found[0].rsplit(":", 1)[0].strip("[]") if len(found) == 1 else ""


def parse_lab(line):
    m = LAB.search(line)
    if not m:
        return None
    level, text = m.groups()
    if text.startswith("sign-in refused"):
        return "signin.refused", ""
    if text.startswith("start user="):
        return "session.start", ""
    if text.startswith("end user="):
        return "session.end", ""
    if re.match(r"machine \S+ (failed to start|was not ready)", text):
        return "service.failed_start", ""
    return ("service.error", "") if level in ("ERROR", "CRITICAL") else None


PARSERS = {"ssh": parse_ssh, "asterisk": parse_asterisk, "lab": parse_lab}


def run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def stream(cmd, seconds):
    """The lines of a program while it writes them. OSError (TimeoutError after `seconds`) says what went wrong, after the lines that did come."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err)
        try:
            rest, skip, end = b"", False, time.monotonic() + seconds
            while True:
                left = end - time.monotonic()
                if left <= 0 or not select.select([p.stdout], [], [], left)[0]:
                    raise TimeoutError(f"{cmd[0]} did not finish in {seconds} seconds")
                block = os.read(p.stdout.fileno(), 65536)
                if not block:
                    break
                *whole, rest = (rest + block).split(b"\n")
                for line in whole:
                    if not skip:
                        yield line
                    skip = False
                if len(rest) > MAX_READ:                            # one endless line: skip it
                    rest, skip = b"", True
            try:
                code = p.wait(max(1, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                raise TimeoutError(f"{cmd[0]} did not finish in {seconds} seconds") from None
            if code:
                err.seek(0)
                raise OSError(f"{cmd[0]} ended with {code}: {err.read(200).decode('utf-8', 'replace').strip()}")
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.wait()


def inode(path):
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


def part(f, ino, pos, limit, size):
    """(lines, position after them, is there more). At most `limit` whole lines and about `size` bytes of an open file."""
    f.seek(pos)
    block, out, begin = f.read(size), [], pos
    full = len(block) == size
    if b"\n" not in block:                                          # one line longer than our share is still a line
        block += f.read(MAX_READ - len(block))
        block = block[:block.find(b"\n") + 1 or None]
    end = block.rfind(b"\n") + 1
    if not end and len(block) == MAX_READ:                          # one endless line: skip it
        end = len(block)
    for line in block[:end].splitlines(keepends=True):
        if len(out) == limit:
            return out, pos, True
        out.append((f"{ino}:{pos}:{hashlib.sha256(line).hexdigest()[:16]}", None, line.decode("utf-8", "replace").rstrip()))
        pos += len(line)
    return out, pos, full and pos > begin


class Agent:
    def __init__(self, config, state_path):
        self.c, self.path = config, state_path
        try:
            with open(state_path, encoding="utf-8") as f:
                self.state = json.load(f)
        except FileNotFoundError:
            self.state = {}
        self.queue = self.state.setdefault("queue", [])
        self.cpu, self.more, self.problems = None, False, {}       # more: a log has lines that we have not read yet
        self.turn = 0

    def save(self):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(self.path)))      # mode 0600
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.state, f)
        os.replace(tmp, self.path)

    def add(self, kind, service, src_ip="", ts=None, key=None, **data):
        self.state["n"] = self.state.get("n", 0) + 1
        seed = key or f"{time.time_ns()}:{self.state['n']}"
        self.queue.append({"uid": hashlib.sha256(seed.encode()).hexdigest()[:32], "kind": kind, "service": service,
                           "ts": ts or time.time(), "src_ip": src_ip, "data": data})
        del self.queue[:-MAX_QUEUE]

    # --- logs. Each round reads a limited part, and never more than there is room for: what is not read yet waits in the log
    # --- itself. `state` holds how far we are, together with the events that came of it, so nothing is lost and nothing skipped.
    def read_logs(self):
        """Room, bytes and time are divided among the logs still to be read, so a flood in one never hides another; what a quiet log
        leaves goes to those after it. Each round begins with another log, and the first journal of a round may take its full time."""
        self.more, logs = False, self.c.get("logs", [])
        start = self.turn % len(logs) if logs else 0
        logs, self.turn = logs[start:] + logs[:start], self.turn + 1
        size, end, first = MAX_READ, time.monotonic() + ROUND_SECONDS, True
        for i, s in enumerate(logs):
            name, rest = s.get("journal") or s["file"], len(logs) - i
            room = self.room()
            if room <= 0:
                self.more = True
                break
            limit, share = max(1, room // rest), max(1, size // rest)
            if "journal" in s:
                left = (end - time.monotonic()) / sum("journal" in x for x in logs[i:])
                lines, problem, used = self.journal(s["journal"], limit, share, SECONDS if first else max(.1, min(SECONDS, left)))
                first = False
            else:
                lines, problem, used = self.tail(s["file"], limit, share)
            size -= used
            self.watch(name, s["service"], problem)
            for key, ts, line in lines:
                hit = PARSERS[s["parser"]](line)
                if hit:
                    self.add(hit[0], s["service"], hit[1], ts, f"{name}:{key}")

    def room(self):
        return min(MAX_LINES, MAX_QUEUE - KEEP_FREE - len(self.queue))

    def watch(self, name, service, problem):
        """A log that cannot be read must not look like a quiet one: a line in our own log, and from the third time in a row a ticket.
        Logs of the same service share the ticket. problem None: not known this time, so nothing changes."""
        if problem is None:
            return
        bad = self.state.setdefault("unread", {})
        if problem:
            bad[name] = bad.get(name, 0) + 1
            if problem != self.problems.get(name):
                print(f"cannot read {name}: {problem}", file=sys.stderr, flush=True)
            self.problems[name] = problem
            if bad[name] == 3:
                self.add("service.down", f"log: {service}")
        elif name in bad:
            print(f"can read {name} again", file=sys.stderr, flush=True)
            same = [s.get("journal") or s["file"] for s in self.c.get("logs", []) if s["service"] == service]
            if bad.pop(name) >= 3 and not any(bad.get(n, 0) >= 3 for n in same):
                self.add("service.up", f"log: {service}")
            self.problems.pop(name, None)

    def journal(self, unit, limit, most, seconds):
        """(lines, problem, bytes read). The position moves with every line, so whatever ends the reading, the next round goes on from there."""
        cursors = self.state.setdefault("cursors", {})
        where = ["--after-cursor", cursors[unit]] if unit in cursors else ["-n", "1"]
        out, first, n, size, moved, problem, late = [], unit not in cursors, 0, 0, False, "", False
        source = stream(["journalctl", "-u", unit, "-o", "json", "--no-pager", *where], seconds)
        try:
            for raw in source:
                n, size = n + 1, size + len(raw)
                try:
                    j = json.loads(raw)
                    at, message = int(j["__REALTIME_TIMESTAMP"]) / 1e6, j.get("MESSAGE")
                    cursors[unit], moved = str(j["__CURSOR"]), True
                    if not first and isinstance(message, str):
                        out.append((cursors[unit], at, message))
                except (ValueError, KeyError, TypeError):
                    problem = "journalctl wrote something that is not a journal entry"
                if n >= limit or size >= most:
                    break
        except OSError as exc:
            problem, late = str(exc), isinstance(exc, TimeoutError)
        finally:
            source.close()
        # Slow or interrupted, but further than before: not a problem, only more to read.
        self.more = self.more or moved and (n >= limit or size >= most or bool(problem))
        if late and seconds < SECONDS and not moved:                # it did not have its full time; that comes when it is the first
            problem = None
        return out, "" if moved else problem, size

    def tail(self, path, limit, most=MAX_READ):
        """(lines, problem, bytes read). After a rotation the rest of the old file comes first."""
        files, out, used = self.state.setdefault("files", {}), [], 0
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                old = files.get(path)
                if old is None:                                     # first time: only what comes from now on
                    files[path] = [st.st_ino, st.st_size]
                    return out, "", 0
                rotated = self.rotated(path, old) if old[0] != st.st_ino else None
                if rotated:
                    with open(rotated, "rb") as g:
                        out, pos, more = part(g, old[0], old[1], limit, most)
                    used = pos - old[1]
                    if more:
                        files[path], self.more = [old[0], pos], True
                        return out, "", used
                pos = old[1] if old[0] == st.st_ino and old[1] <= st.st_size else 0        # rotated or emptied
                if len(out) < limit and used < most:
                    begin = pos
                    lines, pos, more = part(f, st.st_ino, pos, limit - len(out), most - used)
                    out, used, self.more = out + lines, used + pos - begin, self.more or more
                else:
                    self.more = True
                files[path] = [st.st_ino, pos]
        except OSError as exc:
            return out, exc.strerror or "error", used
        return out, "", used

    def rotated(self, path, old):
        """Where the file that we were reading is now, or None."""
        return path + ".1" if inode(path + ".1") == old[0] else None

    # --- state of the server
    def ports(self):
        found = {}
        for line in run("ss", "-H", "-tulnp").splitlines():
            p = line.split()
            if len(p) < 5:
                continue
            address, _, port = p[4].rpartition(":")
            if not port.isdigit():
                continue
            local = address.strip("[]").split("%")[0]
            name = re.search(r'\(\("([^"]+)"', line)
            key = (p[0], int(port))
            public = not (local.startswith("127.") or local == "::1")
            before = found.get(key, {})
            found[key] = {"port": int(port), "proto": p[0], "process": name.group(1) if name else before.get("process", ""),
                          "public": public or before.get("public", False)}
        return [found[k] for k in sorted(found, key=lambda k: (k[1], k[0]))]

    def check_ports(self, ports):
        # High UDP ports come and go with calls and DNS questions, so only TCP and low UDP ports are compared.
        now = {f"{p['proto']}/{p['port']}": p for p in ports if p["public"] and (p["proto"] == "tcp" or p["port"] < 10000)}
        known = self.state.get("ports")
        if known is not None:
            for key in now.keys() - set(known):
                self.add("port.new", "host", port=now[key]["port"], process=now[key]["process"])
        if now or known is None:
            self.state["ports"] = sorted(set(known or []) | set(now))

    def check_services(self):
        out, before = [], self.state.setdefault("services", {})
        for s in self.c.get("services", []):
            if "url" in s:
                try:
                    with urllib.request.urlopen(s["url"], timeout=5) as r:
                        up = r.status < 500
                except urllib.error.HTTPError as exc:
                    up = exc.code < 500
                except (OSError, ValueError):
                    up = False
            else:
                up = run("systemctl", "is-active", s["unit"]).strip() == "active"
            if up != before.get(s["name"], True):
                self.add("service.up" if up else "service.down", s["name"])
            before[s["name"]] = up
            out.append({"name": s["name"], "up": up})
        names = {s["name"] for s in out}
        return out + [{"name": s["service"], "up": None} for s in self.c.get("logs", []) if s["service"] not in names]

    def load(self):
        out = {}
        try:
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:9]]
            idle, total = v[3] + v[4], sum(v)
            if self.cpu and total > self.cpu[1]:
                out["cpu"] = round(100 * (1 - (idle - self.cpu[0]) / (total - self.cpu[1])))
            self.cpu = (idle, total)
            with open("/proc/meminfo") as f:
                m = {k: int(r.split()[0]) for k, r in (line.split(":") for line in f)}
            out["ram"] = round(100 * (1 - m["MemAvailable"] / m["MemTotal"]))
        except (OSError, KeyError, ValueError):
            pass
        return {k: min(100, max(0, x)) for k, x in out.items()}

    def snapshot(self):
        disks, full = [], self.state.setdefault("full", [])
        for mount in self.c.get("disks", ["/"]):
            try:
                u = shutil.disk_usage(mount)
            except OSError:
                continue
            percent = round(100 * u.used / (u.used + u.free))
            disks.append({"mount": mount, "percent": percent})
            if percent >= 90 and mount not in full:
                self.add("disk.high", mount, percent=percent)
                full.append(mount)
            elif percent < 85 and mount in full:
                full.remove(mount)
        ports = self.ports()
        self.check_ports(ports)
        return {"host": self.c.get("name") or platform.node(), "os": f"{platform.system()} {platform.release()}", **self.load(),
                "disks": disks, "ports": ports, "services": self.check_services(),
                "location": self.c.get("location"), "destinations": self.c.get("destinations", [])}

    # --- sending
    def message(self):
        self.read_logs()
        snap = self.snapshot()
        return {"version": VERSION, "snapshot": snap, "events": self.queue[:400]}

    def send(self, msg):
        req = urllib.request.Request(self.c["url"].rstrip("/") + "/ingest", json.dumps(msg).encode(),
                                     {"Authorization": "Bearer " + self.c["token"], "Content-Type": "application/json"})
        with OPENER.open(req, timeout=15) as r:
            json.load(r)

    def step(self):
        """One round. State is saved first, so a crash repeats events (the server drops doubles) and loses none."""
        msg = self.message()
        self.save()
        while True:
            self.send(msg)
            del self.queue[:len(msg["events"])]
            self.save()
            if not self.queue:
                return
            msg = {"version": VERSION, "events": self.queue[:400]}

    def forever(self):
        problem = None
        while True:
            behind = False
            try:
                self.step()
                behind = self.more
                if problem:
                    print("connected again", file=sys.stderr, flush=True)
                problem = None
            except (OSError, ValueError) as exc:
                if str(exc) != problem:
                    problem = str(exc)
                    print(f"cannot send, will keep trying: {problem}", file=sys.stderr, flush=True)
            time.sleep(1 if behind else max(5, self.c.get("every_seconds", 15)))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None             # the token must not follow a redirect


OPENER = urllib.request.build_opener(NoRedirect)


def check_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")):
        sys.exit("agent.json: url must start with https:// (http only for this same machine)")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        config = json.load(f)
    for s in config.get("logs", []):
        if s.get("parser") not in PARSERS:
            sys.exit(f"agent.json: parser must be one of {', '.join(PARSERS)}")
    if "--show" in sys.argv:
        a = Agent(config, os.devnull + ".none")
        a.load()
        time.sleep(0.5)
        print(json.dumps(a.message(), indent=1, ensure_ascii=False))
        return
    check_url(config["url"])
    os.umask(0o077)
    a = Agent(config, config.get("state", os.path.splitext(sys.argv[1])[0] + ".state.local.json"))
    a.forever()


if __name__ == "__main__":
    main()
