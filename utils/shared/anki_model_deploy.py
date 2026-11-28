"""
Deploying a note type's card templates and styling between the repository and Anki.

Each note type under `anki/<name>/` keeps its front template, back template and
CSS as files, so they can be edited and reviewed like any other source. The
deploy script in that directory hands the directory and the model's name to
`deploy_model_templates()`, which pushes whatever differs from what Anki
currently has - showing a diff of every change it makes.
`backup_model_templates()` goes the other way, writing what Anki has into the
same files.

A note type with a single card ("Card 1") keeps its templates directly in
`anki/<name>/`. A note type with several cards keeps each card's templates in a
subdirectory named after the card (e.g. `anki/tocfl/meaning/`), and the shared
styling.css in `anki/<name>/`. When a card's name in Anki is not a good directory
name, the note type gives each card's subdirectory explicitly (e.g. Hanzi's
"Character from Hanzi" card lives in `anki/hanzi/traditional/`).
"""

import difflib
from collections.abc import Mapping, Sequence
from pathlib import Path

from .anki_utils import anki_connect_request

# ANSI colors
RED = "\033[91m"
GREEN = "\033[92m"
CYAN = "\033[96m"
RESET = "\033[0m"

FRONT_TEMPLATE_FILE = "front-template.html"
BACK_TEMPLATE_FILE = "back-template.html"
STYLING_FILE = "styling.css"

DEFAULT_CARD_NAME = "Card 1"


Cards = Sequence[str] | Mapping[str, str]
"""
A note type's cards: either their names in Anki, each kept in a subdirectory of
the same name, or a mapping from each card's name in Anki to its subdirectory.
"""


def _card_dirs(base_dir: Path, cards: Cards | None) -> dict[str, Path]:
    """
    Map each card's name to the directory holding its template files.

    With no cards given, the note type has the single default card, whose
    templates live directly in `base_dir`.
    """
    if cards is None:
        return {DEFAULT_CARD_NAME: base_dir}
    if not cards:
        raise ValueError("cards must not be empty; pass None for a single-card note type")
    if isinstance(cards, Mapping):
        return {name: base_dir / subdir for name, subdir in cards.items()}
    return {name: base_dir / name for name in cards}


def _get_current_templates(model_name: str) -> dict[str, dict[str, str]]:
    """Get a model's current templates from Anki, keyed by card name."""
    response = anki_connect_request("modelTemplates", {"modelName": model_name})
    result = response.get("result", {})
    if not result:
        raise Exception(f"Model '{model_name}' not found in Anki")
    return result


def _get_current_styling(model_name: str) -> str:
    """Get a model's current CSS styling from Anki."""
    response = anki_connect_request("modelStyling", {"modelName": model_name})
    result = response.get("result", {})
    return result.get("css", "")


def _check_card_names(model_name: str, expected: Sequence[str], actual: Sequence[str]) -> None:
    """Raise if the repository and Anki disagree about which cards the model has."""
    if set(expected) != set(actual):
        raise Exception(f"Model '{model_name}' has cards {sorted(actual)} in Anki, but the repository has templates for {sorted(expected)}")


def _normalize_whitespace(text: str) -> str:
    """Normalize whitespace for comparison."""
    return text.strip()


def _show_diff(name: str, old: str, new: str, max_lines: int = 10**9) -> None:
    """Show a compact diff of changes."""
    old_lines = old.strip().splitlines()
    new_lines = new.strip().splitlines()

    diff = list(difflib.unified_diff(old_lines, new_lines, lineterm=""))
    if len(diff) <= 2:  # Just headers, no actual diff
        return

    # Skip the --- and +++ headers
    diff_lines = diff[2:]

    print(f"    {CYAN}Diff for {name}:{RESET}")
    shown = 0
    for line in diff_lines:
        if shown >= max_lines:
            remaining = len(diff_lines) - shown
            if remaining > 0:
                print(f"    ... and {remaining} more lines")
            break
        if line.startswith("+"):
            print(f"    {GREEN}{line}{RESET}")
            shown += 1
        elif line.startswith("-"):
            print(f"    {RED}{line}{RESET}")
            shown += 1
        elif line.startswith("@@"):
            print(f"    {CYAN}{line}{RESET}")
            shown += 1


