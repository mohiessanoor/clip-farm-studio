"""Stage 6 UI / OpenClaw contract tests (offline, red-first).

Locks:
1. resolve_operator_intent maps typed input to link | file | watch | query only.
2. Link admission waits for explicit confirmation (pure confirm gate).
3. Question reads the ledger and changes nothing.
4. Watch attaches to a job id for SSE (contract handle + hx-ext="sse").
5. File icon sync grant is a separate single-use capability: syncs only
   the attached clip after confirm, with no admit/discover/cook authority.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def _load_openclaw_api():
    from ui import openclaw

    return openclaw


# ---------------------------------------------------------------------------
# 1. Closed-intent resolve (deterministic; no model)
# ---------------------------------------------------------------------------


def test_intent_enum_is_closed_to_exactly_four_doors() -> None:
    openclaw = _load_openclaw_api()
    assert {member.value for member in openclaw.Intent} == {"link", "file", "watch", "query"}


@pytest.mark.parametrize(
    ("typed", "intent"),
    [
        ("https://twitch.tv/somecreator", "link"),
        ("watch job-search-fail", "watch"),
        ("watch", "watch"),
        ("follow", "watch"),
        ("follow abc123", "watch"),
        ("job abc123", "watch"),
        ("Which jobs failed today?", "query"),
    ],
)
def test_resolve_operator_intent_is_closed_and_defaults_to_query(
    typed: str, intent: str
) -> None:
    openclaw = _load_openclaw_api()
    result = openclaw.resolve_operator_intent(typed)
    assert result.intent == openclaw.Intent(intent)


def test_bare_watch_intent_has_empty_target() -> None:
    openclaw = _load_openclaw_api()
    result = openclaw.resolve_operator_intent("watch")
    assert result.intent == openclaw.Intent.WATCH
    assert result.target == ""


def test_resolve_operator_intent_treats_existing_file_as_file(tmp_path: Path) -> None:
    openclaw = _load_openclaw_api()
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"x")
    result = openclaw.resolve_operator_intent(str(clip))
    assert result.intent == openclaw.Intent.FILE
    assert result.target == str(clip)


def test_resolve_operator_intent_refuses_blank_input() -> None:
    openclaw = _load_openclaw_api()
    with pytest.raises(ValueError):
        openclaw.resolve_operator_intent("   ")


def test_clear_results_is_a_surface_reset_not_an_intent() -> None:
    openclaw = _load_openclaw_api()
    assert openclaw.is_clear_command("clear")
    assert openclaw.is_clear_command("  CLEAR  ")
    assert not openclaw.is_clear_command("clear results")
    fragment = openclaw.clear_results()
    assert fragment == "<!-- clear -->"
    # Search intercepts clear before resolve; if it slipped through it would be QUERY.
    assert openclaw.resolve_operator_intent("clear").intent == openclaw.Intent.QUERY


# ---------------------------------------------------------------------------
# 2. Pure confirmation gate for link admission
# ---------------------------------------------------------------------------


def test_link_waits_for_confirmation_before_admission() -> None:
    openclaw = _load_openclaw_api()
    admitted: list[str] = []

    def fake_admit(url: str) -> str:
        admitted.append(url)
        return "job-42"

    pending = openclaw.prepare_link_admission("https://www.youtube.com/watch?v=abc123")
    assert pending.intent == openclaw.Intent.LINK
    assert pending.target == "https://www.youtube.com/watch?v=abc123"
    assert pending.confirmed is False
    assert admitted == []

    with pytest.raises(openclaw.ConfirmationRequiredError):
        openclaw.confirm_link_admission(pending, confirmed=False, admit=fake_admit)
    assert admitted == []

    job_id = openclaw.confirm_link_admission(pending, confirmed=True, admit=fake_admit)
    assert job_id == "job-42"
    assert admitted == ["https://www.youtube.com/watch?v=abc123"]


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/video.mp4",
        "not-a-url",
    ],
)
def test_prepare_link_admission_rejects_non_http_urls(bad_url: str) -> None:
    openclaw = _load_openclaw_api()
    with pytest.raises(ValueError):
        openclaw.prepare_link_admission(bad_url)


# ---------------------------------------------------------------------------
# 3. Question reads ledger and changes nothing
# ---------------------------------------------------------------------------


def test_question_reads_ledger_and_changes_nothing() -> None:
    openclaw = _load_openclaw_api()

    class StubLedger:
        def __init__(self) -> None:
            self.reads: list[str] = []
            self.writes: list[str] = []

        def query(self, question: str) -> str:
            self.reads.append(question)
            return "3 completed jobs today"

        def insert_job(self, *_args: object, **_kwargs: object) -> None:
            self.writes.append("insert_job")

    ledger = StubLedger()
    fragment = openclaw.answer_question("how many jobs finished?", ledger_reader=ledger.query)

    assert ledger.reads == ["how many jobs finished?"]
    assert ledger.writes == []
    assert isinstance(fragment, str)
    assert "3 completed jobs today" in fragment


def test_question_escapes_html_from_ledger_text() -> None:
    openclaw = _load_openclaw_api()
    payload = "<script>alert(\"x\")</script> & 'q'"

    fragment = openclaw.answer_question("anything", ledger_reader=lambda _q: payload)

    assert "<script>" not in fragment
    assert "</script>" not in fragment
    assert "&lt;script&gt;" in fragment
    assert "&amp;" in fragment
    assert "&quot;x&quot;" in fragment
    assert "&#x27;q&#x27;" in fragment


def test_question_refuses_blank_text() -> None:
    openclaw = _load_openclaw_api()
    with pytest.raises(ValueError):
        openclaw.answer_question("   ", ledger_reader=lambda _q: "ok")


# ---------------------------------------------------------------------------
# 4. Watch attaches to a job id for SSE (contract shape)
# ---------------------------------------------------------------------------


def test_watch_returns_sse_handle_for_job_id() -> None:
    openclaw = _load_openclaw_api()
    handle = openclaw.attach_watch("job-123", status="PROCESSING", current_step="probe")

    assert handle.job_id == "job-123"
    assert handle.events_url == "/jobs/job-123/events"
    assert handle.hx_ext == "sse"
    assert 'hx-ext="sse"' in handle.html
    assert 'sse-swap="message"' in handle.html
    assert "/jobs/job-123/events" in handle.html
    assert "status PROCESSING · step probe" in handle.html
    assert openclaw.watch_stream_html(
        "job-123", status="PROCESSING", current_step="probe"
    ) in handle.html


@pytest.mark.parametrize("bad_id", ["", "   ", "../etc", "job/123", "job 123"])
def test_watch_rejects_blank_or_unsafe_job_id(bad_id: str) -> None:
    openclaw = _load_openclaw_api()
    with pytest.raises(ValueError):
        openclaw.attach_watch(bad_id)


# ---------------------------------------------------------------------------
# 5. File icon sync grant is a separate, single-use, path-scoped capability
# ---------------------------------------------------------------------------


def test_file_sync_grant_requires_confirm_and_syncs_only_granted_clip(tmp_path: Path) -> None:
    openclaw = _load_openclaw_api()
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"mp4-data")
    other = tmp_path / "clip_02.mp4"
    other.write_bytes(b"other-data")

    grant = openclaw.grant_file_sync(clip)
    assert grant.clip_path == clip.resolve()
    assert grant.capability == "sync_clip"
    assert grant.used is False

    synced: list[Path] = []

    def fake_sync(path: Path) -> None:
        synced.append(path)

    # Unconfirmed: must refuse and not sync.
    with pytest.raises(openclaw.ConfirmationRequiredError):
        openclaw.execute_file_sync(grant, clip_path=clip, confirmed=False, sync_fn=fake_sync)
    assert synced == []
    assert grant.used is False

    # Wrong path: must refuse even when confirmed.
    with pytest.raises(openclaw.CapabilityError):
        openclaw.execute_file_sync(grant, clip_path=other, confirmed=True, sync_fn=fake_sync)
    assert synced == []
    assert grant.used is False

    # Confirmed + exact granted clip: syncs once and consumes the grant.
    openclaw.execute_file_sync(grant, clip_path=clip, confirmed=True, sync_fn=fake_sync)
    assert synced == [clip.resolve()]
    assert grant.used is True

    # Grant ends when the send ends: reusing it must fail.
    with pytest.raises(openclaw.CapabilityError):
        openclaw.execute_file_sync(grant, clip_path=clip, confirmed=True, sync_fn=fake_sync)
    assert len(synced) == 1


def test_file_sync_grant_refuses_blank_or_folder(tmp_path: Path) -> None:
    openclaw = _load_openclaw_api()
    folder = tmp_path / "clips"
    folder.mkdir()
    with pytest.raises(ValueError):
        openclaw.grant_file_sync("   ")
    with pytest.raises(ValueError):
        openclaw.grant_file_sync(folder)


def test_typed_file_resolve_does_not_mint_sync_grant(tmp_path: Path) -> None:
    openclaw = _load_openclaw_api()
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"x")
    classified = openclaw.resolve_operator_intent(str(clip))
    assert classified.intent == openclaw.Intent.FILE
    assert not isinstance(classified, openclaw.FileSyncGrant)
    assert not hasattr(classified, "capability")
