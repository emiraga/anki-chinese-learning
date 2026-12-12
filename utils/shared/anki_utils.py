"""
Shared utilities for Anki Connect API interactions.

This module provides a common interface for communicating with the AnkiConnect addon.
"""

import base64
import functools
import re
from collections.abc import Iterator
from typing import Any, NotRequired, TypedDict

import requests


class AnkiField(TypedDict):
    """A single field of a note, as returned inside `notesInfo` / `cardsInfo`."""

    value: str
    order: int


class AnkiNoteInfo(TypedDict):
    """
    One entry of AnkiConnect's `notesInfo` result.

    Only the keys AnkiConnect always returns are required; `cards` and `profile`
    depend on the AnkiConnect version, so they are optional.
    """

    noteId: int
    modelName: str
    tags: list[str]
    fields: dict[str, AnkiField]
    mod: NotRequired[int]
    cards: NotRequired[list[int]]
    profile: NotRequired[str]


class AnkiCardInfo(TypedDict):
    """
    One entry of AnkiConnect's `cardsInfo` result.

    `queue` and `type` use Anki's scheduler constants (e.g. queue -1 = suspended,
    0 = new; type 0 = new). For a new card, `due` is its position in the
    new-card queue rather than a timestamp.
    """

    cardId: int
    note: int
    deckName: str
    modelName: str
    fields: dict[str, AnkiField]
    ord: int
    type: int
    queue: int
    due: int
    ivl: NotRequired[int]
    interval: NotRequired[int]
    factor: NotRequired[int]
    reps: NotRequired[int]
    lapses: NotRequired[int]
    left: NotRequired[int]
    mod: NotRequired[int]


def get_field_value(note: AnkiNoteInfo, field_name: str, default: str = "") -> str:
    """
    Read a field's value off a note, stripped of surrounding whitespace.

    Args:
        note: Note dictionary as returned by `get_notes_info`
        field_name: Name of the field to read (e.g. "Traditional")
        default: Value to return when the field is absent or empty

    Returns:
        The field's stripped value, or `default` if the field is missing or blank
    """
    field = note["fields"].get(field_name)
    if field is None:
        return default
    return field["value"].strip() or default


# How many notes/cards to fetch per `notesInfo`/`cardsInfo` request. Every
# AnkiConnect request carries ~45ms of fixed latency on top of the per-note
# cost, so small batches dominate the runtime of scripts that load thousands
# of notes (all 18k TOCFL notes: 15s in batches of 100, 7s in batches of 1000),
# while one huge request gains little more and makes a single response large.
ANKI_FETCH_BATCH_SIZE = 1000

# Review-log entry type for manual changes (set due date, forget, ...), see AnkiReview.
MANUAL_REVLOG_TYPE = 4


