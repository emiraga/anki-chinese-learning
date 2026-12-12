#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "requests",
# ]
# ///
"""
Find review cards that were pushed into the future by a manual reschedule (e.g.
distribute_reviews.py or "Set due date") and have not been reviewed since.

A card matches when:
  - it is a review card due after today,
  - the last entry in its review log is a manual (type 4) entry, i.e. it was
    rescheduled after its last real review, so it has not been seen since.

By default this only reports the cards. Use --tag to tag their notes so they can
be browsed in Anki, and/or --set-due to move them back (e.g. "0" for today, or
"0-6" to spread them randomly over the next week).

Examples:
    ./find_pushed_reviews.py
    ./find_pushed_reviews.py --deck "Chinese::.Phrases"
    ./find_pushed_reviews.py --tag pushed_reviews
    ./find_pushed_reviews.py --set-due 0-6 --dry-run
    ./find_pushed_reviews.py --set-due 0-6
"""

import argparse
import collections
import datetime
import sys
from pathlib import Path

# Add shared utilities to path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from shared.anki_utils import (
    MANUAL_REVLOG_TYPE,
    add_tags,
    cards_to_notes,
    find_cards_by_query,
    get_reviews_of_cards,
    set_due_date,
)


def build_candidate_query(deck: str) -> str:
    """
    Anki search query for non-suspended review cards due after today.

    prop:due>0 matches review cards whose due date is after today; -is:learn
    excludes (re)learning cards, whose due is a timestamp rather than a day.
    """
    return f'deck:"{deck}" -is:suspended is:review -is:learn prop:due>0'


def find_pushed_cards(card_ids: list[int]) -> dict[int, datetime.datetime]:
    """
    Keep the cards whose last review-log entry is a manual reschedule.

    Returns:
        Mapping of card id -> local time of that last manual reschedule
    """
    reviews = get_reviews_of_cards(card_ids)
    pushed: dict[int, datetime.datetime] = {}
    for card_id in card_ids:
        log = reviews.get(card_id, [])
        if log and log[-1]["type"] == MANUAL_REVLOG_TYPE:
            pushed[card_id] = datetime.datetime.fromtimestamp(log[-1]["id"] / 1000, datetime.UTC).astimezone()
    return pushed


def main() -> None:
    parser = argparse.ArgumentParser(description="Find review cards pushed into the future by a manual reschedule and not reviewed since.")
    parser.add_argument("--deck", default="Chinese", help="Deck name to search (default: Chinese)")
    parser.add_argument("--tag", help="Add this tag to the notes of the found cards")
    parser.add_argument(
        "--set-due",
        help='Move the found cards to this due date, in Anki set-due-date syntax: "0" = today, "0-6" = random within a week',
    )
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without changing any cards")
    args = parser.parse_args()

    query = build_candidate_query(args.deck)
    print(f"Candidate query: {query}")
    card_ids = sorted(find_cards_by_query(query))
    print(f"Found {len(card_ids)} review card(s) due after today")

    pushed = find_pushed_cards(card_ids)
    print(f"{len(pushed)} of them were manually rescheduled after their last review")

    if not pushed:
        return

    print("\nBy reschedule date:")
    per_day = collections.Counter(when.date() for when in pushed.values())
    for day, count in sorted(per_day.items()):
        print(f"  {day}: {count} card(s)")

    pushed_ids = sorted(pushed)
    if args.dry_run:
        if args.tag:
            print(f"\n(dry run) Would tag the notes of {len(pushed_ids)} card(s) with '{args.tag}'")
        if args.set_due:
            print(f"\n(dry run) Would set {len(pushed_ids)} card(s) due '{args.set_due}'")
        return

    if args.tag:
        note_ids = cards_to_notes(pushed_ids)
        add_tags(note_ids, args.tag)
        print(f"\n✓ Tagged {len(note_ids)} note(s) with '{args.tag}' (search: tag:{args.tag})")

    if args.set_due:
        set_due_date(pushed_ids, args.set_due)
        print(f"\n✓ Set {len(pushed_ids)} card(s) due '{args.set_due}'")


if __name__ == "__main__":
    main()
