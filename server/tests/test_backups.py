"""The daily backup of a laptop: what Ontagio asks for, what the root side believes of it, and the alert. No real backup and no systemd here."""
import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from ai_world import api, w            # noqa: F401

from ontagio import backups, config, duties

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("laptop_backups", REPO / "deploy/laptop/backups.py")
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)
NOW = int(time.time())


@pytest.fixture
def laptop(w, tmp_path):          # noqa: F811
    """Company one is the owner's."""
    b = w.ctx.backups
    b.cfg = {"state": str(tmp_path / "state.json"), "wanted": str(tmp_path / "wanted.json")}
    w.con.execute("INSERT INTO internal_account(org_id,user_id) SELECT org_id,id FROM users WHERE email='a@one.test'")
    w.b, w.wanted = b, lambda: json.loads((tmp_path / "wanted.json").read_text())
    w.says = lambda **s: (tmp_path / "state.json").write_text(json.dumps({"since": NOW, "folder": "/var/backups/ontagio", "same_disk": True, "size": 5} | s))
    w.tick = lambda: backups.tick(w.ctx)
    w.found = lambda: w.con.execute("SELECT severity,stage,count,hint FROM tickets WHERE rule='backup_missing' ORDER BY id").fetchall()
    return w


async def test_only_the_owner_sees_and_changes_it(laptop):
    w = laptop          # noqa: F811
    w.says(ok=NOW)
    await w.tick()
    s = (await w.s())["backups"]
    assert (s["state"], s["at"], s["mine"], s["same_disk"], s["running"]) == ("", "03:30", True, True, False) and w.wanted() == {"time": "03:30", "ask": 0}
    assert await w.do("backups", action="time", at="22:15") == (200, {}) and w.wanted() == {"time": "22:15", "ask": 0}
    for bad in ("24:00", "3:30", "03:30\n", "03:30:00", "", None, 5, "*:*"):
        assert (await w.do("backups", action="time", at=bad))[1] == {"error": "bad_time"}
    assert (await w.do("backups", action="delete"))[0] == 400
    assert (await w.do("backups", action="now"))[0] == 200 and abs(w.wanted()["ask"] - time.time()) < 5 and w.wanted()["time"] == "22:15"
    assert (await w.do("backups", action="now"))[1] == {"error": "wait_a_little"} and (await w.s())["backups"]["running"]
    other = await w.client("b@two.test")
    assert (await (await other.get("/api/state")).json())["backups"] is None
    r = await other.post("/api/backups", json={"action": "now"}, headers={"X-Ontagio": "1"})
    assert r.status == 404 and w.con.execute("SELECT count(*) FROM backup_wishes").fetchone()[0] == 1


async def test_without_an_internal_account_only_a_single_company_is_the_owner(laptop):
    w = laptop          # noqa: F811
    w.con.execute("UPDATE internal_account SET ended_at=now()")
    await w.tick()
    assert w.b.owner is None and (await w.s())["backups"] is None
    w.con.execute("UPDATE orgs SET deactivated_at=now() WHERE id=2")
    await w.tick()
    assert w.b.owner == 1


async def test_nothing_happens_where_there_is_no_such_backup(w):          # noqa: F811
    await backups.tick(w.ctx)
    assert (await w.s())["backups"] is None and (await w.do("backups", action="now"))[0] == 404


async def test_a_failure_opens_one_alert(laptop):
    w = laptop          # noqa: F811
    w.says()
    await w.tick()
    assert w.found() == [] and (await w.s())["backups"]["state"] == "none"           # just installed
    w.says(ok=NOW - 90000, tried=NOW - 3600, why="no_disk")
    await w.tick()
    await w.tick()
    assert w.found() == [("medium", "L2", 1, "")] and (await w.s())["backups"]["state"] == "no_disk"
    n = (await w.s())["tickets"][0]["number"]
    assert (await w.do(f"tickets/{n}", action="resolved"))[0] == 200
    await w.tick()
    assert len(w.found()) == 1                       # a person closed it: not again for the same failure
    w.says(ok=NOW - 90000, tried=NOW - 60, why="failed")
    await w.tick()
    assert len(w.found()) == 2
    w.says(ok=NOW, tried=NOW)
    await w.tick()
    assert w.found()[1] == ("medium", "L2", 1, "recovered")


