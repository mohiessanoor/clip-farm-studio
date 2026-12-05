"""A hook banner is paint. The highlight script still owns the words."""

from pathlib import Path

import pytest

from workshop.polish import banner_argv, hook_from_script, overlay_hook


def test_the_hook_is_the_first_sentence_of_the_highlight() -> None:
    script = "He clutched the 1v5. Then the chat exploded after the reset."
    assert hook_from_script(script) == "He clutched the 1v5."


def test_drawtext_holds_the_hook_for_three_seconds(tmp_path: Path) -> None:
    font = tmp_path / "bold.ttf"
    font.write_bytes(b"font")
    argv = banner_argv(Path("clip.mp4"), Path("clip.banner.mp4"), "He clutched the 1v5.", font)
    graph = argv[argv.index("-vf") + 1]
    assert "drawtext=" in graph
    assert "He clutched the 1v5." in graph
    assert "enable='lt(t,3)'" in graph
    assert "fontfile=" in graph


def test_a_failed_banner_leaves_the_clip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip_000.mp4"
    clip.write_bytes(b"clip")
    font = tmp_path / "bold.ttf"
    font.write_bytes(b"font")
    monkeypatch.setattr("workshop.polish.bold_font", lambda: font)

    def boom(_argv, **_kwargs):
        class _Done:
            returncode = 1
            stderr = "drawtext failed"

        return _Done()

    monkeypatch.setattr("workshop.polish.subprocess.run", boom)
    overlay_hook(clip, "He clutched the 1v5.")
    assert clip.read_bytes() == b"clip"
