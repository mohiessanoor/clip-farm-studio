"""CLI composition root: python -m workshop <media-file>."""

import sys
from pathlib import Path

from config import env as envfile
from config.loader import CredentialError, load_render_credentials
from workshop.align import AlignError
from workshop.cut import CutError
from workshop.probe import ProbeError
from workshop.render import render_file
from workshop.script import ScriptError
from workshop.semantic import SemanticError
from workshop.transcript import TranscriptError


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m workshop <media-file>", file=sys.stderr)
        return 2
    envfile.load_env()
    try:
        creds = load_render_credentials()
        media = Path(argv[1])
        output, _decisions, _signals = render_file(media, creds, stream=media.stem)
    except (
        CredentialError,
        ProbeError,
        TranscriptError,
        ScriptError,
        AlignError,
        CutError,
        SemanticError,
    ) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(output[0].path.parent.parent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
