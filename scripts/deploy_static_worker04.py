#!/usr/bin/env python3
"""Deploy only hub front-end assets to worker-04 (no data/, no service restart)."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parents[1]
APP = "/home/hadoop/apps/photo-board"
FILES = [
    "static/hub.js",
    "static/hub.css",
    "static/hub-light.css",
    "templates/index.html",
]
KEY = Path.home() / "AutoTestTools/Secrets/Ssh/id_ed25519_martech_155_hadoop"
PASS = os.environ.get("PHOTO_BOARD_SSH_PASS", "").strip()


def connect():
    import io

    pkey = paramiko.Ed25519Key.from_private_key_file(str(KEY)) if KEY.is_file() else None
    master = paramiko.SSHClient()
    master.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    if pkey:
        master.connect(
            "10.0.30.155",
            username="hadoop",
            pkey=pkey,
            timeout=12,
            allow_agent=False,
            look_for_keys=False,
        )
    elif PASS:
        master.connect(
            "10.0.30.155",
            username="hadoop",
            password=PASS,
            timeout=12,
            allow_agent=False,
            look_for_keys=False,
        )
    else:
        raise SystemExit("need key or PHOTO_BOARD_SSH_PASS")
    chan = master.get_transport().open_channel("direct-tcpip", ("10.0.30.5", 22), ("127.0.0.1", 0))
    _, so, _ = master.exec_command("cat ~/.ssh/id_ed25519", timeout=10)
    wk = paramiko.Ed25519Key.from_private_key(io.StringIO(so.read().decode(errors="replace")))
    worker = paramiko.SSHClient()
    worker.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        worker.connect(
            "10.0.30.5",
            username="hadoop",
            pkey=wk,
            sock=chan,
            timeout=15,
            allow_agent=False,
            look_for_keys=False,
        )
    except Exception:
        worker.connect(
            "10.0.30.5",
            username="hadoop",
            password=PASS,
            sock=chan,
            timeout=15,
            allow_agent=False,
            look_for_keys=False,
        )
    return master, worker


def main() -> None:
    master, worker = connect()
    sftp = worker.open_sftp()
    for rel in FILES:
        local = ROOT / rel
        remote = f"{APP}/{rel}"
        print("put", rel)
        sftp.put(str(local), remote)
    sftp.close()
    ready = ""
    for _ in range(3):
        _, stdout, _ = worker.exec_command("curl -sS http://127.0.0.1:8000/api/ready || true", timeout=30)
        ready = stdout.read().decode()
        if "/api/reports/upload" in ready:
            break
        time.sleep(1)
    worker.close()
    master.close()
    if "/api/reports/upload" not in ready:
        raise SystemExit(f"ready check failed: {ready[:200]}")
    print("STATIC DEPLOY DONE (no restart)")


if __name__ == "__main__":
    main()
