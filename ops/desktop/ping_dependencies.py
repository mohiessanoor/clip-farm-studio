"""Ping studio dependencies (no secret values printed). Exit 1 if any required check fails."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from config import env as envfile
from domain.library import library_root, successful_clips_dir, unsuccessful_clips_dir

FAIL = 1
OK = 0
_exit = OK


def pong(name: str, detail: str = "") -> None:
    suffix = f" ({detail})" if detail else ""
    print(f"PONG  {name}{suffix}")


def fail(name: str, detail: str) -> None:
    global _exit
    _exit = FAIL
    print(f"FAIL  {name}: {detail}")


def env_set(name: str, *, required: bool = True) -> bool:
    val = (os.environ.get(name) or "").strip()
    if val:
        pong(name, "set")
        return True
    if required:
        fail(name, "not set")
    else:
        print(f"SKIP  {name} (optional, unset)")
    return False


def tcp_open(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_ok(url: str, timeout: float = 5.0) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def main() -> int:
    envfile.load_env()

    print("=== env (presence only) ===")
    for key in (
        "DATABASE_URL",
        "REDIS_URL",
        "STUDIO_CHANNEL",
        "LOCAL_QWEN_BASE_URL",
        "LOCAL_QWEN_MODEL",
    ):
        env_set(key, required=True)
    env_set("CLIP_FARM_SYNC_REMOTE", required=False)
    env_set("CLIP_FARM_VPS_DATABASE_URL", required=False)
    env_set("CLIP_FARM_SESSIONS_DIR", required=False)
    env_set("CLIP_FARM_CONFIG_DIR", required=False)
    env_set("CLIP_FARM_VIDEOS_DIR", required=False)

    print("=== laptop till / ollama ===")
    if http_ok("http://127.0.0.1:8000/health"):
        pong("till :8000")
    else:
        fail("till :8000", "health not OK")

    ollama = (os.environ.get("LOCAL_QWEN_BASE_URL") or "http://127.0.0.1:11434").strip()
    parsed = urlparse(ollama)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host = parsed.hostname or "127.0.0.1"
    if tcp_open(host, port):
        pong("ollama tcp", f"{host}:{port}")
    else:
        fail("ollama tcp", f"{host}:{port} unreachable")
    if http_ok(f"{ollama.rstrip('/')}/api/tags"):
        pong("ollama /api/tags")
    else:
        fail("ollama /api/tags", "HTTP check failed")

    print("=== datastore ===")
    db = (os.environ.get("DATABASE_URL") or "").strip()
    if db:
        try:
            import psycopg

            with psycopg.connect(db, connect_timeout=5) as conn:
                conn.execute("SELECT 1")
            pong("postgres laptop", "SELECT 1")
        except Exception as exc:
            fail("postgres laptop", type(exc).__name__)

    redis_url = (os.environ.get("REDIS_URL") or "redis://127.0.0.1:6379/0").strip()
    try:
        from redis import Redis

        r = Redis.from_url(redis_url, socket_connect_timeout=5)
        if r.ping():
            pong("redis", redis_url.split("@")[-1])
        else:
            fail("redis", "PING not true")
    except Exception as exc:
        fail("redis", type(exc).__name__)

    print("=== paths ===")
    sessions = (os.environ.get("CLIP_FARM_SESSIONS_DIR") or "").strip()
    if sessions:
        p = Path(sessions)
        if p.is_dir():
            pong("CLIP_FARM_SESSIONS_DIR", str(p))
        else:
            fail("CLIP_FARM_SESSIONS_DIR", "not a directory")
    else:
        for candidate in (_ROOT / ".sessions", Path.home() / ".sessions"):
            if candidate.is_dir():
                pong("sessions dir", str(candidate))
                break
        else:
            print("SKIP  sessions dir (unset; no .sessions tree yet)")

    cfg = (os.environ.get("CLIP_FARM_CONFIG_DIR") or "").strip()
    if not cfg:
        cfg = str(Path.home() / "clip-farm-config")
    cfg_path = Path(cfg)
    if cfg_path.is_dir():
        pong("CLIP_FARM_CONFIG_DIR", str(cfg_path))
        for name in ("youtube-client.json", "youtube-refresh-token"):
            if (cfg_path / name).is_file():
                pong(f"config/{name}", "present")
            else:
                print(f"SKIP  config/{name} (missing)")
    else:
        fail("CLIP_FARM_CONFIG_DIR", "not a directory")

    lib = library_root()
    for label, path in (
        ("library root", lib),
        ("library/successful", successful_clips_dir(lib)),
        ("library/unsuccessful", unsuccessful_clips_dir(lib)),
    ):
        if path.is_dir():
            pong(label, str(path))
        else:
            fail(label, "missing")

    print("=== handoff / vps wiring ===")
    remote = (os.environ.get("CLIP_FARM_SYNC_REMOTE") or "").strip()
    if remote:
        # user@host:path or host:path
        host_part = remote.split(":")[0]
        if "@" in host_part:
            host_part = host_part.split("@", 1)[1]
        try:
            proc = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=15",
                    host_part,
                    "echo pong",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and "pong" in (proc.stdout or ""):
                pong("ssh sync host", host_part)
            else:
                fail("ssh sync host", host_part)
        except (OSError, subprocess.TimeoutExpired) as exc:
            fail("ssh sync host", type(exc).__name__)
    else:
        print("SKIP  CLIP_FARM_SYNC_REMOTE (handoff sync disabled)")

    vps_db = (os.environ.get("CLIP_FARM_VPS_DATABASE_URL") or "").strip()
    if vps_db:
        try:
            import psycopg

            with psycopg.connect(vps_db, connect_timeout=8) as conn:
                conn.execute("SELECT 1")
            parsed_db = urlparse(vps_db)
            pong("postgres vps misc", f"{parsed_db.hostname}:{parsed_db.port or 5432}")
        except Exception as exc:
            fail("postgres vps misc", type(exc).__name__)
    else:
        print("SKIP  CLIP_FARM_VPS_DATABASE_URL (ledger mirror disabled)")

    if (os.environ.get("CLIP_FARM_CADENCE_AFTER_SYNC") or "").strip() in ("1", "true", "yes"):
        host = (os.environ.get("CLIP_FARM_CADENCE_SSH_HOST") or "racknerd").strip()
        base = (os.environ.get("CLIP_FARM_CADENCE_BASE_URL") or "http://127.0.0.1:8002").strip()
        pong("CLIP_FARM_CADENCE_AFTER_SYNC", f"ssh={host} till={base}")
    else:
        print("SKIP  CLIP_FARM_CADENCE_AFTER_SYNC (optional)")

    print("=== cook worker ===")
    pid_file = _ROOT / ".agent" / "cook-worker.pid"
    if pid_file.is_file():
        text = pid_file.read_text(encoding="utf-8").strip()
        if text.isdigit():
            pong("cook-worker.pid", f"pid={text}")
        else:
            fail("cook-worker.pid", "invalid content")
    else:
        print("SKIP  cook-worker.pid (worker not started from autonomous script)")

    return _exit


if __name__ == "__main__":
    raise SystemExit(main())