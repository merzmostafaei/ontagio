"""Runs real_tunnel.py in private namespaces: devices behind other routers, over the kernel's real WireGuard. Skipped where Linux does not allow that."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PRIVATE = ["unshare", "--user", "--map-root-user", "--net", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc"]
CAN = all(map(shutil.which, ("unshare", "ip", "wg", "wg-quick", "nft", "ss"))) and subprocess.run([*PRIVATE, "ip", "link", "add", "x", "type", "wireguard"], capture_output=True).returncode == 0


@pytest.mark.skipif(not CAN, reason="no private networks or no WireGuard for ordinary users here")
def test_devices_in_other_networks(tmp_path):
    r = subprocess.run([*PRIVATE, sys.executable, "-B", str(Path(__file__).with_name("real_tunnel.py")), str(tmp_path)], capture_output=True, text=True, timeout=240)
    print(r.stdout, r.stderr)
    logs = "" if "DONE" in r.stdout else "\n".join(f"--- {f.name}\n{f.read_text()[-1500:]}" for f in tmp_path.glob("*.log"))
    assert "DONE" in r.stdout and "FAIL" not in r.stdout and r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:] + logs