def anki_connect_request(action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Send a request to AnkiConnect.

    Args:
        action: The AnkiConnect action to perform
        params: Parameters for the action

    Returns:
        Response from AnkiConnect

    Raises:
        Exception: If the request fails or AnkiConnect returns an error
    """
    if params is None:
        params = {}

    request_data = {"action": action, "params": params, "version": 6}

    try:
        response = requests.post("http://localhost:8765", json=request_data)
        response.raise_for_status()
        result = response.json()
    except requests.exceptions.RequestException as e:
        raise Exception(f"Error connecting to AnkiConnect: {e}") from e

    if result.get("error"):
        raise Exception(f"AnkiConnect error: {result['error']}")

    return result


# A deck path component starting with this character stands for "any single
# Latin letter here", e.g. "Chinese::.Connect" matches "Chinese::aConnect".
# The Chinese subdecks carry a sort-order letter prefix that changes whenever
# the decks are reordered, so scripts refer to them without it.
DECK_LETTER_PLACEHOLDER = "."

# A `deck:` term in an Anki search query, either quoted or bare.
_DECK_SEARCH_TERM = re.compile(r'(?P<prefix>(?<!\S)-?deck:)(?:"(?P<quoted>[^"]*)"|(?P<bare>[^\s"]+))')


def match_deck_name(pattern: str, deck_names: list[str]) -> str:
    """
    Resolve the placeholder components of a deck name against the existing decks.

    Each `::`-separated component starting with `DECK_LETTER_PLACEHOLDER` has the
    placeholder replaced by the one Latin letter that makes it an existing deck.
    Other components are kept verbatim (so Anki wildcards like `*` still work).

    Args:
        pattern: Deck name, e.g. "Chinese::.Connect" or "Chinese::.Phrases::*"
        deck_names: All deck names in the collection

    Returns:
        The deck name with every placeholder resolved

    Raises:
        Exception: If a placeholder component matches no deck, or more than one
    """
    components = pattern.split("::")
    if not any(c.startswith(DECK_LETTER_PLACEHOLDER) for c in components):
        return pattern

    existing = [name.split("::") for name in deck_names]
    resolved: list[str] = []
    for i, component in enumerate(components):
        if not component.startswith(DECK_LETTER_PLACEHOLDER):
            resolved.append(component)
            continue
        regex = re.compile("[A-Za-z]" + re.escape(component[len(DECK_LETTER_PLACEHOLDER) :]))
        candidates = sorted({parts[i] for parts in existing if len(parts) > i and parts[:i] == resolved and regex.fullmatch(parts[i])})
        if len(candidates) != 1:
            parent = "::".join(resolved) or "<top level>"
            found = f"found {candidates}" if candidates else "found none"
            raise Exception(f"Deck '{pattern}': expected exactly one deck matching '{component}' under '{parent}', {found}")
        resolved.append(candidates[0])
    return "::".join(resolved)


def resolve_deck_name(pattern: str) -> str:
    """
    Resolve the `DECK_LETTER_PLACEHOLDER` components of a deck name via AnkiConnect.

    A name without placeholders is returned as-is without contacting Anki.

    Args:
        pattern: Deck name, e.g. "Chinese::.Connect"

    Returns:
        The actual deck name, e.g. "Chinese::aConnect"
    """
    if not any(c.startswith(DECK_LETTER_PLACEHOLDER) for c in pattern.split("::")):
        return pattern
    return match_deck_name(pattern, _get_deck_names())


@functools.cache
def _get_deck_names() -> list[str]:
    return anki_connect_request("deckNames")["result"]


def resolve_deck_query(query: str) -> str:
    """
    Resolve deck placeholders in every `deck:` term of an Anki search query.

    Args:
        query: Anki search query, e.g. "deck:Chinese::.Connect is:due"

    Returns:
        The query with deck names resolved, e.g. 'deck:"Chinese::aConnect" is:due'
    """

    def replace(match: re.Match[str]) -> str:
        name = match.group("quoted") if match.group("quoted") is not None else match.group("bare")
        resolved = resolve_deck_name(name)
        if resolved == name:
            return match.group(0)
        return f'{match.group("prefix")}"{resolved}"'

    return _DECK_SEARCH_TERM.sub(replace, query)


def find_notes_by_query(query: str) -> list[int]:
    """
    Find notes matching a query.

    Args:
        query: Anki search query; `deck:` terms may use deck placeholders (see `resolve_deck_name`)

    Returns:
        List of note IDs
    """
    response = anki_connect_request("findNotes", {"query": resolve_deck_query(query)})
    return response.get("result", [])


def find_notes_by_type(note_type: str, extra_filter: str = "") -> list[int]:
    """
    Find all notes of a note type, reporting how many were found.

    Args:
        note_type: The note type to search (e.g. "Hanzi")
        extra_filter: Extra Anki search terms (e.g. "-is:suspended")

    Returns:
        List of note IDs
    """
    query = f"note:{note_type} {extra_filter}".strip()
    note_ids = find_notes_by_query(query)

    if note_ids:
        print(f"Found {len(note_ids)} notes of type {note_type}")
    else:
        print(f"No notes found of type {note_type}")
    return note_ids


def find_cards_by_query(query: str) -> list[int]:
    """
    Find cards matching a query.

    Args:
        query: Anki search query; `deck:` terms may use deck placeholders (see `resolve_deck_name`)

    Returns:
        List of card IDs
    """
    response = anki_connect_request("findCards", {"query": resolve_deck_query(query)})
    return response.get("result", [])


def cards_to_notes(card_ids: list[int]) -> list[int]:
    """
    Map cards to the notes they belong to.

    Args:
        card_ids: List of card IDs

    Returns:
        List of note IDs, deduplicated by AnkiConnect
    """
    if not card_ids:
        return []

    response = anki_connect_request("cardsToNotes", {"cards": card_ids})
    return response.get("result", [])


def get_cards_info(card_ids: list[int]) -> list[AnkiCardInfo]:
    """
    Get detailed information about multiple cards.

    Args:
        card_ids: List of card IDs

    Returns:
        List of card information dictionaries (includes 'note', 'queue', 'type', 'ord', ...)
    """
    if not card_ids:
        return []

    response = anki_connect_request("cardsInfo", {"cards": card_ids})
    return response.get("result", [])


def iter_cards_info(card_ids: list[int], batch_size: int = ANKI_FETCH_BATCH_SIZE) -> Iterator[AnkiCardInfo]:
    """
    Fetch cards in batches, yielding each one (see ANKI_FETCH_BATCH_SIZE).

    Args:
        card_ids: List of card IDs
        batch_size: How many cards to fetch per request

    Yields:
        Each card's information, in the order the ids were given
    """
    for i in range(0, len(card_ids), batch_size):
        yield from get_cards_info(card_ids[i : i + batch_size])


class AnkiReview(TypedDict):
    """
    One review-log entry of AnkiConnect's `getReviewsOfCards` result.

    `id` is the review time in epoch milliseconds. `type` is 0 = learn,
    1 = review, 2 = relearn, 3 = filtered, 4 = manual (e.g. set due date,
    forget). `ivl` is in days when positive and in seconds when negative.
    """

    id: int
    usn: int
    ease: int
    ivl: int
    lastIvl: int
    factor: int
    time: int
    type: int


def get_reviews_of_cards(card_ids: list[int]) -> dict[int, list[AnkiReview]]:
    """
    Get the review log of each card, oldest entry first.

    Args:
        card_ids: List of card IDs

    Returns:
        Mapping of card id -> its review-log entries
    """
    if not card_ids:
        return {}

    response = anki_connect_request("getReviewsOfCards", {"cards": card_ids})
    return {int(card_id): sorted(entries, key=lambda e: e["id"]) for card_id, entries in response["result"].items()}


def suspend_cards(card_ids: list[int]) -> None:
    """Suspend the given cards."""
    if not card_ids:
        return
    anki_connect_request("suspend", {"cards": card_ids})


def unsuspend_cards(card_ids: list[int]) -> None:
    """Unsuspend the given cards."""
    if not card_ids:
        return
    anki_connect_request("unsuspend", {"cards": card_ids})


def forget_cards(card_ids: list[int]) -> None:
    """Reset the given cards to the 'new' state, discarding scheduling history."""
    if not card_ids:
        return
    anki_connect_request("forgetCards", {"cards": card_ids})


def set_due_date(card_ids: list[int], days: str) -> None:
    """
    Set the due date of the given cards using Anki's native set-due-date syntax.

    Args:
        card_ids: List of card IDs
        days: Anki set-due-date spec, e.g. "0" (today), "3" (in 3 days),
            "3-7" (random between 3 and 7 days). A trailing "!" also resets
            the interval; without it only the due date is moved.
    """
    if not card_ids:
        return
    anki_connect_request("setDueDate", {"cards": card_ids, "days": days})


def set_card_values(values: dict[int, dict[str, int]], allow_protected_keys: bool = False) -> None:
    """
    Write raw columns of cards (e.g. `due`, `ivl`), bypassing the scheduler.

    Args:
        values: Mapping of card id -> {column name: new value}.
        allow_protected_keys: Allow writing columns AnkiConnect guards because a
            bad value can corrupt the card (e.g. `ivl`, `queue`, `type`). Without
            it, AnkiConnect rejects any write that touches one of them.

    Raises:
        Exception: If AnkiConnect rejects any of the writes.
    """
    items = list(values.items())
    for i in range(0, len(items), 100):
        chunk = items[i : i + 100]
        actions = [
            {
                "action": "setSpecificValueOfCard",
                "params": {
                    "card": card_id,
                    "keys": list(columns),
                    "newValues": list(columns.values()),
                    "warning_check": allow_protected_keys,
                },
            }
            for card_id, columns in chunk
        ]
        results = anki_connect_request("multi", {"actions": actions})["result"]
        for (card_id, columns), result in zip(chunk, results, strict=True):
            # setSpecificValueOfCard returns [True] on success, [[False, message]]
            # if the write raised, and a bare False if the request was refused
            # (e.g. a protected key without warning_check). `multi` reports a
            # failed action as a dict holding the error message.
            if not isinstance(result, list) or any(entry is not True for entry in result):
                raise Exception(f"Failed to set {columns} on card {card_id}: {result}")


def move_cards_to_deck(card_ids: list[int], deck: str) -> None:
    """
    Move the given cards to the specified deck, creating it if needed.

    Args:
        card_ids: List of card IDs to move
        deck: Name of the destination deck (e.g. "Chinese::.MediaClips"; see `resolve_deck_name`)
    """
    if not card_ids:
        return
    deck = resolve_deck_name(deck)
    anki_connect_request("changeDeck", {"cards": card_ids, "deck": deck})
    print(f"Moved {len(card_ids)} card(s) to deck '{deck}'")


def add_tags(note_ids: list[int], tags: str) -> None:
    """Add the given space-separated tags to the notes."""
    if not note_ids:
        return
    anki_connect_request("addTags", {"notes": note_ids, "tags": tags})


def remove_tags(note_ids: list[int], tags: str) -> None:
    """Remove the given space-separated tags from the notes."""
    if not note_ids:
        return
    anki_connect_request("removeTags", {"notes": note_ids, "tags": tags})


def get_notes_info(note_ids: list[int]) -> list[AnkiNoteInfo]:
    """
    Get detailed information about multiple notes.

    Args:
        note_ids: List of note IDs

    Returns:
        List of note information dictionaries
    """
    if not note_ids:
        return []

    response = anki_connect_request("notesInfo", {"notes": note_ids})

    if response and response.get("result"):
        return response["result"]

    raise Exception("Failed to fetch notes")


def add_note(deck: str, model: str, fields: dict[str, str], tags: list[str] | None = None) -> int:
    """
    Create a new note.

    Args:
        deck: Deck the note's cards go into (e.g. "Chinese::.CharsProps"; see `resolve_deck_name`)
        model: Note type to use (e.g. "Hanzi")
        fields: Field values for the new note
        tags: Tags to put on the note

    Returns:
        The new note's id

    Raises:
        Exception: If AnkiConnect refuses to create the note (e.g. a duplicate)
    """
    deck = resolve_deck_name(deck)
    response = anki_connect_request(
        "addNote",
        {"note": {"deckName": deck, "modelName": model, "fields": fields, "tags": tags or []}},
    )

    note_id = response.get("result")
    if not note_id:
        raise Exception(f"Failed to create {model} note in deck '{deck}': {response}")
    return note_id


def delete_notes(note_ids: list[int]) -> None:
    """Delete the given notes together with all their cards and review history."""
    if not note_ids:
        return
    anki_connect_request("deleteNotes", {"notes": note_ids})


def get_note_info(note_id: int) -> AnkiNoteInfo:
    """
    Get detailed information about a single note.

    Args:
        note_id: The note ID

    Returns:
        The note's information

    Raises:
        Exception: If no note has that id
    """
    notes = get_notes_info([note_id])
    if not notes:
        raise Exception(f"No note found for ID {note_id}")
    return notes[0]


def iter_notes_info(note_ids: list[int], batch_size: int = ANKI_FETCH_BATCH_SIZE) -> Iterator[AnkiNoteInfo]:
    """
    Fetch notes in batches, yielding each one.

    Callers that hold thousands of note ids fetch them in batches rather than
    in one request (see ANKI_FETCH_BATCH_SIZE).

    Args:
        note_ids: List of note IDs
        batch_size: How many notes to fetch per request

    Yields:
        Each note's information, in the order the ids were given
    """
    for i in range(0, len(note_ids), batch_size):
        yield from get_notes_info(note_ids[i : i + batch_size])


def get_meaning_field(note: AnkiNoteInfo) -> str:
    """
    Get the meaning from a note, preferring "Meaning 2" over "Meaning".

    Args:
        note: Note dictionary with fields

    Returns:
        The meaning value, trying "Meaning 2" first, then "Meaning"
    """
    return get_field_value(note, "Meaning 2") or get_field_value(note, "Meaning")


def update_note_fields(note_id: int, fields: dict[str, str]) -> None:
    """
    Update fields on an existing note.

    Args:
        note_id: The note ID to update
        fields: Dictionary of field names to new values

    Raises:
        Exception: If the update fails
    """
    anki_connect_request("updateNoteFields", {"note": {"id": note_id, "fields": fields}})


def store_media_file(filename: str, data: bytes) -> str:
    """
    Store a file in Anki's media collection.

    Args:
        filename: Name of the file in Anki's media folder
        data: Raw file contents

    Returns:
        The stored filename as reported by AnkiConnect

    Raises:
        Exception: If AnkiConnect fails or reports an error
    """
    encoded = base64.b64encode(data).decode("utf-8")
    response = anki_connect_request("storeMediaFile", {"filename": filename, "data": encoded})

    stored = response.get("result")
    if not stored:
        raise Exception(f"Failed to store media file '{filename}' in Anki")
    print(f"Stored '{filename}' in Anki's media collection")
    return stored


def retrieve_media_file(filename: str) -> bytes | None:
    """
    Read a file from Anki's media collection.

    Args:
        filename: Name of the file in Anki's media folder

    Returns:
        The raw file contents, or None when the file does not exist
    """
    response = anki_connect_request("retrieveMediaFile", {"filename": filename})
    encoded = response.get("result")
    if not encoded:
        return None
    return base64.b64decode(encoded)


def update_note_audio_field(note_id: int, audio_filename: str, field_name: str = "Audio") -> None:
    """
    Update an audio field of a note with a [sound:...] tag.

    Args:
        note_id: The note ID to update
        audio_filename: Name of the audio file in Anki's media collection
        field_name: Name of the audio field to update (default "Audio")

    Raises:
        Exception: If the update fails
    """
    update_note_fields(note_id, {field_name: f"[sound:{audio_filename}]"})
    print(f"Updated {field_name} field for note {note_id}")