async def test_late_only_after_some_patience(laptop):
    w = laptop          # noqa: F811
    w.says(ok=NOW - 3 * 86400, tried=NOW - 3 * 86400)
    await w.tick()
    assert w.found() == []                           # the laptop was off: it makes its backup first
    w.b.late_since -= backups.PATIENCE
    await w.tick()
    await w.tick()
    assert w.found() == [("medium", "L2", 1, "")]


async def test_the_manager_reads_words_and_no_folder(laptop):
    w = laptop          # noqa: F811
    w.says(ok=NOW - 7200, tried=NOW, why="failed", folder="/media/secret")
    await w.tick()
    about = duties.about_lead(await _facts(w))
    assert about["backup_of_ontagio_itself"] == {"state": "failed", "hours_since_last_good": 2.0, "on_the_same_disk_as_the_data": True} and "secret" not in json.dumps(about)
    assert w.b.about(2) is None


async def _facts(w):          # noqa: F811
    async with w.ctx.db.tenant(1) as con:
        return await duties.lead_facts(con, 1, w.ctx.runner.about_backup(1))


@pytest.mark.parametrize("text", ["", "[]", "5", '{"ok":"x"}', '{"ok":-1}', '{"ok":true}', "[" * 100000])
def test_a_broken_state_is_no_state(tmp_path, text):
    (tmp_path / "s").write_text(text)
    assert backups.read(tmp_path / "s") is None
    (tmp_path / "s").write_text('{"why":"<b>","same_disk":"yes"}')
    assert backups.read(tmp_path / "s")["why"] == "" and backups.read(tmp_path / "s")["same_disk"] is None


# --- the side that runs as root
@pytest.fixture
def root_side(tmp_path, monkeypatch):
    calls = []
    for name, path in (("WANTED", "wanted"), ("STATE", "state/state.json"), ("DROP_IN", "timer.d/time.conf"), ("ENV", "laptop.env"), ("DATA", "data")):
        monkeypatch.setattr(kit, name, tmp_path / path)
    out = {"findmnt": "/dev/x1\n", "lsblk": "x1 part\nx  disk\n"}
    monkeypatch.setattr(kit, "run", lambda *a: calls.append(a) or out.get(a[0], ""))
    kit.calls, kit.out = calls, out
    return tmp_path


def wants(tmp, at="21:00", ask=0):
    (tmp / "wanted").write_text(json.dumps({"time": at, "ask": ask}))
    kit.calls.clear()
    kit.main(["wish"])
    return [a[1:] for a in kit.calls if a[0] == "systemctl"]


def test_the_time_and_one_backup_for_one_press(root_side):
    timer, start = [("daemon-reload",), ("try-restart", "ontagio-laptop-backup.timer")], [("start", "--no-block", "ontagio-laptop-backup.service")]
    assert wants(root_side) == timer and "OnCalendar=\nOnCalendar=*-*-* 21:00:00\n" in kit.DROP_IN.read_text()
    assert wants(root_side) == [] and kit.STATE.stat().st_mode & 0o777 == 0o644
    t = int(time.time())
    assert wants(root_side, ask=t) == start and wants(root_side, ask=t) == []
    assert wants(root_side, ask=t - 700) == [] and wants(root_side, ask=t + 900) == []           # old, or from a wrong clock
    assert wants(root_side, at="05:00") == timer


