#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "requests",
# ]
# ///
"""
Back up Hanzi templates ("traditional" and "simplified" cards) and styling from Anki into this directory.

Use this after editing the templates in Anki's own editor, so the repository
catches up; ./deploy.py pushes the files back. The copying itself is shared with
the other note types (see utils/shared/anki_model_deploy.py).
"""

import sys
from pathlib import Path

# Add shared utilities to path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "utils"))
from shared.anki_model_deploy import backup_model_templates
from shared.cli import parse_no_arguments

MODEL_NAME = "Hanzi"
# Card name in Anki -> subdirectory holding its templates
CARDS = {"Character from Hanzi": "traditional", "Character from Simplified": "simplified"}


def main() -> None:
    parse_no_arguments(__doc__)

    backup_model_templates(MODEL_NAME, Path(__file__).resolve().parent, CARDS)


if __name__ == "__main__":
    main()
