#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "requests",
# ]
# ///

"""
Upload the set of known characters to Anki's media folder as `_known_chars.js`.

Card templates load this file to style characters that are not known yet (see
anki/tocfl/meaning/front-template.html). The leading underscore keeps Anki's
"Check Media" from deleting it as unused, while it still syncs to other devices.

The file is only re-uploaded when its contents change.
"""

import json
import sys
from pathlib import Path

# Add shared utilities to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared.anki_utils import retrieve_media_file, store_media_file
from shared.character_discovery import extract_known_chars
from shared.cli import parse_no_arguments

MEDIA_FILENAME = "_known_chars.js"


def build_known_chars_js(known_chars: set[str]) -> bytes:
    """Render the known characters as a script that sets `window.KNOWN_CHARS`."""
    chars = "".join(sorted(known_chars))
    return f"window.KNOWN_CHARS = {json.dumps(chars, ensure_ascii=False)};\n".encode()


def main() -> None:
    parse_no_arguments(__doc__)

    content = build_known_chars_js(extract_known_chars())

    if retrieve_media_file(MEDIA_FILENAME) == content:
        print(f"'{MEDIA_FILENAME}' is up to date")
        return

    store_media_file(MEDIA_FILENAME, content)


if __name__ == "__main__":
    main()