@pytest.mark.parametrize("bad", ['{"time":"21:00\\nExecStart=x","ask":0}', '{"time":"99:00","ask":0}', '{"time":"21:00","ask":"1"}', '{"time":"21:00","ask":true}', "[]", "x", "[" * 9000])
def test_a_strange_wish_changes_nothing(root_side, bad):
    wants(root_side)
    before = kit.DROP_IN.read_text()
    (root_side / "wanted").write_text(bad)
    kit.calls.clear()
    kit.main(["wish"])
    assert kit.DROP_IN.read_text() == before and not [a for a in kit.calls if a[0] == "systemctl"]
    (root_side / "wanted").unlink()
    (root_side / "wanted").symlink_to("/etc/passwd")
    assert kit.read_wanted() is None
    (root_side / "wanted").unlink()
    os.mkfifo(root_side / "wanted")
    assert kit.read_wanted() is None


def test_what_a_backup_did(root_side):
    folder = root_side / "b"
    folder.mkdir()
    f = folder / "ontagio-20261230-033000-data.age"
    f.write_text("12345")
    (folder / "ontagio-20261231-033000-data.age.part").write_text("x")
    kit.ENV.write_text(f"# x\nBACKUP_FOLDER={folder}\n")
    kit.main(["wish"])
    s = lambda: backups.read(kit.STATE)           # noqa: E731  what is written there, the page understands
    assert s()["ok"] == int(f.stat().st_mtime) and s()["size"] == 5 and s()["same_disk"] is True and s()["folder"] == str(folder)
    kit.main(["start"])
    assert s()["running"]
    kit.main(["failed", "no_disk"])
    assert s()["why"] == "no_disk" and s()["ok"] and not s()["running"]
    kit.main(["ok", str(f)])
    assert s()["why"] == "" and s()["tried"]
    kit.out["findmnt"] = "tmpfs\n"
    kit.main(["ok", str(f)])
    assert s()["same_disk"] is None
    with pytest.raises(SystemExit):
        kit.main(["failed", "rm -rf"])


def test_the_script_tells_how_the_daily_backup_ended(tmp_path):
    """The real trap of ontagio-laptop.sh, with stand-ins for the rest."""
    text = (REPO / "deploy/laptop/ontagio-laptop.sh").read_text()
    trap = text[text.index("WHY=failed\n"):text.index("folder() {")]
    part = text[text.index("    backup-daily)\n") + len("    backup-daily)\n"):text.index("    backup)\n")].rstrip().removesuffix(";;")
    head = 'set -eu\ntell() { echo "tell $*"; }\nclean() { :; }\ndie() { exit 1; }\ntake_lock() { :; }\n'
    for folder, data, want in (("/media/none/x", "FILE=f", ["tell start", "tell failed no_disk"]), (tmp_path, "die", ["tell start", "tell failed failed"]), (tmp_path, "FILE=f", ["tell start", "tell ok f"])):
        r = subprocess.run(["sh", "-c", f"{head}{trap}folder() {{ echo '{folder}'; }}\nencrypted_data() {{ {data}; }}\n{part}"], capture_output=True, text=True)
        assert r.stdout.split("\n")[:-1] == want and (r.returncode == 0) == (want[-1] == "tell ok f"), r.stderr


def test_the_script_finds_the_program_that_tells():
    """common.sh points HERE at deploy/server, so only KIT leads to backups.py."""
    line = next(x for x in (REPO / "deploy/laptop/ontagio-laptop.sh").read_text().splitlines() if x.startswith("tell() {"))
    assert '"$KIT/backups.py"' in line and (REPO / "deploy/laptop/backups.py").is_file()


def test_the_laptop_switches_it_on(monkeypatch):
    line = next(x for x in (REPO / "deploy/laptop/laptop.conf").read_text().splitlines() if "BACKUP_STATE" in x)
    name, _, path = line.removeprefix("Environment=").partition("=")
    monkeypatch.setenv(name, path)
    assert path == "/var/lib/ontagio-backup/state.json" and config.from_environment(config.defaults())["backups"]["state"] == path and config.defaults()["backups"]["state"] == ""
    assert backups.DEFAULTS["wanted"] in (REPO / "deploy/laptop/systemd/ontagio-backup-wish.path").read_text() and backups.WHY == kit.WORDS and backups.TIME.pattern == kit.TIME.pattern
