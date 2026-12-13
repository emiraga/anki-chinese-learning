#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "requests",
# ]
# ///
"""
Set the "Not Listening Sentence" field on the TOCFL card currently shown in Anki's reviewer.

By default, clears the field to an empty string "". Pass "1" to set it to "1".
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add shared utilities to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared.anki_utils import anki_connect_request, cards_to_notes, get_field_value, get_note_info, update_note_fields

_NOTE_TYPE = "TOCFL"
_FIELD_NAME = "Not Listening Sentence"


def current_note_id() -> int:
    """
    Return the note id of the card shown in Anki's reviewer.

    Raises:
        RuntimeError: If no card is being reviewed, or it is not a TOCFL card
    """
    card = anki_connect_request("guiCurrentCard")["result"]
    if not card:
        raise RuntimeError("No card is being reviewed in Anki - open the reviewer on a TOCFL card first")
    if card["modelName"] != _NOTE_TYPE:
        raise RuntimeError(f"The current card is a {card['modelName']} card, not {_NOTE_TYPE}")
    return cards_to_notes([card["cardId"]])[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "value",
        nargs="?",
        choices=("", "1"),
        default="",
        help='Value to set ("1"), or omit to clear to "".',
    )
    args = parser.parse_args()

    note_id = current_note_id()
    note_info = get_note_info(note_id)
    previous = get_field_value(note_info, _FIELD_NAME)

    update_note_fields(note_id, {_FIELD_NAME: args.value})
    print(f"Note {note_id} ({get_field_value(note_info, 'Traditional')}): {_FIELD_NAME}: {previous!r} -> {args.value!r}")


if __name__ == "__main__":
    main()
