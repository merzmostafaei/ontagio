#!/usr/bin/env python3
"""Lets Ontagio ask your own Claude Code. It runs as you, on the computer where Ontagio runs. Python 3.9 or newer, nothing to install.

    python3 ontagio_claude.py setup      once: asks for the key that Ontagio showed you
    python3 ontagio_claude.py run        works until you stop it (Ctrl+C)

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
from pathlib import Path

HERE = ("localhost", "127.0.0.1", "::1")
KEY = re.compile(r"ontagio-helper\.[0-9]{1,15}\.[0-9]{1,15}\.[A-Za-z0-9_-]{43}")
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


def setup(port):
    claude = find_claude()
    if not claude:
        raise Stop("The program `claude` was not found. Install Claude Code, sign in there, and try again.")
    key = (getpass.getpass("Key that Ontagio showed (it stays invisible): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    if not KEY.fullmatch(key):
        raise Stop("That is not a key of Ontagio. It begins with ontagio-helper. Never type a login or a key of Claude here.")
    file = settings_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_name("claude.json.part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump({"host": "127.0.0.1", "port": port, "key": key, "claude": claude}, f)
    part.replace(file)
    print(f"Saved, readable only by you: {file}\nStart it now:            {sys.executable} -B {Path(__file__).absolute()} run")
    if sys.platform.startswith("linux") and shutil.which("systemctl"):
        unit = config_dir() / "systemd/user/ontagio-claude.service"
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(UNIT.format(python=sys.executable, file=Path(__file__).absolute()), encoding="utf-8")
        print("Or start it always when you sign in:   systemctl --user daemon-reload && systemctl --user enable --now ontagio-claude")


def settings():
    try:
        s = json.loads(settings_file().read_text(encoding="utf-8"))
        host, port, key, claude = s["host"], s["port"], s["key"], s["claude"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("There is no key yet. Run this program with the word: setup") from None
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
            p = subprocess.Popen(command, cwd=empty, env={k: os.environ[k] for k in PASS_ON if k in os.environ}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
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
                raise Stop("Ontagio does not accept this key any more. Make a new one there (Team > Model and cost) and run setup again.")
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
    if args not in (["setup"], ["run"]):
        print(__doc__)
        return 2
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise Stop("Start this as yourself, not as root and not with sudo.")
    setup(port) if args == ["setup"] else run()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Stop as exc:
        print(exc, file=sys.stderr)
        sys.exit(3)
    except KeyboardInterrupt:
        sys.exit(0)
