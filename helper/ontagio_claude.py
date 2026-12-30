#!/usr/bin/env python3
"""Lets Ontagio ask your own Claude Code. It runs as you, on the computer where Ontagio runs. Python 3.9 or newer, nothing to install.

    python3 ontagio_claude.py connect    once: opens Ontagio in your browser, where you allow it. Then it starts by itself whenever you sign in
    python3 ontagio_claude.py run        works in this window until you stop it (Ctrl+C)
    python3 ontagio_claude.py setup      instead of connect, if you have a key of Ontagio: asks for it

For each question of Ontagio it starts your unchanged `claude` program once: no tools, no MCP servers, none of your settings or hooks, one fixed form
of answer. It never reads, copies or sends your Claude login, and it only talks to Ontagio on this computer. It writes no question and no answer down."""
import getpass
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

HERE = ("localhost", "127.0.0.1", "::1")
KEY = re.compile(r"ontagio-helper\.[0-9]{1,15}\.[0-9]{1,15}\.[A-Za-z0-9_-]{43}")
CODE = re.compile(r"[A-Z0-9]{8}")
MODEL = re.compile(r"claude-[a-z0-9-]{1,60}")
# What your claude program gets from your environment. An API key that is set there is left out: this way is only for your own sign-in.
PASS_ON = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "CLAUDE_CONFIG_DIR",
           "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS")
UNIT = """[Unit]
Description=Lets Ontagio ask your own Claude Code

[Service]
ExecStart={python} -B {file} run
Restart=on-failure
RestartSec=30
RestartPreventExitStatus=3

[Install]
WantedBy=default.target
"""


class Stop(Exception):
    """Ends the program; the text is for the person."""


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def settings_file():
    return config_dir() / "ontagio/claude.json"


def find_claude():
    return shutil.which("claude") or shutil.which("claude", path=str(Path.home() / ".local/bin"))


def need_claude():
    claude = find_claude()
    if not claude:
        raise Stop("The program `claude` was not found. Install Claude Code, sign in there, and try again.")
    return claude


def own_env():
    return {k: os.environ[k] for k in PASS_ON if k in os.environ}


