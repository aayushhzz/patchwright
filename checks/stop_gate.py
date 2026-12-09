#!/usr/bin/env python3
"""Stop hook: blocks finishing if checks/checks.sh fails so the agent cannot claim done prematurely."""
import json
import os
import subprocess
import sys


def find_root(payload_cwd=None):
    if isinstance(payload_cwd, str) and os.path.isabs(payload_cwd):
        cwd = os.path.realpath(payload_cwd)
        if os.path.isfile(os.path.join(cwd, "checks", "checks.sh")):
            return cwd
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    root = find_root(payload.get("cwd") if isinstance(payload, dict) else None)
    r = subprocess.run(["bash", os.path.join(root, "checks", "checks.sh")], cwd=root, capture_output=True, text=True)
    if r.returncode != 0:
        out = (r.stdout + r.stderr)[-1500:]
        print(json.dumps({
            "decision": "block",
            "reason": "checks/checks.sh failed. Fix the failures before saying done.\n" + out,
        }))


if __name__ == "__main__":
    main()