def deploy_model_templates(model_name: str, base_dir: Path, cards: Cards | None = None) -> None:
    """
    Push a note type's templates and styling to Anki, if they changed.

    Args:
        model_name: Name of the note type in Anki (e.g. "ConnectDots")
        base_dir: Directory holding styling.css, and the card templates (see module docstring)
        cards: The model's cards, each with its own subdirectory (see `Cards`);
            None for a note type with the single default card

    Raises:
        Exception: If the model does not exist in Anki, its cards differ from
            `cards`, or AnkiConnect fails
        OSError: If one of the local files is missing
    """
    print(f"Deploying {model_name} templates to Anki...")

    card_dirs = _card_dirs(base_dir, cards)
    current_templates = _get_current_templates(model_name)
    _check_card_names(model_name, list(card_dirs), list(current_templates))

    local_templates: dict[str, dict[str, str]] = {}
    templates_changed = False
    for card_name, card_dir in card_dirs.items():
        local = {
            "Front": (card_dir / FRONT_TEMPLATE_FILE).read_text(),
            "Back": (card_dir / BACK_TEMPLATE_FILE).read_text(),
        }
        local_templates[card_name] = local
        current = current_templates[card_name]
        label = "" if cards is None else f"{card_dir.name}: "
        for side, file_name in (("Front", FRONT_TEMPLATE_FILE), ("Back", BACK_TEMPLATE_FILE)):
            current_side = current.get(side, "")
            if _normalize_whitespace(local[side]) != _normalize_whitespace(current_side):
                print(f"  {label}{side} template: changed")
                _show_diff(f"{label}{file_name}", current_side, local[side])
                templates_changed = True

    updates_made: list[str] = []

    if templates_changed:
        print("  Updating templates...")
        anki_connect_request(
            "updateModelTemplates",
            {"model": {"name": model_name, "templates": local_templates}},
        )
        updates_made.append("templates")
    else:
        print("  Templates: no changes")

    # Compare and update styling
    local_css = (base_dir / STYLING_FILE).read_text()
    current_css = _get_current_styling(model_name)
    if _normalize_whitespace(local_css) != _normalize_whitespace(current_css):
        print("  Styling: changed")
        _show_diff(STYLING_FILE, current_css, local_css)
        print("  Updating styling...")
        anki_connect_request("updateModelStyling", {"model": {"name": model_name, "css": local_css}})
        updates_made.append("styling")
    else:
        print("  Styling: no changes")

    if updates_made:
        print(f"\nUpdated: {', '.join(updates_made)}")
    else:
        print("\nNo updates needed - everything is in sync.")


def _write_if_changed(path: Path, content: str) -> bool:
    """Write `content` to `path` unless it already holds it; return whether it wrote."""
    if path.exists() and path.read_text() == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return True


def backup_model_templates(model_name: str, base_dir: Path, cards: Cards | None = None) -> None:
    """
    Write a note type's templates and styling from Anki into the repository.

    The layout is the same one `deploy_model_templates()` reads, so a backup
    followed by a deploy changes nothing.

    Args:
        model_name: Name of the note type in Anki (e.g. "TOCFL")
        base_dir: Directory to write styling.css, and the card templates, into
        cards: The model's cards, each with its own subdirectory (see `Cards`);
            None for a note type with the single default card

    Raises:
        Exception: If the model does not exist in Anki, its cards differ from
            `cards`, or AnkiConnect fails
    """
    print(f"Backing up {model_name} templates from Anki...")

    card_dirs = _card_dirs(base_dir, cards)
    current_templates = _get_current_templates(model_name)
    _check_card_names(model_name, list(card_dirs), list(current_templates))

    files: dict[Path, str] = {base_dir / STYLING_FILE: _get_current_styling(model_name)}
    for card_name, card_dir in card_dirs.items():
        current = current_templates[card_name]
        files[card_dir / FRONT_TEMPLATE_FILE] = current.get("Front", "")
        files[card_dir / BACK_TEMPLATE_FILE] = current.get("Back", "")

    written = [path for path, content in files.items() if _write_if_changed(path, content)]
    for path in written:
        print(f"  Wrote {path.relative_to(base_dir)}")

    if written:
        print(f"\nUpdated {len(written)} file(s).")
    else:
        print("\nNo updates needed - everything is in sync.")
