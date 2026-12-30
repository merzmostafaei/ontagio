"""Runs every tests/test_*.py, up to four side by side, on one throw-away PostgreSQL cluster, which is always stopped and removed at the end.
    ./run.sh test                 everything
    ./run.sh test test_signin.py  some files; other pytest options are passed on"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 420             # seconds for everything
EACH = 170              # seconds for one file
AT_ONCE = 4
SLOW = ("test_key.py", "test_staff.py", "test_commands.py", "test_people.py", "test_turns.py", "test_backup.py", "test_signin.py", "test_runner.py", "test_catalog.py", "test_models.py", "test_deploy.py")
sys.path.insert(0, str(HERE.parent))


def ended(process):
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main():
    # the slowest first, so that none of them runs alone at the end
    files = [a for a in sys.argv[1:] if a.endswith(".py")] or sorted((f.name for f in HERE.glob("test_*.py")), key=lambda f: (f not in SLOW, f))
    more = [a for a in sys.argv[1:] if not a.endswith(".py")]
    room = shutil.disk_usage("/dev/shm").free > 500 * 2**20 if os.path.isdir("/dev/shm") else False
    folder = Path(tempfile.mkdtemp(prefix="ontagio-test-", dir="/dev/shm" if room else None))
    os.environ.update(ONTAGIO_CONFIG=str(folder / "settings.local.json"), ONTAGIO_DATA=str(folder), ONTAGIO_TEST_CLUSTER=str(folder), ONTAGIO_NO_DOWNLOADS="1")
    from ontagio import pg
    cluster, running, bad = pg.Cluster(folder, fast=True), [], 0
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: sys.exit(130))
    end = time.time() + LIMIT
    try:
        cluster.start()
        waiting = list(files)
        while waiting or running:
            while waiting and len(running) < AT_ONCE:
                f = waiting.pop(0)
                out = open(folder / f"{f}.out", "w+")
                running.append((f, out, subprocess.Popen([sys.executable, "-m", "pytest", "-q", f"tests/{f}", *more], cwd=HERE.parent, stdout=out, stderr=subprocess.STDOUT, start_new_session=True), time.time() + EACH))
            time.sleep(.05)
            late = time.time() > end
            for item in [x for x in running if late or time.time() > x[3] or x[2].poll() is not None]:
                f, out, p, _ = item
                cut = p.poll() is None
                if p.poll() is None:
                    ended(p)
                running.remove(item)
                out.seek(0)
                text = out.read().strip()
                out.close()
                code = f"stopped after {LIMIT if late else EACH} seconds" if cut else p.returncode
                print(f"--- {f}: {text if code else text.splitlines()[-1]}" + (f"\n{f}: {code}" if code else ""), flush=True)
                bad |= bool(code)
            if late and waiting:
                print("not run: " + ", ".join(waiting))
                break
    finally:
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        for _, out, p, _ in running:
            if p.poll() is None:
                ended(p)
            out.close()
        if not cluster.stop_if_idle():
            cluster.run("pg_ctl", "stop", "-w", "-m", "immediate", "-D", cluster.data)
        shutil.rmtree(folder)
    sys.exit(int(bad))


if __name__ == "__main__":
    main()
