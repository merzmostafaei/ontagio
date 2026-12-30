"""One installation of Ontagio for a test: a data folder, a settings file and a PostgreSQL cluster of its own."""
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from ontagio import pg

SERVER = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def new_service(c, name="host", logs=({"from": "ssh"},), **more):
    """Adds a service and lets its machine sign in, as the installer does. {"id", "token": its own key, "command"}, or the error."""
    r = await c.post("/api/services", json={"name": name, "system": "linux", "logs": list(logs), **more}, headers={"X-Ontagio": "1"})
    out = await r.json()
    if r.status != 200:
        return out
    key = "ont_" + secrets.token_urlsafe(32)
    r = await c.post("/enroll", json={"token": re.search(r"--token (\S+)", out["command"]).group(1), "key": key, "version": "test", "system": "linux"})
    assert r.status == 200, await r.text()
    return out | {"token": key}


class Home:
    """A data folder and a settings file, as one installation has them."""
    def __init__(self, folder):
        self.folder = folder
        self.env = {**os.environ, "ONTAGIO_DATA": str(folder), "ONTAGIO_CONFIG": str(folder / "settings.local.json"), "ONTAGIO_PG_FAST": "1", "ONTAGIO_NO_DOWNLOADS": "1"}
        self.env.pop("ONTAGIO_DB", None)

    def start(self, *args, stdin=subprocess.DEVNULL):
        return subprocess.Popen([sys.executable, "-m", "ontagio", *map(str, args)], cwd=SERVER, env=self.env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, start_new_session=True)

    def run(self, *args, ok=True, text=None):
        """text: what a person would type."""
        p = self.start(*args, stdin=subprocess.DEVNULL if text is None else subprocess.PIPE)
        try:
            out = p.communicate(text, timeout=40)[0]
        finally:
            if p.poll() is None:
                p.kill()
        assert (p.returncode == 0) == ok, out
        return out

    def postmaster(self):
        f = self.folder / "pg" / "postmaster.pid"
        return int(f.read_text().split()[0]) if f.exists() else None

    def cluster(self, monkeypatch):
        monkeypatch.setenv("ONTAGIO_CONFIG", self.env["ONTAGIO_CONFIG"])
        return pg.Cluster(self.folder, fast=True)


@pytest.fixture(scope="module")
def home():
    h = Home(Path(tempfile.mkdtemp(prefix="ontagio-test-", dir="/dev/shm" if os.path.isdir("/dev/shm") else None)))
    yield h
    h.run("stop")
    left = h.postmaster()
    shutil.rmtree(h.folder)
    assert left is None
