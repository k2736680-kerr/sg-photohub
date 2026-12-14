#!/usr/bin/env python3
"""经 10.0.30.155 跳板部署到 worker-04:/home/hadoop/apps/photo-board（不覆盖 data/）。

CURRENT production entry remains http://10.0.30.5:8000 until warehouse IP cutover;
TARGET will be http://10.0.30.5:8000 when worker-04 moves.
This script still connects to 10.0.30.5. after cutover update to .5.
Do not point the live SSH target at .5 before cutover (would break deploy).
No 10.0.30.171 in this repo; that address would be worker-06 / 10.0.30.7.
"""
from __future__ import annotations

import io
import os
import sys
import tarfile
import time
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parents[1]
APP = "/home/hadoop/apps/photo-board"
REMOTE_TGZ = "/tmp/photo-board-deploy.tgz"
LOCAL_TGZ = Path("/tmp/photo-board-deploy.tgz")
INCLUDE = [
    "app",
    "static",
    "templates",
    "docs",
    "scripts",
    "requirements.txt",
    "run.sh",
    "Dockerfile",
    "README.md",
]
SKIP = {".venv", "__pycache__", ".git", "data"}
KEY = Path.home() / "AutoTestTools/Secrets/Ssh/id_ed25519_martech_155_hadoop"
PASS = os.environ.get("PHOTO_BOARD_SSH_PASS", "").strip()


def pack() -> None:
    with tarfile.open(LOCAL_TGZ, "w:gz") as tar:
        for name in INCLUDE:
            p = ROOT / name
            if not p.exists():
                continue
            if p.is_file():
                tar.add(p, arcname=name)
                continue
            for f in p.rglob("*"):
                if not f.is_file():
                    continue
                if any(part in SKIP for part in f.parts):
                    continue
                tar.add(f, arcname=str(f.relative_to(ROOT)))
    print("packed", LOCAL_TGZ, LOCAL_TGZ.stat().st_size)


def connect(wait_sec: int = 600):
    pkey = None
    if KEY.is_file():
        pkey = paramiko.Ed25519Key.from_private_key_file(str(KEY))
    deadline = time.time() + wait_sec
    n = 0
    while time.time() < deadline:
        n += 1
        try:
            master = paramiko.SSHClient()
            master.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            authed = False
            if pkey is not None:
                try:
                    master.connect(
                        "10.0.30.155",
                        username="hadoop",
                        pkey=pkey,
                        timeout=12,
                        allow_agent=False,
                        look_for_keys=False,
                    )
                    authed = True
                except Exception:
                    authed = False
            if not authed:
                if not PASS:
                    raise RuntimeError("key auth failed; set PHOTO_BOARD_SSH_PASS")
                master.connect(
                    "10.0.30.155",
                    username="hadoop",
                    password=PASS,
                    timeout=12,
                    allow_agent=False,
                    look_for_keys=False,
                )
            transport = master.get_transport()
            # worker-04 is 10.0.30.5 (from 155 `ssh worker-04`).
            chan = transport.open_channel("direct-tcpip", ("10.0.30.5", 22), ("127.0.0.1", 0))
            worker = paramiko.SSHClient()
            worker.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            connected = False
            _, so, se = master.exec_command("cat ~/.ssh/id_ed25519", timeout=10)
            data = so.read()
            cat_err = se.read().decode(errors="replace").strip()
            text = data.decode(errors="replace")
            if "BEGIN" not in text:
                raise RuntimeError(f"155 ~/.ssh/id_ed25519 unreadable: {cat_err or 'empty'}")
            # paramiko 5 reads key lines as text; BytesIO hits a bytes/str regex error.
            wk = paramiko.Ed25519Key.from_private_key(io.StringIO(text))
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
                connected = True
            except Exception as exc:
                print(f"worker key auth error: {exc}", flush=True)
                connected = False
            if not connected:
                if not PASS:
                    raise RuntimeError("worker key auth failed; set PHOTO_BOARD_SSH_PASS")
                worker.connect(
                    "10.0.30.5",
                    username="hadoop",
                    password=PASS,
                    sock=chan,
                    timeout=15,
                    allow_agent=False,
                    look_for_keys=False,
                )
            print("connected via jump")
            return master, worker
        except Exception as exc:
            msg = str(exc)
            if any(
                s in msg
                for s in (
                    "unreadable",
                    "key auth",
                    "string pattern",
                    "not a valid",
                    "Authentication failed",
                )
            ):
                raise SystemExit(f"deploy auth failed, not retrying: {msg}") from exc
            print(f"[{n}] jump unavailable: {exc}", flush=True)
            time.sleep(5)
    raise SystemExit("jump host unavailable")


def run(
    worker: paramiko.SSHClient,
    cmd: str,
    timeout: int = 180,
    stdin_text: str | None = None,
) -> str:
    print("$", cmd[:220])
    stdin, stdout, stderr = worker.exec_command(cmd, timeout=timeout)
    if stdin_text is not None:
        stdin.write(stdin_text)
        stdin.flush()
    stdin.channel.shutdown_write()
    out = stdout.read().decode()
    err = stderr.read().decode()
    if out:
        print(out)
    if err:
        print("ERR", err)
    return out


def main() -> None:
    pack()
    master, worker = connect(int(os.environ.get("PHOTO_BOARD_WAIT", "600")))
    sftp = worker.open_sftp()
    sftp.put(str(LOCAL_TGZ), REMOTE_TGZ)
    sftp.close()
    run(worker, f"set -e; cd {APP}; tar xzf {REMOTE_TGZ}; rm -f {REMOTE_TGZ}")
    run(
        worker,
        f"cd {APP}; if [ -x .venv/bin/pip ]; then .venv/bin/pip install -q -r requirements.txt; "
        f"elif [ -x .venv/bin/python ]; then .venv/bin/python -m pip install -q -r requirements.txt; fi",
    )
    restarted = run(worker, "sudo -n systemctl restart photo-board; echo EXIT:$?")
    if "EXIT:0" not in restarted:
        if not PASS:
            raise SystemExit("service not reloaded; set PHOTO_BOARD_SSH_PASS for sudo restart")
        run(worker, "sudo -S -p '' systemctl restart photo-board", stdin_text=PASS + "\n")
        time.sleep(2)
    active = run(worker, "systemctl is-active photo-board || true")
    ready = run(worker, "curl -sS http://127.0.0.1:8000/api/ready || true")
    need = "/api/reports/upload"
    if "active" not in active or need not in ready:
        raise SystemExit("deploy incomplete: photo-board not active or /api/ready missing upload")
    worker.close()
    master.close()
    print("DEPLOY DONE")


if __name__ == "__main__":
    main()
