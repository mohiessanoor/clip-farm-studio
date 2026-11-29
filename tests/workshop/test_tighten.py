"""auto-editor cuts quiet. Source word clocks are not rewritten."""

from pathlib import Path

import pytest

from workshop.tighten import tighten_argv, tighten_clip


def test_auto_editor_cuts_quiet_audio() -> None:
    argv = tighten_argv(Path("clip.mp4"), Path("clip.tight.mp4"))
    assert argv[0] == "auto-editor"
    assert "--edit" in argv
    assert argv[argv.index("--edit") + 1].startswith("audio:")
    assert "--no-open" in argv
    assert argv[argv.index("-o") + 1] == "clip.tight.mp4"


def test_a_failed_tighten_leaves_the_clip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip_000.mp4"
    clip.write_bytes(b"clip")

    def boom(_argv, **_kwargs):
        class _Done:
            returncode = 1
            stderr = "auto-editor failed"

        return _Done()

    monkeypatch.setattr("workshop.tighten.subprocess.run", boom)
    tighten_clip(clip)
    assert clip.read_bytes() == b"clip"
