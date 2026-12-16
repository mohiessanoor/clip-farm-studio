"""Stage 6.5 milestone 4: host crontab example and ops note for upload cadence.

Proves the RackNerd host crontab example under ops/racknerd/cadence/:
1. ops/racknerd/cadence/crontab.example and README.md exist; crontab is parseable.
2. Five YouTube ticks, five Instagram ticks, and five TikTok ticks (15 total, not six TikTok).
3. Each tick runs `python -m cadence once` with `--platform` and `--daily-cap 5`.
4. YouTube clocks are 288 minutes (4h 48m) apart; Instagram clocks are 288 minutes apart.
5. Each TikTok clock is one of the six SPEC named clocks (09:30, 12:00, 15:30, 18:00,
   20:00, 23:00), exactly one is absent, and that skipped clock is documented.
6. Host civil time / CRON_TZ is documented, and ops/racknerd/compose.yaml has no cron/cadence service.
7. Cron commands do not invoke ffmpeg, playwright, or a second upload API path.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CADENCE_OPS_DIR = ROOT / "ops" / "racknerd" / "cadence"
CRONTAB_EXAMPLE = CADENCE_OPS_DIR / "crontab.example"
CADENCE_README = CADENCE_OPS_DIR / "README.md"
RACKNERD_COMPOSE = ROOT / "ops" / "racknerd" / "compose.yaml"

EXPECTED_COUNT_PER_PLATFORM = 5
EXPECTED_CHANNELS = 3
CHANNEL_BASE_URLS = (
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8001",
    "http://127.0.0.1:8002",
)
EXPECTED_EVEN_GAP_MINUTES = 288  # 4 hours 48 minutes (1440 / 5)
MINUTES_PER_DAY = 24 * 60

TIKTOK_NAMED_CLOCKS: frozenset[str] = frozenset(
    {
        "09:30",
        "12:00",
        "15:30",
        "18:00",
        "20:00",
        "23:00",
    }
)

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")


@dataclass(frozen=True)
class _CronEntry:
    line_no: int
    minute: int
    hour: int
    dom: str
    month: str
    dow: str
    command: str

    @property
    def clock(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"

    @property
    def minutes_since_midnight(self) -> int:
        return self.hour * 60 + self.minute


def _read_crontab() -> str:
    assert CRONTAB_EXAMPLE.is_file(), (
        f"Missing host crontab example: {CRONTAB_EXAMPLE.relative_to(ROOT)}"
    )
    text = CRONTAB_EXAMPLE.read_text(encoding="utf-8")
    assert text.strip(), f"{CRONTAB_EXAMPLE.relative_to(ROOT)} must not be empty"
    return text


def _read_readme() -> str:
    assert CADENCE_README.is_file(), (
        f"Missing cadence ops note: {CADENCE_README.relative_to(ROOT)}"
    )
    text = CADENCE_README.read_text(encoding="utf-8")
    assert text.strip(), f"{CADENCE_README.relative_to(ROOT)} must not be empty"
    return text


def _parse_crontab(text: str) -> tuple[dict[str, str], list[_CronEntry], list[str]]:
    env_vars: dict[str, str] = {}
    entries: list[_CronEntry] = []
    comments: list[str] = []

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            comments.append(stripped)
            continue
        if _ENV_ASSIGN_RE.match(stripped):
            key, value = stripped.split("=", 1)
            env_vars[key.strip()] = value.strip()
            continue

        parts = stripped.split(None, 5)
        assert len(parts) == 6, (
            f"Line {line_no} is not a valid 5-field cron entry or ENV assignment: {raw_line!r}"
        )
        minute_s, hour_s, dom, month, dow, command = parts
        assert minute_s.isdigit(), (
            f"Line {line_no} minute field must be an integer 0..59, got {minute_s!r}"
        )
        assert hour_s.isdigit(), (
            f"Line {line_no} hour field must be an integer 0..23, got {hour_s!r}"
        )
        minute = int(minute_s)
        hour = int(hour_s)
        assert 0 <= minute <= 59, f"Line {line_no} minute out of range: {minute}"
        assert 0 <= hour <= 23, f"Line {line_no} hour out of range: {hour}"
        assert (dom, month, dow) == ("*", "*", "*"), (
            f"Line {line_no} must be a daily schedule (* * *), got {dom} {month} {dow}"
        )
        assert command.strip(), f"Line {line_no} cron command must not be empty"
        entries.append(
            _CronEntry(
                line_no=line_no,
                minute=minute,
                hour=hour,
                dom=dom,
                month=month,
                dow=dow,
                command=command.strip(),
            )
        )

    assert entries, "crontab.example must contain at least one cron entry"
    return env_vars, entries, comments


def _flag_value(command: str, flag: str) -> str | None:
    tokens = shlex.split(command)
    for idx, tok in enumerate(tokens):
        if tok == flag and idx + 1 < len(tokens):
            return tokens[idx + 1]
    return None


def _entries_by_base_url(entries: list[_CronEntry]) -> dict[str, list[_CronEntry]]:
    grouped: dict[str, list[_CronEntry]] = {}
    for entry in entries:
        base_url = _flag_value(entry.command, "--base-url")
        assert base_url is not None, f"Line {entry.line_no} missing --base-url"
        grouped.setdefault(base_url, []).append(entry)
    return grouped


def _entries_by_platform(entries: list[_CronEntry]) -> dict[str, list[_CronEntry]]:
    grouped: dict[str, list[_CronEntry]] = {"youtube": [], "instagram": [], "tiktok": []}
    for entry in entries:
        platform = _flag_value(entry.command, "--platform")
        assert platform in grouped, (
            f"Line {entry.line_no} must specify --platform youtube|instagram|tiktok, "
            f"got {platform!r} in {entry.command!r}"
        )
        grouped[platform].append(entry)
    return grouped


def test_crontab_example_and_ops_readme_exist_and_parse() -> None:
    text = _read_crontab()
    _read_readme()
    _env_vars, entries, _comments = _parse_crontab(text)
    assert len(entries) == EXPECTED_COUNT_PER_PLATFORM * 3 * EXPECTED_CHANNELS


def test_crontab_has_five_ticks_per_platform_per_channel_and_not_six_tiktok() -> None:
    _env_vars, entries, _comments = _parse_crontab(_read_crontab())
    assert len(entries) == EXPECTED_COUNT_PER_PLATFORM * 3 * EXPECTED_CHANNELS
    by_channel = _entries_by_base_url(entries)
    assert set(by_channel) == set(CHANNEL_BASE_URLS)
    for base_url, channel_entries in by_channel.items():
        by_platform = _entries_by_platform(channel_entries)
        assert len(by_platform["youtube"]) == EXPECTED_COUNT_PER_PLATFORM, base_url
        assert len(by_platform["instagram"]) == EXPECTED_COUNT_PER_PLATFORM, base_url
        assert len(by_platform["tiktok"]) == EXPECTED_COUNT_PER_PLATFORM, base_url


def test_each_tick_invokes_python_m_cadence_once_with_platform_and_daily_cap_5() -> None:
    _env_vars, entries, _comments = _parse_crontab(_read_crontab())

    for entry in entries:
        assert re.search(r"\bpython\s+-m\s+cadence\s+once\b", entry.command), (
            f"Line {entry.line_no} must invoke `python -m cadence once`: {entry.command!r}"
        )
        platform = _flag_value(entry.command, "--platform")
        assert platform in {"youtube", "instagram", "tiktok"}, (
            f"Line {entry.line_no} missing valid --platform: {entry.command!r}"
        )
        daily_cap = _flag_value(entry.command, "--daily-cap")
        assert daily_cap == str(EXPECTED_COUNT_PER_PLATFORM), (
            f"Line {entry.line_no} must pass `--daily-cap 5`, got {daily_cap!r}: {entry.command!r}"
        )
        assert _flag_value(entry.command, "--posted-today") is None, (
            f"Line {entry.line_no} must omit --posted-today so the till count is used: {entry.command!r}"
        )
        assert _flag_value(entry.command, "--base-url") in CHANNEL_BASE_URLS, entry.command


@pytest.mark.parametrize("platform", ["youtube", "instagram"])
def test_youtube_and_instagram_clocks_are_288_minutes_apart(platform: str) -> None:
    _env_vars, entries, _comments = _parse_crontab(_read_crontab())
    for base_url, channel_entries in _entries_by_base_url(entries).items():
        platform_entries = _entries_by_platform(channel_entries)[platform]
        assert len(platform_entries) == EXPECTED_COUNT_PER_PLATFORM, base_url

        minutes = sorted(e.minutes_since_midnight for e in platform_entries)
        assert len(set(minutes)) == EXPECTED_COUNT_PER_PLATFORM, (
            f"{base_url} {platform} clocks must be distinct: {[e.clock for e in platform_entries]}"
        )

        gaps = [
            (minutes[(i + 1) % len(minutes)] - minutes[i]) % MINUTES_PER_DAY
            for i in range(len(minutes))
        ]
        assert gaps == [EXPECTED_EVEN_GAP_MINUTES] * EXPECTED_COUNT_PER_PLATFORM, (
            f"{base_url} {platform} clocks {[e.clock for e in platform_entries]} must be "
            f"{EXPECTED_EVEN_GAP_MINUTES} minutes (4h 48m) apart; got gaps {gaps}"
        )


def test_tiktok_uses_five_of_six_named_clocks_and_documents_the_skipped_clock() -> None:
    crontab_text = _read_crontab()
    readme_text = _read_readme()
    _env_vars, entries, comments = _parse_crontab(crontab_text)

    skipped_clock = None
    for base_url, channel_entries in _entries_by_base_url(entries).items():
        tiktok_entries = _entries_by_platform(channel_entries)["tiktok"]
        assert len(tiktok_entries) == EXPECTED_COUNT_PER_PLATFORM, base_url

        clocks = [e.clock for e in tiktok_entries]
        assert len(set(clocks)) == EXPECTED_COUNT_PER_PLATFORM, (
            f"{base_url} TikTok clocks must be distinct: {clocks}"
        )
        clock_set = set(clocks)
        assert clock_set < TIKTOK_NAMED_CLOCKS, (
            f"{base_url} TikTok clocks {sorted(clock_set)} must be five of the six SPEC named clocks "
            f"{sorted(TIKTOK_NAMED_CLOCKS)}"
        )

        missing = TIKTOK_NAMED_CLOCKS - clock_set
        assert len(missing) == 1, base_url
        skipped_clock = next(iter(missing))
    assert skipped_clock is not None

    doc_lines = comments + readme_text.splitlines()
    skip_word = re.compile(
        r"\b(skip(?:ped|s|ping)?|omit(?:ted|s)?|wait(?:s|ing)?|unused|hold|drop(?:ped)?|park(?:ed)?|exclud(?:e|ed))\b",
        flags=re.IGNORECASE,
    )
    documented = any(
        skipped_clock in line and skip_word.search(line)
        for line in doc_lines
    )
    assert documented, (
        f"Skipped TikTok named clock {skipped_clock!r} must be named as skipped/waiting "
        f"in a crontab comment or {CADENCE_README.relative_to(ROOT)}"
    )


def test_host_civil_time_and_cron_tz_are_documented() -> None:
    crontab_text = _read_crontab()
    readme_text = _read_readme()
    combined = f"{crontab_text}\n{readme_text}"

    assert "CRON_TZ" in combined, (
        "crontab.example or ops/racknerd/cadence/README.md must set or document CRON_TZ"
    )
    assert re.search(r"civil\s+time", combined, flags=re.IGNORECASE), (
        "crontab.example or ops/racknerd/cadence/README.md must document host civil time"
    )


def test_racknerd_compose_does_not_schedule_cadence_or_cron() -> None:
    assert RACKNERD_COMPOSE.is_file(), (
        f"Missing RackNerd Compose file: {RACKNERD_COMPOSE.relative_to(ROOT)}"
    )
    data = yaml.safe_load(RACKNERD_COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("services"), dict) and data["services"], (
        "ops/racknerd/compose.yaml must define non-empty services"
    )

    forbidden = ("cadence", "cron", "crontab", "crond", "supercronic", "ofelia")
    for name, cfg in data["services"].items():
        haystack_parts = [str(name)]
        if isinstance(cfg, dict):
            for key in ("image", "command", "entrypoint"):
                val = cfg.get(key)
                if isinstance(val, list):
                    haystack_parts.extend(str(v) for v in val)
                elif val is not None:
                    haystack_parts.append(str(val))
        haystack = " ".join(haystack_parts).lower()
        for token in forbidden:
            assert token not in haystack, (
                f"ops/racknerd/compose.yaml service {name!r} must not schedule {token!r}; "
                "cadence lives in the host crontab"
            )


def test_each_tick_argv_parses_through_cadence_main_with_all_five_flags() -> None:
    from cadence.__main__ import _parse_argv

    _env_vars, entries, _comments = _parse_crontab(_read_crontab())

    for entry in entries:
        tokens = shlex.split(entry.command)
        marker = ["-m", "cadence"]
        starts = [i for i in range(len(tokens) - 1) if tokens[i : i + 2] == marker]
        assert len(starts) == 1, (
            f"Line {entry.line_no} must contain exactly one `-m cadence`: {entry.command!r}"
        )
        argv = tokens[starts[0] + 2 :]
        parsed = _parse_argv(argv)
        assert parsed is not None, (
            f"Line {entry.line_no} argv does not parse through cadence.__main__: {argv!r}"
        )
        assert parsed.platform.value == _flag_value(entry.command, "--platform")
        assert parsed.daily_cap == EXPECTED_COUNT_PER_PLATFORM
        assert parsed.posted_today is None


def test_crontab_commands_do_not_invoke_ffmpeg_playwright_or_second_upload_path() -> None:
    _env_vars, entries, _comments = _parse_crontab(_read_crontab())

    forbidden_patterns = (
        (r"\bffmpeg\b", "ffmpeg"),
        (r"\bffprobe\b", "ffprobe"),
        (r"\bplaywright\b", "playwright"),
        (r"\bchromium\b", "chromium"),
        (r"\bcurl\b", "direct curl upload path"),
        (r"\bwget\b", "direct wget upload path"),
        (r"-m\s+upload\b", "direct upload module"),
        (r"-m\s+rail\b", "direct rail worker"),
        (r"/jobs/[^/\s]+/clips/[^/\s]+/upload", "direct upload HTTP path"),
    )

    for entry in entries:
        lower_cmd = entry.command.lower()
        for pattern, label in forbidden_patterns:
            assert not re.search(pattern, lower_cmd), (
                f"Line {entry.line_no} must not invoke {label}: {entry.command!r}"
            )
