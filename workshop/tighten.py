"""Cut pauses and quiet breaths on a clip file. The transcript still owns the clocks."""

import subprocess
from pathlib import Path

_THRESHOLD = "0.06"
_MARGIN = "0.12s"


def tighten_argv(source: Path, destination: Path) -> list[str]:
    return [
        "auto-editor",
        str(source),
        "--edit",
        f"audio:threshold={_THRESHOLD}",
        "--margin",
        _MARGIN,
        "--no-open",
        "-o",
        str(destination),
    ]


def tighten_clip(path: Path) -> None:
    """Replace the file in place when auto-editor succeeds. Leave it when it does not."""
    if not path.is_file():
        return
    tightened = path.with_name(f"{path.stem}.tight{path.suffix}")
    completed = subprocess.run(
        tighten_argv(path, tightened),
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0 or not tightened.is_file():
        if tightened.is_file():
            tightened.unlink()
        return
    tightened.replace(path)
