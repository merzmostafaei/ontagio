#!/usr/bin/env python3
"""Stands in for the program `claude`. It asks nobody: it notes how it was started and answers as the file "mode" beside it says."""
import json
import os
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
if sys.argv[1] == "auth":               # signed in, unless the file "signed-out" is there
    out = here / "signed-out"
    if sys.argv[2] == "login" and out.exists() and out.read_text() != "stays":
        out.unlink()
    if sys.argv[2] == "status":
        print(json.dumps({"loggedIn": not out.exists(), "email": "ana@example.com"}))
    sys.exit(int(out.exists()))
mode = json.loads((here / "mode").read_text())
user = sys.stdin.read()
with open(here / "seen", "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "stdin": user, "cwd": os.getcwd(), "around": os.listdir("."), "env": dict(os.environ)}) + "\n")
if mode.get("sleep"):
    time.sleep(mode["sleep"])
if "raw" in mode:
    print(mode["raw"], file=sys.stderr if mode.get("code") else sys.stdout)
    sys.exit(mode.get("code", 0))
print(json.dumps({"type": "result", "is_error": bool(mode.get("error")), "result": mode.get("error", ""), "structured_output": mode.get("answer"),
                  "usage": {"input_tokens": 700, "cache_read_input_tokens": 50, "output_tokens": 90}}))
