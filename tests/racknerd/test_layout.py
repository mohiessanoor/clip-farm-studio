"""Contract checks for Stage 6 proof 3: RackNerd layout.

Locks SPEC.md requirements for the 4 vCPU / 4 GB RackNerd VPS:
- Host systemd Postgres (one) and host systemd Redis (one) — not two daemons.
- Channel tenancy map:
  - gaming -> Postgres DB `clipfarm_gaming` + Redis DB 1
  - crypto -> Postgres DB `clipfarm_crypto` + Redis DB 0
  - misc   -> Postgres DB `clipfarm_misc`   + Redis DB 2
- Docker on VPS: FastAPI door + upload worker only.
- Tailscale overlay for host daemons (not public 0.0.0.0) with SSH tunnel fallback.
- At most one Playwright Chromium on the VPS, only while fallback is on.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
OPS_RACKNERD = ROOT / "ops" / "racknerd"
RACKNERD_README = OPS_RACKNERD / "README.md"
RACKNERD_COMPOSE = OPS_RACKNERD / "compose.yaml"


def _read_readme() -> str:
    assert RACKNERD_README.is_file(), (
        f"Missing RackNerd layout doc: {RACKNERD_README.relative_to(ROOT)}"
    )
    text = RACKNERD_README.read_text(encoding="utf-8")
    assert text.strip(), f"{RACKNERD_README.relative_to(ROOT)} must not be empty"
    return text


def _load_compose() -> dict:
    assert RACKNERD_COMPOSE.is_file(), (
        f"Missing RackNerd Compose file: {RACKNERD_COMPOSE.relative_to(ROOT)}"
    )
    data = yaml.safe_load(RACKNERD_COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "ops/racknerd/compose.yaml must parse to a YAML mapping"
    services = data.get("services")
    assert isinstance(services, dict) and services, (
        "ops/racknerd/compose.yaml must define a non-empty 'services' mapping"
    )
    return data


def _command_text(service_cfg: dict) -> str:
    parts: list[str] = []
    for key in ("command", "entrypoint"):
        val = service_cfg.get(key)
        if isinstance(val, list):
            parts.append(" ".join(str(item) for item in val))
        elif isinstance(val, str):
            parts.append(val)
    return " ".join(parts).lower()


def test_racknerd_readme_and_compose_exist() -> None:
    _read_readme()
    _load_compose()


def test_readme_documents_single_host_systemd_postgres_and_redis() -> None:
    text = _read_readme()
    lower = text.lower()

    assert "systemd" in lower, "README must document host systemd management"
    assert "postgres" in lower, "README must document host Postgres"
    assert "redis" in lower, "README must document host Redis"

    # Must explicitly state single host daemon (one Postgres, one Redis — not two processes).
    assert re.search(r"\b(one|single)\b[^\n]{0,60}\bpostgres", lower), (
        "README must state that there is one host Postgres daemon"
    )
    assert re.search(r"\b(one|single)\b[^\n]{0,60}\bredis", lower), (
        "README must state that there is one host Redis daemon"
    )
    assert re.search(
        r"\b(not\s+two|no\s+second|single\s+daemon|not\s+in\s+compose|not\s+in\s+racknerd\s+compose)\b",
        lower,
    ), "README must state that Postgres/Redis are not duplicated or run inside RackNerd Compose"


@pytest.mark.parametrize(
    ("channel", "db_name", "redis_db"),
    [
        ("gaming", "clipfarm_gaming", "1"),
        ("crypto", "clipfarm_crypto", "0"),
        ("misc", "clipfarm_misc", "2"),
    ],
)
def test_readme_documents_exact_channel_tenancy_map(
    channel: str, db_name: str, redis_db: str
) -> None:
    text = _read_readme()
    matching_lines = [
        line
        for line in text.splitlines()
        if re.search(rf"\b{re.escape(channel)}\b", line, flags=re.IGNORECASE)
        and re.search(rf"\b{re.escape(db_name)}\b", line)
        and re.search(
            rf"(?:redis\s*(?:db|slot)?\s*|/){re.escape(redis_db)}\b|\|\s*{re.escape(redis_db)}\s*\|",
            line,
            flags=re.IGNORECASE,
        )
    ]
    assert matching_lines, (
        f"README must map channel {channel!r} -> Postgres DB {db_name!r} "
        f"and Redis DB {redis_db!r} on the same line/row"
    )


def test_compose_defines_fastapi_door_and_upload_worker_only() -> None:
    compose = _load_compose()
    services: dict = compose["services"]

    door_services = []
    upload_services = []
    other_services = []

    for name, cfg in services.items():
        assert isinstance(cfg, dict), f"service {name!r} must be a YAML mapping"
        lname = name.lower()
        cmd = _command_text(cfg)

        is_door = (
            "uvicorn" in cmd
            or "door.main:app" in cmd
            or any(tok in lname for tok in ("door", "api", "fastapi", "till"))
        )
        is_upload = "upload" in lname or "upload" in cmd

        if is_door:
            door_services.append(name)
        elif is_upload:
            upload_services.append(name)
        else:
            other_services.append(name)

    assert door_services, (
        "ops/racknerd/compose.yaml must define a FastAPI door service (uvicorn door.main:app)"
    )
    assert upload_services, (
        "ops/racknerd/compose.yaml must define an upload worker service"
    )
    assert not other_services, (
        f"ops/racknerd/compose.yaml must only run FastAPI + upload worker services, "
        f"found unexpected services: {other_services}"
    )

    # Verify at least one door service actually runs uvicorn door.main:app
    assert any(
        "uvicorn" in _command_text(services[s]) and "door.main:app" in _command_text(services[s])
        for s in door_services
    ), "FastAPI door service must invoke 'uvicorn door.main:app'"


def test_readme_documents_tailscale_overlay_and_ssh_tunnel_fallback() -> None:
    text = _read_readme()
    lower = text.lower()

    assert "tailscale" in lower, (
        "README must document Tailscale overlay for reaching host Postgres and Redis"
    )
    assert "0.0.0.0" in lower and re.search(
        r"(not|never|avoid|do\s+not)[^\n]{0,60}0\.0\.0\.0|0\.0\.0\.0[^\n]{0,60}(forbidden|never|not\s+public)",
        lower,
    ), "README must state that host daemons bind to the overlay, not public 0.0.0.0"
    assert re.search(r"ssh\s+tunnel", lower), (
        "README must document SSH tunnel as the fallback when Tailscale is down"
    )
    assert "fallback" in lower, (
        "README must describe the SSH tunnel explicitly as a fallback"
    )


def test_readme_documents_at_most_one_playwright_chromium_when_fallback_on() -> None:
    text = _read_readme()
    lower = text.lower()

    assert "playwright" in lower, "README must mention Playwright"
    assert re.search(r"\bchromium\b|\bbrowser\b", lower), (
        "README must mention Chromium / browser cap"
    )
    assert re.search(
        r"(at\s+most\s+one|single|max(?:imum)?\s*(?:of\s*)?1|no\s+more\s+than\s+one)[^\n]{0,80}(playwright|chromium|browser)",
        lower,
    ), "README must document at most one Playwright Chromium on the VPS"
    assert "fallback" in lower, (
        "README must note that Playwright Chromium runs only while that channel's fallback is on"
    )
