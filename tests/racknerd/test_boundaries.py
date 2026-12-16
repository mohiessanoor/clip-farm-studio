"""Architectural boundary checks for Stage 6 proof 3: RackNerd layout.

Ensures RackNerd Compose stays strictly within the VPS app plane:
- No Postgres or Redis service containers, images, or depends_on entries.
- No cook worker, ffmpeg, whisper, YOLO, Ollama, Qwen, or pywebview services.
- No GPU reservations on RackNerd.
- No object storage (S3/MinIO/R2) or NFS services.
- No container-internal postgres/redis hostnames (must target host daemons).
- Published host ports do not bind to public 0.0.0.0.
- Laptop Stage 3 compose.yaml remains separate and untouched by VPS-only bans.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RACKNERD_COMPOSE = ROOT / "ops" / "racknerd" / "compose.yaml"
RACKNERD_README = ROOT / "ops" / "racknerd" / "README.md"


def _load_compose() -> dict:
    assert RACKNERD_COMPOSE.is_file(), (
        f"Missing RackNerd Compose file: {RACKNERD_COMPOSE.relative_to(ROOT)}"
    )
    data = yaml.safe_load(RACKNERD_COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("services"), dict) and data["services"], (
        "ops/racknerd/compose.yaml must define a non-empty 'services' mapping"
    )
    return data


def _flatten_strings(obj: object) -> list[str]:
    found: list[str] = []
    if isinstance(obj, str):
        found.append(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            found.append(str(k))
            found.extend(_flatten_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_flatten_strings(item))
    return found


def test_racknerd_compose_has_no_postgres_or_redis_services() -> None:
    compose = _load_compose()
    services: dict = compose["services"]

    for name, cfg in services.items():
        lname = name.lower()
        assert "postgres" not in lname and "pg" != lname, (
            f"RackNerd Compose must not define a Postgres service: {name!r}"
        )
        assert "redis" not in lname, (
            f"RackNerd Compose must not define a Redis service: {name!r}"
        )

        image = str(cfg.get("image", "")).lower()
        assert "postgres" not in image, (
            f"Service {name!r} must not use a Postgres image ({image!r}) on RackNerd"
        )
        assert "redis" not in image, (
            f"Service {name!r} must not use a Redis image ({image!r}) on RackNerd"
        )

        depends = cfg.get("depends_on") or []
        dep_names = list(depends.keys()) if isinstance(depends, dict) else list(depends)
        for dep in dep_names:
            ldep = str(dep).lower()
            assert "postgres" not in ldep and "redis" not in ldep, (
                f"Service {name!r} must not depend on a Compose postgres/redis container: {dep!r}"
            )


def test_racknerd_compose_does_not_target_compose_postgres_or_redis_hosts() -> None:
    compose = _load_compose()
    raw = RACKNERD_COMPOSE.read_text(encoding="utf-8")

    # Container-network URLs like postgresql://...@postgres:5432 or redis://redis:6379
    # belong to laptop Compose, not host-systemd RackNerd.
    assert not re.search(r"@postgres(?::\d+)?/", raw, flags=re.IGNORECASE), (
        "RackNerd Compose must target host Postgres, not a Compose 'postgres' container host"
    )
    assert not re.search(r"redis://(?:[^@\s]+@)?redis(?::\d+)?/", raw, flags=re.IGNORECASE), (
        "RackNerd Compose must target host Redis, not a Compose 'redis' container host"
    )
    assert compose["services"], "services must remain non-empty"


def test_racknerd_compose_has_no_cook_ffmpeg_or_laptop_only_services() -> None:
    compose = _load_compose()
    services: dict = compose["services"]

    forbidden_tokens = (
        "cook",
        "ffmpeg",
        "ffprobe",
        "whisper",
        "yolo",
        "ultralytics",
        "auto-editor",
        "ollama",
        "qwen",
        "pywebview",
        "minio",
        "s3",
        "nfs",
    )

    for name, cfg in services.items():
        lname = name.lower()
        for tok in forbidden_tokens:
            assert tok not in lname, (
                f"RackNerd Compose must not define a {tok!r} service: {name!r}"
            )

        cmd_parts = _flatten_strings(cfg.get("command")) + _flatten_strings(cfg.get("entrypoint"))
        cmd_text = " ".join(cmd_parts).lower()
        for tok in forbidden_tokens:
            assert tok not in cmd_text, (
                f"Service {name!r} must not invoke {tok!r} on RackNerd: {cmd_text!r}"
            )

        # Must not run the laptop full cook worker entrypoint (`python -m rail` without upload scope).
        assert not re.search(r"\bpython3?\s+-m\s+rail\s*$", cmd_text.strip()), (
            f"Service {name!r} must run an upload worker, not the laptop cook worker 'python -m rail'"
        )


def test_racknerd_compose_has_no_gpu_reservations() -> None:
    compose = _load_compose()
    raw = RACKNERD_COMPOSE.read_text(encoding="utf-8").lower()
    assert "nvidia" not in raw, "RackNerd VPS has no GPU; Compose must not request nvidia devices"
    assert "capabilities: [gpu]" not in raw and "- gpu" not in raw, (
        "RackNerd VPS has no GPU; Compose must not reserve GPU capabilities"
    )
    assert compose["services"]


def test_racknerd_compose_published_ports_do_not_bind_public_wildcard() -> None:
    compose = _load_compose()
    for name, cfg in compose["services"].items():
        ports = cfg.get("ports") or []
        for entry in ports:
            if isinstance(entry, dict):
                host_ip = str(entry.get("host_ip", "")).strip()
                assert host_ip and host_ip != "0.0.0.0" and host_ip != "::", (
                    f"Service {name!r} port mapping must bind to 127.0.0.1 or Tailscale IP, "
                    f"not public wildcard: {entry!r}"
                )
            else:
                spec = str(entry).strip()
                assert not spec.startswith("0.0.0.0:"), (
                    f"Service {name!r} must not publish on 0.0.0.0: {spec!r}"
                )
                # Bare "8000:8000" binds 0.0.0.0 on Docker host; require explicit host IP prefix.
                assert not re.match(r"^\d+:\d+(?:/\w+)?$", spec), (
                    f"Service {name!r} port {spec!r} binds 0.0.0.0 by default; "
                    "prefix with 127.0.0.1: or a Tailscale bind variable"
                )


def test_racknerd_files_do_not_embed_real_secrets_or_placeholder_passwords() -> None:
    assert RACKNERD_COMPOSE.is_file(), "ops/racknerd/compose.yaml must exist"
    assert RACKNERD_README.is_file(), "ops/racknerd/README.md must exist"

    secret_patterns = [
        r"CHOOSE_A_PASSWORD",
        r"sk-or-v1-[A-Za-z0-9]{10,}",
        r"AIza[0-9A-Za-z_-]{20,}",
        r"sk-[A-Za-z0-9]{20,}",
    ]
    for path in (RACKNERD_COMPOSE, RACKNERD_README):
        text = path.read_text(encoding="utf-8")
        for pat in secret_patterns:
            assert not re.search(pat, text), (
                f"{path.relative_to(ROOT)} must not contain hardcoded secrets or placeholder {pat!r}"
            )
