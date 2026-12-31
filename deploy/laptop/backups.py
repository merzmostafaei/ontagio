#!/usr/bin/env python3
"""The backup of this computer and the page "Settings" of Ontagio. Runs as root, only for a moment, started by systemd or ontagio-laptop.

Ontagio may not touch timers or backups. It only writes down two things (/run/ontagio/backup.json): the time of the daily backup, and when somebody
pressed "make one now". Here both are checked, and nothing else in that file counts: no folder, no command, nothing to delete or put back.
What happened goes to /var/lib/ontagio-backup/state.json, which holds no secret.

  backups.py wish                 reads what Ontagio wants
  backups.py start | ok FILE | failed WORD        what a backup did"""
import contextlib
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

WANTED = Path("/run/ontagio/backup.json")
STATE = Path("/var/lib/ontagio-backup/state.json")
DROP_IN = Path("/etc/systemd/system/ontagio-laptop-backup.timer.d/time.conf")
ENV = Path("/etc/ontagio-server/laptop.env")
DATA = Path("/var/lib/ontagio")
NAME = "ontagio-laptop-backup"
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
FILE = re.compile(r"ontagio-[0-9]{8}-[0-9]{6}-data\.age")
WORDS = ("no_disk", "failed")
FRESH = 600             # a press older than this is not obeyed any more


def run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read_wanted():
    """(time, moment of the press) or None. The file belongs to Ontagio, so it is not trusted: no link, no pipe, not large."""
    try:
        with os.fdopen(os.open(WANTED, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None
            w = json.loads(f.read(4096))
        if isinstance(w["time"], str) and TIME.fullmatch(w["time"]) and type(w["ask"]) is int:
            return w["time"], w["ask"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


@contextlib.contextmanager
def state():
    """The state, to change. Two of us never write at the same time."""
    STATE.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd = os.open(STATE.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            s = json.loads(STATE.read_text())
            s = s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            s = {}
        s.setdefault("since", int(time.time()))
        yield s
        part = STATE.with_suffix(".part")
        part.write_text(json.dumps(s))
        part.chmod(0o644)
        os.replace(part, STATE)
    finally:
        os.close(fd)


def disks(path):
    """The real disks under a folder, also below encryption. Not the number of the file system: with btrfs one disk has several."""
    source = run("findmnt", "-nvo", "SOURCE", "-T", str(path)).strip()
    return {n for n, _, kind in (x.partition(" ") for x in run("lsblk", "-snlo", "NAME,TYPE", source).splitlines()) if kind.strip() == "disk"} if source.startswith("/dev/") else set()


def saved(s, file):
    here, there = disks(DATA), disks(file.parent)
    s.update(ok=int(file.stat().st_mtime), size=file.stat().st_size, folder=str(file.parent), same_disk=bool(here & there) if here and there else None)


def newest():
    """The newest daily backup that is already there."""
    try:
        folder = Path([x for x in ENV.read_text().splitlines() if x.startswith("BACKUP_FOLDER=")][-1].partition("=")[2])
        return max((f for f in folder.iterdir() if FILE.fullmatch(f.name)), key=lambda f: f.name, default=None)
    except (OSError, IndexError):
        return None


def wish():
    w = read_wanted()
    with state() as s:
        if "ok" not in s and (f := newest()):
            saved(s, f)
        at = w[0] if w else s.get("time", "03:30")
        press = bool(w) and w[1] != s.get("ask") and 0 <= time.time() - w[1] < FRESH
        if press:
            s["ask"] = w[1]
        text = f"# Written by Ontagio: the time was chosen on the page Settings.\n[Timer]\nOnCalendar=\nOnCalendar=*-*-* {at}:00\n"
        if not DROP_IN.exists() or DROP_IN.read_text() != text:
            DROP_IN.parent.mkdir(mode=0o755, exist_ok=True)
            DROP_IN.write_text(text)
            DROP_IN.chmod(0o644)
            run("systemctl", "daemon-reload")
            run("systemctl", "try-restart", NAME + ".timer")
        s["time"] = at
    if press:
        run("systemctl", "start", "--no-block", NAME + ".service")


def main(args):
    if args == ["wish"]:
        return wish()
    if args == ["start"]:
        with state() as s:
            s["running"] = int(time.time())
    elif len(args) == 2 and args[0] == "ok":
        with state() as s:
            saved(s, Path(args[1]))
            s.update(tried=int(time.time()), why="", running=0)
    elif len(args) == 2 and args[0] == "failed" and args[1] in WORDS:
        with state() as s:
            s.update(tried=int(time.time()), why=args[1], running=0)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    os.umask(0o022)
    main(sys.argv[1:])