def signed_in(claude):
    """Only yes or no; `claude` itself knows the rest."""
    try:
        p = subprocess.run([claude, "auth", "status"], env=own_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
        a = json.loads(p.stdout)
        return isinstance(a, dict) and a.get("loggedIn") is True
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def connect(port):
    claude = need_claude()
    if not signed_in(claude):
        print("First sign in to Claude. Claude Code opens its own page for that.", flush=True)
        try:
            subprocess.run([claude, "auth", "login"], env=own_env())
        except OSError:
            pass
        if not signed_in(claude):
            raise Stop("Claude Code is not signed in. Open `claude`, sign in there, and try again.")
    s = {"host": "127.0.0.1", "port": port, "key": ""}
    try:
        status, pair = post(s, "/helper/pair", {}, 30)
        if status != 200 or not CODE.fullmatch(pair["code"]):
            raise Stop("Ontagio cannot connect a helper now. Try again in some minutes.")
        address = f"http://localhost:{port}/#claude={pair['code']}"
        print(f"Allow it in your browser. The code there must be:  {pair['code'][:4]}-{pair['code'][4:]}\nIf no page opens: {address}", flush=True)
        try:
            webbrowser.open(address)
        except (webbrowser.Error, OSError):
            pass
        key, end = "", time.monotonic() + pair["seconds"]
        while not key:
            if status != 200 or time.monotonic() > end:
                raise Stop("Nobody allowed it in time. Start this again.")
            time.sleep(1)
            status, got = post(s, "/helper/paired", {"code": pair["code"], "secret": pair["secret"]}, 30)
            key = got.get("key", "")
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise Stop("Ontagio does not answer on this computer. Is it running?") from None
    if not KEY.fullmatch(key):
        raise Stop("Ontagio gave no valid key. Start this again.")
    save(port, key, claude)
    if always():
        print("Connected. The helper runs now, and starts by itself whenever you sign in to this computer. You can close this window.")
    else:
        print("Connected. The helper runs in this window: leave it open.", flush=True)
        run()


def always():
    """Starts the helper with every sign-in of this person, and now. False if this computer cannot do that."""
    unit = write_unit()
    try:
        return bool(unit) and all(subprocess.run(["systemctl", "--user", *do], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode == 0
                                  for do in (["daemon-reload"], ["enable", unit.name], ["restart", unit.name]))
    except (OSError, subprocess.TimeoutExpired):
        return False


def write_unit():
    if not sys.platform.startswith("linux") or not shutil.which("systemctl"):
        return None
    unit = config_dir() / "systemd/user/ontagio-claude.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(UNIT.format(python=sys.executable, file=Path(__file__).absolute()), encoding="utf-8")
    return unit


def setup(port):
    claude = need_claude()
    key = (getpass.getpass("Key that Ontagio showed (it stays invisible): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    if not KEY.fullmatch(key):
        raise Stop("That is not a key of Ontagio. It begins with ontagio-helper. Never type a login or a key of Claude here.")
    file = save(port, key, claude)
    print(f"Saved, readable only by you: {file}\nStart it now:            {sys.executable} -B {Path(__file__).absolute()} run")
    if write_unit():
        print("Or start it always when you sign in:   systemctl --user daemon-reload && systemctl --user enable --now ontagio-claude")


def save(port, key, claude):
    file = settings_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_name("claude.json.part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump({"host": "127.0.0.1", "port": port, "key": key, "claude": claude}, f)
    part.replace(file)
    return file


def settings():
    try:
        s = json.loads(settings_file().read_text(encoding="utf-8"))
        host, port, key, claude = s["host"], s["port"], s["key"], s["claude"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("It is not connected yet. Start this program with the word: connect") from None
    if host not in HERE or not isinstance(port, int) or not isinstance(key, str) or not KEY.fullmatch(key) or not isinstance(claude, str):
        raise Stop("The settings file is not right: only Ontagio on this computer is allowed. Run setup again.")
    return s


def post(s, path, body, seconds):
    """(status, answer). A plain connection to this computer: no proxy and no redirect."""
    con = http.client.HTTPConnection(s["host"], s["port"], timeout=seconds)
    try:
        con.request("POST", path, json.dumps(body).encode(), {"Authorization": "Bearer " + s["key"], "Content-Type": "application/json"})
        r = con.getresponse()
        raw = r.read(1024 * 1024)
        return r.status, json.loads(raw) if r.status == 200 else {}
    finally:
        con.close()


def why(text):
    """One fixed word for what went wrong. The text itself stays here: it may hold your e-mail address."""
    text = text.lower()
    if any(w in text for w in ("/login", "log in", "logged in", "sign in", "authenticat", "oauth", "credential")):
        return "signed_out"
    if any(w in text for w in ("usage limit", "limit reached", "rate limit", "hit your", "quota", "too many requests")):
        return "quota"
    return "claude_failed"


def whole(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def ask(claude, text, seconds):
    """What goes back to Ontagio: {"said", "tokens_in", "tokens_out"} or {"error": a fixed word}."""
    try:
        q = json.loads(text)
        model, system, user, schema = q["model"], q["system"], q["user"], json.dumps(q["schema"])
        if not all(isinstance(x, str) for x in (model, system, user)) or not MODEL.fullmatch(model) or system.startswith("-") or "\0" in system:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return {"error": "claude_failed"}
    command = [claude, "-p", "--model", model, "--system-prompt", system, "--json-schema", schema, "--output-format", "json", "--tools", "", "--strict-mcp-config",
               "--safe-mode", "--setting-sources", "", "--no-session-persistence"]
    with tempfile.TemporaryDirectory(prefix="ontagio-claude-") as empty:          # an empty folder, so there is nothing around to read
        try:
            p = subprocess.Popen(command, cwd=empty, env=own_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError:
            return {"error": "claude_missing"}
        try:
            out, err = p.communicate(user.encode(), timeout=seconds)
        except subprocess.TimeoutExpired:
            return {"error": "timeout"}
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
    try:
        a = json.loads(out)
        if not isinstance(a, dict):
            raise ValueError
    except (ValueError, RecursionError):
        return {"error": why((out + err).decode("utf-8", "replace"))}
    if p.returncode or a.get("is_error"):
        return {"error": why(str(a.get("result")) + err.decode("utf-8", "replace"))}
    form, u = a.get("structured_output"), a.get("usage") if isinstance(a.get("usage"), dict) else {}
    said = json.dumps(form, ensure_ascii=False) if isinstance(form, dict) else a.get("result")
    if not isinstance(said, str) or not said:
        return {"error": "claude_failed"}
    return {"said": said, "tokens_in": sum(whole(u.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")), "tokens_out": whole(u.get("output_tokens"))}


def run():
    s, wait, down = settings(), 5, False
    print("Waiting for questions of Ontagio. Stop with Ctrl+C.", flush=True)
    while True:
        try:
            status, job = post(s, "/helper/next", {}, 60)
            if status == 401:
                raise Stop("Ontagio does not accept this key any more. Connect it again: start this program with the word connect.")
            if status != 200:
                raise OSError
            if down:
                print("Ontagio answers again.", flush=True)
            wait, down = 5, False
            if "id" not in job:
                continue
            result = ask(s["claude"], job["question"], max(1, min(300, int(job["seconds"]))))
            print("One question: " + result.get("error", "answered"), flush=True)
            post(s, "/helper/answer", {"id": job["id"], **result}, 30)
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            if not down:
                print("Ontagio does not answer on this computer. Trying again.", flush=True)
            down = True
            time.sleep(wait)
            wait = min(60, wait * 2)


def main(args):
    port = 8090
    if len(args) == 3 and args[1] == "--port" and args[2].isdecimal() and 0 < int(args[2]) < 65536:
        port, args = int(args[2]), args[:1]
    if args not in (["connect"], ["setup"], ["run"]):
        print(__doc__)
        return 2
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise Stop("Start this as yourself, not as root and not with sudo.")
    {"connect": lambda: connect(port), "setup": lambda: setup(port), "run": run}[args[0]]()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Stop as exc:
        print(exc, file=sys.stderr)
        sys.exit(3)
    except KeyboardInterrupt:
        sys.exit(0)
