#!/usr/bin/env -S uv run

"""
Script to create and update ConnectDots notes in Anki.

ConnectDots notes have these fields:
- Key: unique lookup identifier
- Left: comma-separated list of elements
- Right: comma-separated list of elements (same count as Left)
- Explanation: comma-separated explanations (optional)
- Fake Right: right values from sibling notes for increased difficulty (optional)

The script supports multiple generator types, each with different query criteria
and element mapping logic.

Tests: See test_connect_dots_notes.py (run with: uv run test_connect_dots_notes.py)
"""

import argparse
import hashlib
import json
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict

# Add parent directory to path for shared imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from shared.anki_utils import (
    add_note,
    find_cards_by_query,
    find_notes_by_query,
    get_field_value,
    get_meaning_field,
    get_notes_info,
    iter_notes_info,
    set_due_date,
    update_note_fields,
)
from shared.character_discovery import normalize_cjk_char
from shared.pinyin_utils import (
    get_tone_number,
    pinyin_to_zhuyin_toneless,
    pinyin_with_zhuyin,
    remove_tone_marks,
    syllable_with_tone,
)
from shared.project_paths import load_pos_colors, load_pos_mapping, load_pos_sentences

# Thresholds for automatic generator creation
SOUND_COMPONENT_MIN_COUNT = 3  # Minimum characters sharing a sound component
SYLLABLE_MIN_COUNT = 3  # Minimum characters sharing a syllable
TWO_CHAR_PHRASE_MIN_COUNT = 3  # Minimum two-char phrases sharing a character
MAX_ITEMS_PER_NOTE = 10  # Maximum items per ConnectDots note before splitting
POS_SENTENCE_FAKE_COUNT = 3  # Minimum number of POS codes not in a sentence, offered as decoys
# POS codes never picked as random decoys: phrases and idioms are too easy to rule out
POS_SENTENCE_NON_DECOY_CODES = {"Ph", "Id"}

# Fields of the ConnectDots note type that this script writes.
NOTE_FIELDS = ["Key", "Left", "Right", "Explanation", "Fake Right", "Configuration"]

# Options of the "Configuration" field (a JSON object) and their defaults, which
# apply when an option is left out. Keep in sync with CONFIGURATION_OPTIONS in
# anki/connect-dots/front-template.html.
#   leftOrder:  "shuffled" | "fixed"          - "fixed" keeps the left items in order
#   rightOrder: "shuffled" | "tone" | "alphabetical" - "tone" lists right items by tone 1-5,
#                                               "alphabetical" in alphabetical order
#   colorBy:    "palette"  | "tone" | "fixed" - "tone" colors pronunciations by tone,
#                                               "fixed" uses the colors of rightColors
#   rightColors: {right value: "#rrggbb"}     - required by, and only allowed with,
#                                               colorBy "fixed"; has no default
RightOrder = Literal["shuffled", "tone", "alphabetical"]

CONFIGURATION_DEFAULTS = {"leftOrder": "shuffled", "rightOrder": "shuffled", "colorBy": "palette"}

# Tags to generate Hanzi-to-Pinyin ConnectDots notes for (using TagHanziToPinyin generator)
# Full tag names in format "prefix::name"
HANZI_TO_PINYIN_TAGS = [
    "prop::square",
    "prop::fork",
    "prop::pendant",
    "prop::water-around-the-house",
    "prop::buddhist-temple",
    "prop::arrow",
    "prop::monkey",
    "prop::cloth-filter",
    "prop::shrine",
    "prop::shrine-gate",
    "prop-top::sheep",
    "prop-bottom::child",
    "prop-bottom::silk",
    "prop-left::slice-of-a-tree",
    "prop-right::hook",
    "prop::helmet",
    "prop-left::boat",
    "prop::the-one-who-makes",
    "prop::fountain",
    "prop-left::foot",
    "prop-bottom::narrow-meat",
    "prop::long-roots",
    "prop::salt-shake",
    "prop-right::boa-constrictor-snake",
    "prop::folded-hands",
    "prop::grape-vines",
    "prop-left::sea-shell",
    "prop::pump",
    "prop-top::turkey",
    "prop::ale-brother",
]

# Tag intersections for Hanzi-to-Pinyin notes - notes must have ALL listed tags.
# Each entry pairs a key name with the list of full tags a note must carry.
HANZI_TO_PINYIN_INTERSECTIONS: list[tuple[str, list[str]]] = [
    ("small-table+insect", ["prop::small-table", "prop::insect"]),
    ("square+walking-legs", ["prop-right::walking-legs", "prop::square"]),
    ("left-moon-mean", ["prop-left::narrow-meat", "prop-left::moon"]),
]

# Tag unions for Hanzi-to-Pinyin notes - notes must have AT LEAST ONE of the listed tags.
# Each entry pairs a key name with the list of full tags to combine.
HANZI_TO_PINYIN_UNIONS: list[tuple[str, list[str]]] = [
    ("saloon-doors+sword-fight", ["prop-top::saloon-doors", "prop::sword-fight"]),
]

# Custom hanzi sets - manually curated character groups (using CustomHanziToPinyin generator)
# Format: 'key_name': 'characters_as_string'
CUSTOM_HANZI_TO_PINYIN_SETS = {
    "continuedrama": "繼續戲劇",
    "zhe-zhi": "這者折稚址質",
    "filler-sounds": "啦呵哦嗯阿呀喔哈耶",
    "top-hat-simple": "宜牢穴它宅",
    "top-cover-or-roof": "軍冠冥宿寂它宅牢",
    "scarecrow-like": "辛幸辜",
    "people-standing": "來夾",
    "tree-like": "夫未末美失朱犬尖天",
    "city-on-a-hill-left": "陳陣隊阿限陸陀陪",
}

# Combined sound components - for sound components that don't have enough chars individually
# Format: 'key_name': ['component1', 'component2', ...]
COMBINED_SOUND_COMPONENTS_TO_PINYIN: dict[str, list[str]] = {
    "朝+苗": ["朝", "苗"],
    "到+列": ["到", "列"],
    "侖+龠": ["侖", "龠"],
    "敖+敫": ["敖", "敫"],
}

# Tags to generate ConnectDots notes for (using TagTraditionalToMeaning generator)
# Note: Do NOT include 'tag:' prefix - it's added automatically in the query
TAG_TRADITIONAL_MEANING = [
    "chinese::category::food",
    "chinese::category::time-of-the-day",
    "chinese::category::touch",
    "chinese::category::frequency-of-doing",
    "chinese::category::protect-care",
    "chinese::category::strength",
    "chinese::category::conditional-modals",
    "chinese::category::conditional-conjunctions",
    "chinese::category::situation",
]

# Whitelist for two-character phrase generators (by common character)
# Only characters in this list will have ConnectDots notes generated
TWO_CHAR_PHRASE_WHITELIST = [
    "如",
    "例",
    "列",
    "隨",
]


@dataclass
class HanziNote:
    """Pre-fetched data for a single Hanzi note"""

    note_id: int
    traditional: str
    pinyin: str
    meaning: str
    sound_component: str
    tags: set[str]

    @property
    def syllable(self) -> str:
        """Get the syllable (pinyin without tone marks)"""
        return remove_tone_marks(self.pinyin) if self.pinyin else ""

    @property
    def tone(self) -> int | None:
        """Get the tone number (1-5)"""
        return get_tone_number(self.pinyin) if self.pinyin else None


@dataclass
class TOCFLNote:
    """Pre-fetched data for a single TOCFL note"""

    note_id: int
    traditional: str
    meaning: str


@dataclass
class HanziDataStore:
    """
    Pre-fetched Hanzi and TOCFL data for efficient in-memory lookups.

    This avoids making many individual API calls by fetching all data upfront.
    """

    hanzi_notes: list[HanziNote] = field(default_factory=lambda: list[HanziNote]())
    tocfl_notes: list[TOCFLNote] = field(default_factory=lambda: list[TOCFLNote]())

    # Indexes for fast lookup
    _hanzi_by_traditional: dict[str, HanziNote] = field(default_factory=lambda: dict[str, HanziNote]())
    _hanzi_by_sound_component: dict[str, list[HanziNote]] = field(default_factory=lambda: dict[str, list[HanziNote]]())
    _hanzi_by_syllable: dict[str, list[HanziNote]] = field(default_factory=lambda: dict[str, list[HanziNote]]())
    _hanzi_by_tag: dict[str, list[HanziNote]] = field(default_factory=lambda: dict[str, list[HanziNote]]())
    _tocfl_two_char: list[TOCFLNote] = field(default_factory=lambda: list[TOCFLNote]())

    def build_indexes(self) -> None:
        """Build lookup indexes after loading notes"""
        self._hanzi_by_traditional.clear()
        self._hanzi_by_sound_component.clear()
        self._hanzi_by_syllable.clear()
        self._hanzi_by_tag.clear()
        self._tocfl_two_char.clear()

        for note in self.hanzi_notes:
            # Index by traditional character
            if note.traditional:
                self._hanzi_by_traditional[note.traditional] = note

            # Index by sound component
            if note.sound_component:
                if note.sound_component not in self._hanzi_by_sound_component:
                    self._hanzi_by_sound_component[note.sound_component] = []
                self._hanzi_by_sound_component[note.sound_component].append(note)

            # Index by syllable (only single characters)
            if note.traditional and len(note.traditional) == 1 and note.syllable:
                if note.syllable not in self._hanzi_by_syllable:
                    self._hanzi_by_syllable[note.syllable] = []
                self._hanzi_by_syllable[note.syllable].append(note)

            # Index by tag
            for tag in note.tags:
                if tag not in self._hanzi_by_tag:
                    self._hanzi_by_tag[tag] = []
                self._hanzi_by_tag[tag].append(note)

        # Index two-character TOCFL notes
        for note in self.tocfl_notes:
            if note.traditional and len(note.traditional) == 2:
                self._tocfl_two_char.append(note)

    def get_by_traditional(self, char: str) -> HanziNote | None:
        """Get a Hanzi note by its traditional character"""
        return self._hanzi_by_traditional.get(char)

    def get_by_sound_component(self, component: str) -> list[HanziNote]:
        """Get all Hanzi notes with a specific sound component"""
        return self._hanzi_by_sound_component.get(component, [])

    def get_by_syllable(self, syllable: str) -> list[HanziNote]:
        """Get all single-character Hanzi notes with a specific syllable"""
        return self._hanzi_by_syllable.get(syllable.lower(), [])

    def get_by_tag(self, tag: str) -> list[HanziNote]:
        """Get all Hanzi notes with a specific tag"""
        return self._hanzi_by_tag.get(tag, [])

    def get_single_char_hanzi(self) -> list[HanziNote]:
        """Get all single-character Hanzi notes"""
        return [n for n in self.hanzi_notes if n.traditional and len(n.traditional) == 1]

    def get_two_char_tocfl(self) -> list[TOCFLNote]:
        """Get all two-character TOCFL notes"""
        return self._tocfl_two_char

    def get_two_char_tocfl_by_character(self, char: str) -> list[TOCFLNote]:
        """Get all two-character TOCFL notes containing a specific character"""
        return [n for n in self._tocfl_two_char if char in n.traditional]

    def get_all_traditional_chars(self) -> set[str]:
        """Get all unique single traditional characters"""
        return {normalize_cjk_char(n.traditional) for n in self.hanzi_notes if n.traditional and len(n.traditional) == 1}

    def get_sound_component_counts(self) -> dict[str, int]:
        """Get count of characters per sound component"""
        return {k: len(v) for k, v in self._hanzi_by_sound_component.items()}

    def get_syllable_counts(self) -> dict[str, int]:
        """Get count of characters per syllable"""
        return {k: len(v) for k, v in self._hanzi_by_syllable.items()}

    def stats(self) -> dict[str, int]:
        """Return statistics about the data store"""
        return {
            "hanzi_notes": len(self.hanzi_notes),
            "tocfl_notes": len(self.tocfl_notes),
            "unique_sound_components": len(self._hanzi_by_sound_component),
            "unique_syllables": len(self._hanzi_by_syllable),
            "unique_tags": len(self._hanzi_by_tag),
            "two_char_tocfl": len(self._tocfl_two_char),
        }


# Global data store instance
_data_store: HanziDataStore | None = None


def get_data_store() -> HanziDataStore:
    """Get the global data store, raising an error if not initialized"""
    if _data_store is None:
        raise RuntimeError("Data store not initialized. Call load_all_data() first.")
    return _data_store


def load_all_data() -> HanziDataStore:
    """
    Load all Hanzi and TOCFL notes from Anki into the global data store.

    This should be called once at startup before running any generators.

    Returns:
        The initialized HanziDataStore
    """
    global _data_store

    print("Loading all Hanzi notes from Anki...")

    # Fetch all unsuspended Hanzi notes
    hanzi_ids = find_notes_by_query("note:Hanzi -is:suspended")

    print(f"  Found {len(hanzi_ids)} Hanzi notes, fetching details...")

    hanzi_notes: list[HanziNote] = [
        HanziNote(
            note_id=note["noteId"],
            traditional=get_field_value(note, "Traditional"),
            pinyin=get_field_value(note, "Pinyin"),
            meaning=get_meaning_field(note),
            sound_component=get_field_value(note, "Sound component character"),
            tags=set(note.get("tags", [])),
        )
        for note in iter_notes_info(hanzi_ids)
    ]

    print(f"  Loaded {len(hanzi_notes)} Hanzi notes")

    # Fetch all unsuspended TOCFL notes
    print("Loading all TOCFL notes from Anki...")
    tocfl_ids = find_notes_by_query("note:TOCFL -is:suspended")

    print(f"  Found {len(tocfl_ids)} TOCFL notes, fetching details...")

    tocfl_notes: list[TOCFLNote] = [
        TOCFLNote(
            note_id=note["noteId"],
            traditional=get_field_value(note, "Traditional"),
            meaning=get_meaning_field(note),
        )
        for note in iter_notes_info(tocfl_ids)
    ]

    print(f"  Loaded {len(tocfl_notes)} TOCFL notes")

    # Create and populate the data store
    _data_store = HanziDataStore(
        hanzi_notes=hanzi_notes,
        tocfl_notes=tocfl_notes,
    )
    _data_store.build_indexes()

    stats = _data_store.stats()
    print(
        f"  Built indexes: {stats['unique_sound_components']} sound components, "
        f"{stats['unique_syllables']} syllables, {stats['unique_tags']} tags"
    )

    return _data_store


def escape_comma(text: str) -> str:
    """Replace ASCII comma with fullwidth comma + variation selector to avoid field delimiter conflicts"""
    return text.replace(",", "，︀")  # noqa: RUF001


def contains_zhuyin(text: str) -> bool:
    """
    Check whether a string contains any zhuyin (bopomofo) characters.

    Right-side values produced by pinyin generators have the form
    "pinyin (zhuyin)" (e.g. "hǎo (ㄏㄠˇ)"), so the presence of a bopomofo
    character distinguishes pronunciation right-values from meaning right-values.
    Bopomofo occupies the Unicode block U+3105..U+312F (plus the extended block
    U+31A0..U+31BF); tone marks (ˊˇˋ˙) live outside this range and are ignored.
    """
    return any("ㄅ" <= c <= "ㄯ" or "ㆠ" <= c <= "ㆿ" for c in text)


def stable_bin(value: str, num_bins: int) -> int:
    """
    Deterministically map a string to one of num_bins bins via jump consistent hash.

    The assignment depends only on `value` and `num_bins`, never on insertion
    order or surrounding items, so adding new items leaves every existing item's
    bin unchanged as long as num_bins is unchanged. When num_bins grows from n to
    n + 1, only ~1/(n + 1) of items move (all into the new bin), instead of
    nearly all items as with a plain `hash % num_bins`.

    See Lamping & Veach, "A Fast, Minimal Memory, Consistent Hash Algorithm".

    Args:
        value: The string to hash (e.g. a traditional character).
        num_bins: Number of bins (must be >= 1).

    Returns:
        A bin index in [0, num_bins).
    """
    if num_bins < 1:
        raise ValueError(f"num_bins must be >= 1, got {num_bins}")
    key = int.from_bytes(hashlib.md5(value.encode("utf-8")).digest()[:8], "big")
    bucket, candidate = -1, 0
    while candidate < num_bins:
        bucket = candidate
        key = (key * 2862933555777941757 + 1) & 0xFFFFFFFFFFFFFFFF
        candidate = int((bucket + 1) * ((1 << 31) / ((key >> 33) + 1)))
    return bucket


@dataclass
class ConnectDotsNote:
    """Represents a ConnectDots note to be created or updated"""

    key: str
    left: list[str]
    right: list[str]
    explanation: list[str] = field(default_factory=lambda: list[str]())
    fake_right: list[str] = field(default_factory=lambda: list[str]())
    # When True the order of `left` is meaningful (e.g. the words of a
    # sentence): fields keep it instead of sorting, the note is never split, and
    # the card shows it unshuffled (Configuration "leftOrder": "fixed").
    ordered: bool = False
    # How the card orders the right values (Configuration "rightOrder"):
    # "shuffled", "tone" (e.g. all tones of a syllable) or "alphabetical"
    # (e.g. parts of speech, so each one always appears in the same place).
    right_order: RightOrder = "shuffled"
    # Fixed color ("#rrggbb") of each right value, including fake_right ones,
    # e.g. the color of each part of speech. Empty to use the default colors.
    right_colors: dict[str, str] = field(default_factory=lambda: dict[str, str]())

    def __post_init__(self):
        if len(self.left) != len(self.right):
            raise ValueError(f"Left and Right must have equal lengths: left={len(self.left)}, right={len(self.right)}")
        if self.explanation and len(self.explanation) != len(self.left):
            raise ValueError(f"Explanation must have same length as Left/Right: explanation={len(self.explanation)}, left={len(self.left)}")
        overlap = sorted(set(self.right) & set(self.fake_right))
        if overlap:
            raise ValueError(f"fake_right value(s) {overlap} are also right values of note {self.key}")
        if self.right_colors:
            uncolored = sorted((set(self.right) | set(self.fake_right)) - set(self.right_colors))
            if uncolored:
                raise ValueError(f"right_colors has no color for right value(s) {uncolored} of note {self.key}")

    def get_sorted_tuples(self) -> list[tuple[str, str, str]]:
        """Get (left, right, explanation) tuples sorted by left element, or in their original order if `ordered`"""
        explanations = self.explanation or [""] * len(self.left)
        tuples = list(zip(self.left, self.right, explanations, strict=True))
        return tuples if self.ordered else sorted(tuples, key=lambda x: x[0])

    def left_str(self) -> str:
        """Get comma-separated left elements, sorted"""
        return ", ".join([escape_comma(left) for left, _, _ in self.get_sorted_tuples()])

    def right_str(self) -> str:
        """Get comma-separated right elements, sorted by corresponding left"""
        return ", ".join([escape_comma(r) for _, r, _ in self.get_sorted_tuples()])

    def explanation_str(self) -> str:
        """Get comma-separated explanation elements, sorted by corresponding left"""
        if not self.explanation:
            return ""
        return ", ".join([escape_comma(e) for _, _, e in self.get_sorted_tuples()])

    def fake_right_str(self) -> str:
        """Get comma-separated fake right elements, sorted"""
        if not self.fake_right:
            return ""
        return ", ".join([escape_comma(r) for r in sorted(self.fake_right)])

    def has_single_right_value(self) -> bool:
        """Check if all right elements (including fake_right) are the same value."""
        all_right_values = set(self.right) | set(self.fake_right)
        return len(all_right_values) <= 1

    def right_is_pronunciation(self) -> bool:
        """
        Whether the right-side values are pinyin/zhuyin pronunciations.

        True when every non-empty right value (including fake_right) contains a
        zhuyin character, i.e. the note maps Hanzi to pronunciations rather than
        to meanings. Such cards are colored by tone (Configuration "colorBy": "tone").
        """
        values = [v for v in (*self.right, *self.fake_right) if v]
        return bool(values) and all(contains_zhuyin(v) for v in values)

    def color_by(self) -> str:
        """The "colorBy" option: fixed right_colors, else by tone for pronunciations, else the palette."""
        if self.right_colors:
            return "fixed"
        return "tone" if self.right_is_pronunciation() else "palette"

    def configuration(self) -> dict[str, Any]:
        """
        The display options read by the card template, see CONFIGURATION_DEFAULTS.

        Only options that differ from their default are included, so a plain
        card has an empty configuration.
        """
        options = {
            "leftOrder": "fixed" if self.ordered else "shuffled",
            "rightOrder": self.right_order,
            "colorBy": self.color_by(),
        }
        configuration: dict[str, Any] = {name: value for name, value in options.items() if value != CONFIGURATION_DEFAULTS[name]}
        if self.right_colors:
            # Keyed like the Right / Fake Right fields, whose commas are escaped
            configuration["rightColors"] = {
                escape_comma(value): color for value, color in self.right_colors.items() if value in self.right or value in self.fake_right
            }
        return configuration

    def configuration_str(self) -> str:
        """
        Get the "Configuration" field value: compact JSON with sorted keys, so the
        same note always gives the same text, or "" when every option is default.
        """
        configuration = self.configuration()
        if not configuration:
            return ""
        return json.dumps(configuration, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def fields(self) -> dict[str, str]:
        """Get the values of all Anki fields (see NOTE_FIELDS) of this note."""
        return {
            "Key": self.key,
            "Left": self.left_str(),
            "Right": self.right_str(),
            "Explanation": self.explanation_str(),
            "Fake Right": self.fake_right_str(),
            "Configuration": self.configuration_str(),
        }

    def split_stably(self, max_items: int = MAX_ITEMS_PER_NOTE) -> list["ConnectDotsNote"]:
        """
        Split into notes of at most ~max_items using a content-stable assignment.

        Each item is assigned to a bin by stable_bin(left, num_notes). An item's
        bin depends only on its own left value and the bin count, so adding a new
        item only changes the note it lands in (plus siblings' fake_right if it
        introduces a new right value). When the total crosses a multiple of
        max_items, num_notes grows and ~1/num_notes of items move into the new
        bin. This avoids rescheduling every card of a group (e.g. syllable "shi")
        whenever one character is added to it.

        Bin sizes are approximately balanced but, because hashing is not perfectly
        even, an individual note may slightly exceed max_items. Bin i gets key
        "<key>" for i == 0 and "<key>:<i + 1>" otherwise; keys are tied to the bin
        index (not to the count of non-empty bins) so a previously empty bin
        filling up never renames its siblings. Empty bins are dropped.

        Each split note also gets a 'fake_right' field with right values drawn from
        sibling notes (and the original fake_right), limited so options don't
        outnumber items.

        An `ordered` note is never split, since splitting would tear its left
        items (e.g. the words of a sentence) apart.
        """
        if self.ordered or len(self.left) <= max_items:
            return [self]

        explanations = self.explanation or [""] * len(self.left)

        # Number of bins needed (ceiling division).
        num_notes = -(-len(self.left) // max_items)

        bins: list[tuple[list[str], list[str], list[str]]] = [([], [], []) for _ in range(num_notes)]
        for left, right, expl in zip(self.left, self.right, explanations, strict=False):
            idx = stable_bin(left, num_notes)
            bins[idx][0].append(left)
            bins[idx][1].append(right)
            bins[idx][2].append(expl)

        all_right_values = set(self.right) | set(self.fake_right)

        notes: list[ConnectDotsNote] = []
        for bin_index, (left_slice, right_slice, explanation_slice) in enumerate(bins):
            if not left_slice:
                continue  # drop empty bins

            key = self.key if bin_index == 0 else f"{self.key}:{bin_index + 1}"

            # fake_right = all right values minus this note's right values,
            # limited so options don't outnumber items.
            this_note_right = set(right_slice)
            fake_right_candidates = sorted(all_right_values - this_note_right)
            max_fake_right = len(left_slice) - len(this_note_right)
            fake_right = fake_right_candidates[: max(0, max_fake_right)]

            notes.append(
                ConnectDotsNote(
                    key=key,
                    left=left_slice,
                    right=right_slice,
                    explanation=explanation_slice if self.explanation else [],
                    fake_right=fake_right,
                    right_order=self.right_order,
                    right_colors=self.right_colors,
                )
            )

        return notes


def missing_tone_fake_right(syllable: str, notes: list[HanziNote]) -> list[str]:
    """
    Get pinyin (with zhuyin) for every tone of `syllable` not used by `notes`.

    Used as fake_right so a note always offers all 5 tones of its syllable, even
    when its characters only cover some of them.
    """
    present_tones = {note.tone for note in notes if note.traditional and note.pinyin and note.tone}
    return [pinyin_with_zhuyin(syllable_with_tone(syllable, tone)) for tone in sorted({1, 2, 3, 4, 5} - present_tones)]


class ConnectDotsGenerator(ABC):
    """Base class for generating ConnectDots notes"""

    @property
    @abstractmethod
    def generator_type(self) -> str:
        """Return the type identifier for this generator"""

    @abstractmethod
    def generate_notes(self) -> list[ConnectDotsNote]:
        """Generate all ConnectDots notes for this generator"""


class BaseHanziToPinyinGenerator(ConnectDotsGenerator):
    """
    Base class for generators that map Hanzi to Pinyin.

    Subclasses must implement:
    - generator_type: The type identifier (used in key prefix)
    - get_key_suffix(): The suffix for the note key
    - get_notes(): Returns the HanziNote list to process

    Optionally override:
    - get_fake_right(): Returns fake_right values for the note
    - right_order: How the card orders the right values, see ConnectDotsNote
    """

    right_order: RightOrder = "shuffled"

    @abstractmethod
    def get_key_suffix(self) -> str:
        """Get the suffix for the note key"""

    @abstractmethod
    def get_notes(self) -> list[HanziNote]:
        """Get the notes to process"""

    def get_fake_right(self, notes: list[HanziNote]) -> list[str]:  # noqa: ARG002
        """Get fake_right values. Override in subclasses if needed."""
        return []

    def generate_notes(self) -> list[ConnectDotsNote]:
        notes = self.get_notes()

        left: list[str] = []
        right: list[str] = []
        explanation: list[str] = []

        for note in notes:
            if note.traditional and note.pinyin:
                left.append(note.traditional)
                right.append(pinyin_with_zhuyin(note.pinyin))
                explanation.append(note.meaning)

        if not left:
            return []

        key = f"{self.generator_type}:{self.get_key_suffix()}"
        fake_right = self.get_fake_right(notes)
        return [
            ConnectDotsNote(
                key=key,
                left=left,
                right=right,
                explanation=explanation,
                fake_right=fake_right,
                right_order=self.right_order,
            )
        ]


class SoundComponentHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping Hanzi with same sound component to their pinyin.

    Uses pre-fetched data from HanziDataStore.
    Left = Traditional characters, Right = Pinyin pronunciations
    """

    def __init__(self, sound_component: str):
        self.sound_component = sound_component

    @property
    def generator_type(self) -> str:
        return "sound_component"

    def get_key_suffix(self) -> str:
        return self.sound_component

    def get_notes(self) -> list[HanziNote]:
        data_store = get_data_store()
        notes = data_store.get_by_sound_component(self.sound_component)

        # Also include the sound component character itself if it exists
        sound_component_note = data_store.get_by_traditional(self.sound_component)
        if sound_component_note and sound_component_note not in notes:
            notes = [sound_component_note, *notes]

        return notes


class CombinedSoundComponentHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping Hanzi from multiple sound components to their pinyin.

    Used when individual sound components don't have enough characters to meet
    the threshold for their own note.

    Uses pre-fetched data from HanziDataStore.
    Left = Traditional characters, Right = Pinyin pronunciations
    """

    def __init__(self, key_name: str, sound_components: list[str]):
        self.key_name = key_name
        self.sound_components = sound_components

    @property
    def generator_type(self) -> str:
        return "sound_component"

    def get_key_suffix(self) -> str:
        return self.key_name

    def get_notes(self) -> list[HanziNote]:
        data_store = get_data_store()
        notes: list[HanziNote] = []
        seen_ids: set[int] = set()

        for component in self.sound_components:
            # Get notes with this sound component
            component_notes = data_store.get_by_sound_component(component)
            for note in component_notes:
                if note.note_id not in seen_ids:
                    notes.append(note)
                    seen_ids.add(note.note_id)

            # Also include the sound component character itself if it exists
            sound_component_note = data_store.get_by_traditional(component)
            if sound_component_note and sound_component_note.note_id not in seen_ids:
                notes.append(sound_component_note)
                seen_ids.add(sound_component_note.note_id)

        return notes


class SyllableHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping Hanzi with same syllable to their pinyin.

    Uses pre-fetched data from HanziDataStore.
    Left = Traditional characters, Right = Pinyin pronunciations.
    The right values (all tones of the syllable) are listed by tone.
    """

    right_order: RightOrder = "tone"

    def __init__(self, syllable: str):
        self.syllable = syllable.lower()

    @property
    def generator_type(self) -> str:
        return "syllable"

    def get_key_suffix(self) -> str:
        return self.syllable

    def get_notes(self) -> list[HanziNote]:
        return get_data_store().get_by_syllable(self.syllable)

    def get_fake_right(self, notes: list[HanziNote]) -> list[str]:
        return missing_tone_fake_right(self.syllable, notes)


class SyllableInitialHanziToPinyin(ConnectDotsGenerator):
    """
    Group "leftover" single-character Hanzi (those whose syllable has fewer than
    SYLLABLE_MIN_COUNT characters, so they get no dedicated SyllableHanziToPinyin
    note) by their zhuyin initial, mapping Hanzi to pinyin.

    An initial with <= MAX_ITEMS_PER_NOTE characters becomes a single note keyed
    "syllable_initial:ㄋ". Larger initials are split (like every generator's
    notes) by ConnectDotsNote.split_stably in process_generators.

    If every character in the group shares one pronunciation (e.g. a lone 選),
    the other tones of that syllable are added as fake_right so the note isn't
    skipped as trivial and its characters still get a card.

    Left = Traditional characters, Right = Pinyin pronunciations.
    """

    def __init__(self, initial: str, notes: list[HanziNote]):
        self.initial = initial
        self.notes = notes

    @property
    def generator_type(self) -> str:
        return "syllable_initial"

    def generate_notes(self) -> list[ConnectDotsNote]:
        notes = [note for note in self.notes if note.traditional and note.pinyin]
        if not notes:
            return []

        right = [pinyin_with_zhuyin(note.pinyin) for note in notes]
        fake_right = missing_tone_fake_right(notes[0].syllable, notes) if len(set(right)) == 1 else []
        return [
            ConnectDotsNote(
                key=f"{self.generator_type}:{self.initial}",
                left=[note.traditional for note in notes],
                right=right,
                explanation=[note.meaning for note in notes],
                fake_right=fake_right,
            )
        ]


class TagHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping Hanzi with a specific tag to their pinyin.

    Uses pre-fetched data from HanziDataStore.
    Left = Traditional characters, Right = Pinyin pronunciations
    """

    def __init__(self, tag: str):
        """
        Args:
            tag: Full tag name in format "prefix::name" (e.g., "prop::square", "prop-top::sheep")
        """
        if "::" not in tag:
            raise ValueError(f"Tag must be in format 'prefix::name', got: {tag}")
        self.tag = tag
        self.tag_prefix, self.tag_name = tag.split("::", 1)

    @property
    def generator_type(self) -> str:
        return self.tag_prefix

    def get_key_suffix(self) -> str:
        return self.tag_name

    def get_notes(self) -> list[HanziNote]:
        return get_data_store().get_by_tag(self.tag)


class TagUnionHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping Hanzi that have at least one of several tags to their pinyin.

    Uses pre-fetched data from HanziDataStore. Characters carrying more than one
    of the tags are included only once.
    Left = Traditional characters, Right = Pinyin pronunciations
    """

    def __init__(self, key_name: str, tags: list[str]):
        """
        Args:
            key_name: Suffix for the note key (e.g., "saloon-doors+sword-fight")
            tags: Full tag names in format "prefix::name" (e.g., "prop-top::saloon-doors")
        """
        if len(tags) < 2:
            raise ValueError(f"Tag union '{key_name}' needs at least 2 tags, got: {tags}")
        for tag in tags:
            if "::" not in tag:
                raise ValueError(f"Tag must be in format 'prefix::name', got: {tag}")
        self.key_name = key_name
        self.tags = tags

    @property
    def generator_type(self) -> str:
        return "union"

    def get_key_suffix(self) -> str:
        return self.key_name

    def get_notes(self) -> list[HanziNote]:
        data_store = get_data_store()
        notes: list[HanziNote] = []
        seen_ids: set[int] = set()
        for tag in self.tags:
            for note in data_store.get_by_tag(tag):
                if note.note_id not in seen_ids:
                    notes.append(note)
                    seen_ids.add(note.note_id)
        return notes


class TagTraditionalToMeaning(ConnectDotsGenerator):
    """
    Generate notes mapping Traditional to Meaning for notes with a specific tag.

    Works with multiple note types (Hanzi, TOCFL, etc.)
    Left = Traditional characters/phrases, Right = Meanings
    """

    def __init__(self, tag: str):
        self.tag = tag

    @property
    def generator_type(self) -> str:
        return "tag"

    def generate_notes(self) -> list[ConnectDotsNote]:
        # Query notes with this tag
        query = f"-is:suspended tag:{self.tag}"
        note_ids = find_notes_by_query(query)

        if not note_ids:
            return []

        notes_info = get_notes_info(note_ids)

        left: list[str] = []
        right: list[str] = []

        for note in notes_info:
            # Try different field names for traditional
            traditional = get_field_value(note, "Traditional") or get_field_value(note, "Hanzi")

            # Try different field names for meaning (Meaning 2 > Meaning > English)
            meaning = get_meaning_field(note) or get_field_value(note, "English")

            if traditional and meaning:
                left.append(traditional)
                right.append(meaning)

        if not left:
            return []

        key = f"{self.generator_type}:{self.tag}"
        return [ConnectDotsNote(key=key, left=left, right=right)]


class TwoCharPhraseByCharacter(ConnectDotsGenerator):
    """
    Generate notes mapping two-character phrases sharing a common character to their meanings.

    Uses pre-fetched data from HanziDataStore.
    Left = Traditional phrases, Right = Meanings
    """

    def __init__(self, character: str):
        self.character = character

    @property
    def generator_type(self) -> str:
        return "two_char_phrase"

    def generate_notes(self) -> list[ConnectDotsNote]:
        data_store = get_data_store()

        # Get two-character TOCFL notes containing this character
        notes = data_store.get_two_char_tocfl_by_character(self.character)

        left: list[str] = []
        right: list[str] = []

        for note in notes:
            if note.traditional and note.meaning:
                left.append(note.traditional)
                right.append(note.meaning)

        if not left:
            return []

        key = f"{self.generator_type}:{self.character}"
        return [ConnectDotsNote(key=key, left=left, right=right)]


def pick_fake_pos_codes(key: str, real_codes: set[str], all_codes: list[str], count: int) -> list[str]:
    """
    Deterministically pick `count` POS codes not in `real_codes` as decoys.

    The pick is a pseudo-random order seeded by `key`, so it varies between
    sentences but stays the same across runs (re-running the script must not
    change, and so reschedule, a note whose sentence did not change).
    """
    candidates = [code for code in all_codes if code not in real_codes]
    candidates.sort(key=lambda code: hashlib.md5(f"{key}|{code}".encode()).hexdigest())
    return candidates[:count]


def pos_label(code: str, pos_names: dict[str, str]) -> str:
    """Label a POS code with its English name from app/data/pos.json, e.g. "Vaux (auxiliary verbs)"."""
    return f"{code} ({pos_names[code]})"


def load_pos_names() -> dict[str, str]:
    """Map each POS code in app/data/pos.json to its English name (the first entry of its value)."""
    return {code: entry[0] for code, entry in load_pos_mapping().items()}


class PosSentenceToPos(ConnectDotsGenerator):
    """
    Generate one note per sentence of app/data/pos_sentences.json, mapping each
    word of the sentence to its part of speech code.

    Left = the sentence's words in sentence order (punctuation dropped),
    Right = their POS codes with English names (e.g. "N (noun)", "Vaux (auxiliary verbs)"),
    Explanation = the word's gloss and note,
    Fake Right = the sentence's "confusions" (POS codes a student might wrongly
        pick), topped up with random POS codes not in the sentence to `fake_count`
        (never Ph or Id, see POS_SENTENCE_NON_DECOY_CODES),
    Configuration rightColors = the color of each POS code, as on the app's /pos page.

    The notes are `ordered`, so the left side reads as the sentence and is
    never split; the right side is listed alphabetically, so each POS code
    always appears in the same place (N above V, Adv above N, ...).
    """

    def __init__(
        self,
        sentence: dict[str, Any],
        pos_names: dict[str, str],
        pos_colors: dict[str, str],
        fake_count: int = POS_SENTENCE_FAKE_COUNT,
    ):
        """
        Args:
            sentence: One entry of app/data/pos_sentences.json
            pos_names: POS code -> English name, see load_pos_names()
            pos_colors: POS code -> "#rrggbb", see load_pos_colors()
            fake_count: Minimum number of decoys; random POS codes not in the
                sentence are added when it has fewer confusions
        """
        self.sentence = sentence
        self.pos_names = pos_names
        self.pos_colors = pos_colors
        self.fake_count = fake_count

    @property
    def generator_type(self) -> str:
        return "pos_sentence"

    def generate_notes(self) -> list[ConnectDotsNote]:
        tokens: list[dict[str, str]] = self.sentence["tokens"]
        words = [token for token in tokens if token.get("pos")]
        if not words:
            raise ValueError(f"POS sentence has no tagged words: {self.sentence['en']}")

        codes = [word["pos"] for word in words]
        unknown = sorted(set(codes) - (set(self.pos_names) & set(self.pos_colors)))
        if unknown:
            raise ValueError(f"Unknown POS code(s) {unknown} in sentence: {self.sentence['en']}")

        confusion_codes = list(dict.fromkeys(confusion["pos"] for confusion in self.sentence.get("confusions", [])))
        unknown = sorted(set(confusion_codes) - (set(self.pos_names) & set(self.pos_colors)))
        if unknown:
            raise ValueError(f"Unknown confusion POS code(s) {unknown} in sentence: {self.sentence['en']}")
        real = sorted(set(confusion_codes) & set(codes))
        if real:
            raise ValueError(f"Confusion POS code(s) {real} also occur in sentence: {self.sentence['en']}")

        key = f"{self.generator_type}:{''.join(token['zh'] for token in tokens)}"
        explanation = [": ".join(filter(None, [word.get("gloss", ""), word.get("note", "")])) for word in words]
        random_codes = pick_fake_pos_codes(
            key,
            {*codes, *confusion_codes},
            [code for code in self.pos_names if code in self.pos_colors and code not in POS_SENTENCE_NON_DECOY_CODES],
            max(0, self.fake_count - len(confusion_codes)),
        )
        fake_codes = [*confusion_codes, *random_codes]

        return [
            ConnectDotsNote(
                key=key,
                left=[word["zh"] for word in words],
                right=[pos_label(code, self.pos_names) for code in codes],
                explanation=explanation,
                fake_right=[pos_label(code, self.pos_names) for code in fake_codes],
                right_colors={pos_label(code, self.pos_names): self.pos_colors[code] for code in {*codes, *fake_codes}},
                ordered=True,
                right_order="alphabetical",
            )
        ]


class IntersectionGenerator(ConnectDotsGenerator):
    """
    Generate notes from the intersection of two other generators.

    Takes two generators and produces a note containing only elements
    that appear in both generators' left values. Uses the first generator's
    right and explanation values for the common elements.
    """

    def __init__(self, key_name: str, gen1: ConnectDotsGenerator, gen2: ConnectDotsGenerator):
        self.key_name = key_name
        self.gen1 = gen1
        self.gen2 = gen2

    @property
    def generator_type(self) -> str:
        return "intersection"

    def generate_notes(self) -> list[ConnectDotsNote]:
        # Run both generators
        notes1 = self.gen1.generate_notes()
        notes2 = self.gen2.generate_notes()

        if not notes1 or not notes2:
            return []

        # Collect all left values from generator 2 (normalized for comparison)
        left_set2: set[str] = set()
        for note in notes2:
            left_set2.update(normalize_cjk_char(left_el) for left_el in note.left)

        # Build result from generator 1, keeping only elements also in generator 2
        left: list[str] = []
        right: list[str] = []
        explanation: list[str] = []

        for note in notes1:
            for i, left_el in enumerate(note.left):
                if normalize_cjk_char(left_el) in left_set2:
                    left.append(left_el)
                    right.append(note.right[i])
                    if note.explanation:
                        explanation.append(note.explanation[i])

        if not left:
            return []

        key = f"{self.generator_type}:{self.key_name}"
        return [ConnectDotsNote(key=key, left=left, right=right, explanation=explanation or [])]


class CustomHanziToPinyin(BaseHanziToPinyinGenerator):
    """
    Generate notes mapping a custom set of Hanzi characters to their pinyin.

    Uses pre-fetched data from HanziDataStore.
    """

    def __init__(self, name: str, characters: str):
        self.name = name
        self.characters = characters

    @property
    def generator_type(self) -> str:
        return "custom_hanzi"

    def get_key_suffix(self) -> str:
        return self.name

    def get_notes(self) -> list[HanziNote]:
        data_store = get_data_store()
        notes: list[HanziNote] = []
        for char in self.characters:
            note = data_store.get_by_traditional(char)
            if note:
                notes.append(note)
        return notes


class ExistingNoteInfo(TypedDict):
    """An existing ConnectDots note: its ID and the values of its NOTE_FIELDS"""

    noteId: int
    fields: dict[str, str]


class ProcessStats(TypedDict):
    """Type for process_generators statistics"""

    created: int
    updated: int
    unchanged: int
    skipped_single_right: int
    errors: int
    untracked: int


class ConnectDotsManager:
    """Manager for creating and updating ConnectDots notes in Anki"""

    DECK_NAME = "Chinese::.Connect"
    NOTE_TYPE = "ConnectDots"

    def __init__(self, dry_run: bool = False, skip_reschedule: bool = False):
        self.dry_run = dry_run
        self.skip_reschedule = skip_reschedule

    def _get_card_ids_for_note(self, note_id: int) -> list[int]:
        """
        Get card IDs associated with a note.

        Args:
            note_id: The note ID

        Returns:
            List of card IDs for this note
        """
        return find_cards_by_query(f"nid:{note_id}")

    def get_existing_notes(self) -> dict[str, ExistingNoteInfo]:
        """
        Get all existing ConnectDots notes indexed by Key

        Returns:
            Dictionary mapping Key to note info
        """
        query = f"note:{self.NOTE_TYPE}"
        note_ids = find_notes_by_query(query)

        if not note_ids:
            return {}

        notes_info = get_notes_info(note_ids)
        existing: dict[str, ExistingNoteInfo] = {}

        for note in notes_info:
            missing_fields = [name for name in NOTE_FIELDS if name not in note["fields"]]
            if missing_fields:
                raise ValueError(
                    f"The {self.NOTE_TYPE} note type has no field(s) {missing_fields}; add them in Anki (Tools > Manage Note Types)"
                )
            key = get_field_value(note, "Key")
            if key:
                existing[key] = {
                    "noteId": note["noteId"],
                    "fields": {name: get_field_value(note, name) for name in NOTE_FIELDS},
                }

        return existing

    def create_note(self, note: ConnectDotsNote) -> int:
        """
        Create a new ConnectDots note

        Args:
            note: The note to create

        Returns:
            The note ID of the created note
        """
        fields = note.fields()
        if self.dry_run:
            print(f"  [DRY RUN] Would create note: {note.key}")
            for name, value in fields.items():
                if name != "Key" and value:
                    print(f"    {name}: {value}")
            return 0

        note_id = add_note(self.DECK_NAME, self.NOTE_TYPE, fields, ["auto-generated", "connect-dots"])

        print(f"  Created note {note_id} for key '{note.key}'")
        return note_id

    def update_note(self, existing: ExistingNoteInfo, note: ConnectDotsNote) -> None:
        """
        Update an existing ConnectDots note

        Args:
            existing: The note as it is in Anki (its ID, and its fields for the dry run diff)
            note: The new note data
        """
        note_id = existing["noteId"]
        fields = note.fields()
        if self.dry_run:
            print(f"  [DRY RUN] Would update note {note_id}: {note.key}")
            for name, value in fields.items():
                if existing["fields"][name] != value:
                    print(f"    {name}:")
                    print(f"      - {existing['fields'][name]}")
                    print(f"      + {value}")
            return

        update_note_fields(note_id, fields)

        # Reset due date to today and interval to 1 day using "1!"
        if not self.skip_reschedule:
            card_ids = self._get_card_ids_for_note(note_id)
            if card_ids:
                set_due_date(card_ids, "1!")
                set_due_date(card_ids, "0")

        print(f"  Updated note {note_id} for key '{note.key}'")

    def process_generators(self, generators: list[ConnectDotsGenerator]) -> tuple[ProcessStats, dict[str, list[ConnectDotsNote]]]:
        """
        Process all generators and create/update notes as needed

        Args:
            generators: List of generator instances

        Returns:
            Tuple of (statistics dictionary, notes_by_type dictionary)
        """
        stats: ProcessStats = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "skipped_single_right": 0,
            "errors": 0,
            "untracked": 0,
        }
        processed_keys: set[str] = set()
        notes_by_type: dict[str, list[ConnectDotsNote]] = {}

        print("Fetching existing ConnectDots notes...")
        existing_notes = self.get_existing_notes()
        print(f"Found {len(existing_notes)} existing notes")

        for generator in generators:
            gen_type = generator.generator_type
            if gen_type not in notes_by_type:
                notes_by_type[gen_type] = []

            try:
                notes = generator.generate_notes()
            except Exception as e:
                print(f"  Error generating notes: {e}")
                stats["errors"] += 1
                continue

            for note in notes:
                # Split notes that exceed the maximum items threshold
                split_notes = note.split_stably(max_items=MAX_ITEMS_PER_NOTE)

                for split_note in split_notes:
                    # Skip notes where all right elements are the same (trivial matching)
                    if split_note.has_single_right_value():
                        print(f"  Skipped (single right value): {split_note.key}")
                        stats["skipped_single_right"] += 1
                        continue

                    # Collect notes that are actually emitted (post-split, not skipped) for coverage stats
                    notes_by_type[gen_type].append(split_note)

                    processed_keys.add(split_note.key)
                    try:
                        existing = existing_notes.get(split_note.key)

                        if existing:
                            if existing["fields"] == split_note.fields():
                                stats["unchanged"] += 1
                            else:
                                self.update_note(existing, split_note)
                                stats["updated"] += 1
                        else:
                            self.create_note(split_note)
                            stats["created"] += 1

                    except Exception as e:
                        print(f"  Error processing note '{split_note.key}': {e}")
                        stats["errors"] += 1

        # Check for untracked notes
        untracked_keys = set(existing_notes.keys()) - processed_keys
        if untracked_keys:
            stats["untracked"] = len(untracked_keys)
            untracked_list = "\n  - ".join(sorted(untracked_keys))
            raise ValueError(
                f"{len(untracked_keys)} untracked ConnectDots note(s) found:\n  - {untracked_list}\n"
                f"These notes exist in Anki but are not generated by any configured generator. "
                f"Either add a generator for them or delete them from Anki."
            )

        return stats, notes_by_type


@dataclass
class FrequencyData:
    """Data from frequency analysis"""

    counts: dict[str, int]
    examples: dict[str, list[str]]
    total_items: int


def get_sound_component_frequencies() -> FrequencyData:
    """
    Get sound component frequency data from all Hanzi notes.

    Uses pre-fetched data from HanziDataStore.

    Returns:
        FrequencyData with counts and examples per sound component
    """
    data_store = get_data_store()

    counts: dict[str, int] = {}
    examples: dict[str, list[str]] = {}
    total_with_sound_component = 0

    for note in data_store.hanzi_notes:
        if not note.sound_component:
            continue

        total_with_sound_component += 1
        counts[note.sound_component] = counts.get(note.sound_component, 0) + 1

        if note.sound_component not in examples:
            examples[note.sound_component] = []
        if len(examples[note.sound_component]) < 5 and note.traditional:
            example = f"{note.traditional}({note.pinyin})" if note.pinyin else note.traditional
            examples[note.sound_component].append(example)

    return FrequencyData(counts=counts, examples=examples, total_items=total_with_sound_component)


def get_tocfl_two_char_frequencies() -> FrequencyData:
    """
    Get character frequency data from two-character TOCFL phrases.

    Uses pre-fetched data from HanziDataStore.

    Returns:
        FrequencyData with counts and examples per character
    """
    data_store = get_data_store()

    counts: dict[str, int] = {}
    examples: dict[str, list[str]] = {}

    two_char_notes = data_store.get_two_char_tocfl()

    for note in two_char_notes:
        # Count each character in the two-character phrase
        for char in note.traditional:
            counts[char] = counts.get(char, 0) + 1
            if char not in examples:
                examples[char] = []
            if len(examples[char]) < 5:
                examples[char].append(note.traditional)

    return FrequencyData(counts=counts, examples=examples, total_items=len(two_char_notes))


def get_syllable_frequencies() -> FrequencyData:
    """
    Get syllable frequency data from all single-character Hanzi notes.

    Uses pre-fetched data from HanziDataStore.

    Returns:
        FrequencyData with counts and examples per syllable
    """
    data_store = get_data_store()

    counts: dict[str, int] = {}
    examples: dict[str, list[str]] = {}

    single_char_notes = data_store.get_single_char_hanzi()

    for note in single_char_notes:
        if not note.pinyin:
            continue

        syllable = note.syllable
        if syllable:
            counts[syllable] = counts.get(syllable, 0) + 1
            if syllable not in examples:
                examples[syllable] = []
            if len(examples[syllable]) < 5:
                examples[syllable].append(f"{note.traditional}({note.pinyin})")

    return FrequencyData(counts=counts, examples=examples, total_items=len(single_char_notes))


def print_frequency_table(title: str, data: FrequencyData, item_label: str, top_n: int = 50) -> None:
    """
    Print a formatted frequency table.

    Args:
        title: Title for the analysis
        data: FrequencyData to display
        item_label: Label for the items (e.g., "Component", "Syllable")
        top_n: Number of top items to display
    """
    print(f"=== {title} ===\n")

    if not data.counts:
        print(f"No {item_label.lower()}s found")
        return

    sorted_items = sorted(data.counts.items(), key=lambda x: x[1], reverse=True)

    print(f"Found {len(sorted_items)} unique {item_label.lower()}s\n")
    print(f"Top {min(top_n, len(sorted_items))} {item_label.lower()}s by frequency:\n")
    print(f"{'Rank':<6}{item_label:<12}{'Count':<8}Examples")
    print("-" * 70)

    for rank, (item, count) in enumerate(sorted_items[:top_n], 1):
        examples_str = ", ".join(data.examples.get(item, []))
        print(f"{rank:<6}{item:<12}{count:<8}{examples_str}")

    print("\n=== Summary ===")
    print(f"Total unique {item_label.lower()}s: {len(sorted_items)}")
    print(f"Total items analyzed: {data.total_items}")

    data_store = get_data_store()
    data_store_stats = data_store.stats()
    print("\n=== Data Store Stats ===")
    print(f"Hanzi notes: {data_store_stats['hanzi_notes']}")
    print(f"TOCFL notes: {data_store_stats['tocfl_notes']}")


def list_sound_component_frequencies(top_n: int = 50) -> None:
    """List sound components by frequency from all Hanzi notes."""
    data = get_sound_component_frequencies()
    print_frequency_table("Sound Component Frequency Analysis", data, "Component", top_n)


def list_syllable_frequencies(top_n: int = 50) -> None:
    """List syllables by frequency from all single-character Hanzi notes."""
    data = get_syllable_frequencies()
    print_frequency_table("Syllable Frequency Analysis", data, "Syllable", top_n)


def list_tocfl_two_char_frequencies(top_n: int = 50) -> None:
    """List characters by frequency from two-character TOCFL phrases."""
    data = get_tocfl_two_char_frequencies()
    print_frequency_table("TOCFL Two-Character Phrase Character Frequency", data, "Character", top_n)


def get_items_above_threshold(data: FrequencyData, min_count: int) -> list[str]:
    """
    Get items from frequency data that meet the minimum count threshold.

    Args:
        data: FrequencyData containing counts
        min_count: Minimum count for an item to be included

    Returns:
        List of items meeting the threshold
    """
    return [item for item, count in data.counts.items() if count >= min_count]


@dataclass
class CoverageStats:
    """Statistics about Hanzi coverage in ConnectDots notes"""

    total_hanzi: int
    covered_characters: set[str]
    coverage_by_type: dict[str, set[str]]  # generator_type -> set of characters
    all_characters: set[str] = field(default_factory=lambda: set[str]())  # all Hanzi characters

    @property
    def covered_hanzi(self) -> int:
        return len(self.covered_characters)

    @property
    def coverage_percentage(self) -> float:
        if self.total_hanzi == 0:
            return 0.0
        return (self.covered_hanzi / self.total_hanzi) * 100

    @property
    def uncovered_characters(self) -> set[str]:
        return self.all_characters - self.covered_characters


def get_all_hanzi_characters() -> set[str]:
    """
    Get all single-character Hanzi from the database.

    Uses pre-fetched data from HanziDataStore.

    Returns:
        Set of all Traditional characters from Hanzi notes
    """
    data_store = get_data_store()
    return data_store.get_all_traditional_chars()


def calculate_coverage_from_notes(notes_by_type: dict[str, list[ConnectDotsNote]], all_hanzi_characters: set[str]) -> CoverageStats:
    """
    Calculate coverage statistics from generated notes.

    Args:
        notes_by_type: Dictionary mapping generator_type to list of notes
        all_hanzi_characters: Set of all Hanzi characters

    Returns:
        CoverageStats derived from the notes
    """
    covered_characters: set[str] = set()
    coverage_by_type: dict[str, set[str]] = {}

    for gen_type, notes in notes_by_type.items():
        if gen_type not in coverage_by_type:
            coverage_by_type[gen_type] = set()

        for note in notes:
            for char in note.left:
                normalized = normalize_cjk_char(char)
                coverage_by_type[gen_type].add(normalized)
                # Only Hanzi count towards coverage (e.g. two-char phrases are not Hanzi notes)
                if normalized in all_hanzi_characters:
                    covered_characters.add(normalized)

    return CoverageStats(
        total_hanzi=len(all_hanzi_characters),
        covered_characters=covered_characters,
        coverage_by_type=coverage_by_type,
        all_characters=all_hanzi_characters,
    )


def get_sound_components_above_threshold(min_count: int = SOUND_COMPONENT_MIN_COUNT) -> list[str]:
    """
    Get sound components that have at least min_count characters.

    Args:
        min_count: Minimum number of characters for a sound component to be included

    Returns:
        List of sound component characters meeting the threshold
    """
    data = get_sound_component_frequencies()
    return get_items_above_threshold(data, min_count)


def get_syllables_above_threshold(min_count: int = SYLLABLE_MIN_COUNT) -> list[str]:
    """
    Get syllables that have at least min_count characters.

    Args:
        min_count: Minimum number of characters for a syllable to be included

    Returns:
        List of syllables meeting the threshold
    """
    data = get_syllable_frequencies()
    return get_items_above_threshold(data, min_count)


def get_leftover_chars_by_initial(
    min_count: int = SYLLABLE_MIN_COUNT,
) -> dict[str, list[HanziNote]]:
    """
    Group single-character Hanzi whose syllable has fewer than min_count characters
    (i.e. those not covered by SyllableHanziToPinyin) by their zhuyin initial.

    Args:
        min_count: Syllable-count threshold below which a character is a "leftover".
            Must match the threshold used for SyllableHanziToPinyin so the two
            generators stay disjoint.

    Returns:
        Mapping of zhuyin initial (e.g. "ㄓ") -> list of leftover HanziNotes.
    """
    data_store = get_data_store()
    syllable_counts = data_store.get_syllable_counts()

    by_initial: dict[str, list[HanziNote]] = {}
    for note in data_store.get_single_char_hanzi():
        if not (note.pinyin and note.syllable):
            continue
        # Skip characters already covered by a dedicated per-syllable note.
        if syllable_counts.get(note.syllable, 0) >= min_count:
            continue
        zhuyin = pinyin_to_zhuyin_toneless(note.pinyin)
        if not zhuyin:
            continue
        by_initial.setdefault(zhuyin[0], []).append(note)

    return by_initial


def get_two_char_phrase_characters_above_threshold(
    min_count: int = TWO_CHAR_PHRASE_MIN_COUNT, whitelist: list[str] | None = None
) -> list[str]:
    """
    Get characters from two-character phrases that meet the minimum count threshold.

    Args:
        min_count: Minimum number of two-char phrases for a character to be included
        whitelist: If provided, only return characters in this list

    Returns:
        List of characters meeting the threshold (and whitelist if provided)
    """
    data = get_tocfl_two_char_frequencies()
    above_threshold = get_items_above_threshold(data, min_count)

    if whitelist is not None:
        return [char for char in above_threshold if char in whitelist]
    return above_threshold


def _is_prop_tag(tag: str) -> bool:
    """Check if a tag is a prop tag (starts with 'prop::' or 'prop-')."""
    return tag.startswith(("prop::", "prop-"))


def analyze_uncovered_character_tags(uncovered_characters: set[str]) -> list[tuple[str, int, int]]:
    """
    Analyze the prop tags of uncovered characters to find the most common ones.

    Args:
        uncovered_characters: Set of characters that are not covered by any generator

    Returns:
        List of (tag, uncovered_count, total_count) tuples sorted by uncovered_count descending
        Only includes tags starting with 'prop::' or 'prop-'
    """
    data_store = get_data_store()
    uncovered_tag_counts: dict[str, int] = {}
    total_tag_counts: dict[str, int] = {}

    # Count prop tags among uncovered characters
    for char in uncovered_characters:
        note = data_store.get_by_traditional(char)
        if note:
            for tag in note.tags:
                if _is_prop_tag(tag):
                    uncovered_tag_counts[tag] = uncovered_tag_counts.get(tag, 0) + 1

    # Count prop tags among all Hanzi characters
    for note in data_store.hanzi_notes:
        for tag in note.tags:
            if _is_prop_tag(tag):
                total_tag_counts[tag] = total_tag_counts.get(tag, 0) + 1

    # Combine counts: (tag, uncovered_count, total_count)
    result = [(tag, uncovered_count, total_tag_counts.get(tag, 0)) for tag, uncovered_count in uncovered_tag_counts.items()]

    # Sort by uncovered count descending
    return sorted(result, key=lambda x: x[1], reverse=True)


def main():
    parser = argparse.ArgumentParser(description="Create and update ConnectDots notes in Anki")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done without making changes")
    parser.add_argument("--list-syllables", action="store_true", help="List syllables by frequency instead of processing generators")
    parser.add_argument(
        "--list-sound-components", action="store_true", help="List sound components by frequency instead of processing generators"
    )
    parser.add_argument("--list-tocfl-chars", action="store_true", help="List characters by frequency from two-character TOCFL phrases")
    parser.add_argument("--top", type=int, default=50, help="Number of top items to show (default: 50)")
    parser.add_argument("--skip-reschedule", action="store_true", help="Skip rescheduling cards after updating notes")
    args = parser.parse_args()

    # Load all data upfront to avoid repeated API calls
    print("=== Loading Data ===\n")
    load_all_data()
    print()

    if args.list_syllables:
        list_syllable_frequencies(top_n=args.top)
        return

    if args.list_sound_components:
        list_sound_component_frequencies(top_n=args.top)
        return

    if args.list_tocfl_chars:
        list_tocfl_two_char_frequencies(top_n=args.top)
        return

    print("=== ConnectDots Note Manager ===\n")

    manager = ConnectDotsManager(dry_run=args.dry_run, skip_reschedule=args.skip_reschedule)
    generators: list[ConnectDotsGenerator] = []

    # Auto-add sound components above threshold
    print(f"Finding sound components with {SOUND_COMPONENT_MIN_COUNT}+ characters...")
    sound_components = get_sound_components_above_threshold(min_count=SOUND_COMPONENT_MIN_COUNT)
    print(f"Found {len(sound_components)} sound components\n")
    generators.extend(SoundComponentHanziToPinyin(component) for component in sound_components)

    # Auto-add syllables above threshold
    print(f"Finding syllables with {SYLLABLE_MIN_COUNT}+ characters...")
    syllables = get_syllables_above_threshold(min_count=SYLLABLE_MIN_COUNT)
    print(f"Found {len(syllables)} syllables\n")
    generators.extend(SyllableHanziToPinyin(syllable) for syllable in syllables)

    # Auto-add leftover syllables (below threshold) grouped by zhuyin initial.
    # These cover the single-/double-character syllables that don't qualify for
    # their own SyllableHanziToPinyin note, split stably by zhuyin prefix.
    print(f"Grouping leftover syllables (<{SYLLABLE_MIN_COUNT} chars) by zhuyin initial...")
    leftover_by_initial = get_leftover_chars_by_initial(min_count=SYLLABLE_MIN_COUNT)
    leftover_count = sum(len(notes) for notes in leftover_by_initial.values())
    print(f"Found {leftover_count} leftover characters across {len(leftover_by_initial)} zhuyin initials\n")
    for initial, notes in sorted(leftover_by_initial.items()):
        generators.append(SyllableInitialHanziToPinyin(initial, notes))

    # Tag-based generators
    generators.extend(TagTraditionalToMeaning(tag_name) for tag_name in TAG_TRADITIONAL_MEANING)

    # Tag-based Hanzi-to-Pinyin generators
    generators.extend(TagHanziToPinyin(tag) for tag in HANZI_TO_PINYIN_TAGS)

    # Tag intersection generators
    for key_name, tags in HANZI_TO_PINYIN_INTERSECTIONS:
        if len(tags) >= 2:
            # Start with the first two tags
            gen1 = TagHanziToPinyin(tags[0])
            gen2 = TagHanziToPinyin(tags[1])
            result_gen = IntersectionGenerator(key_name, gen1, gen2)
            # Chain additional tags if more than 2
            for additional_tag in tags[2:]:
                additional_gen = TagHanziToPinyin(additional_tag)
                result_gen = IntersectionGenerator(key_name, result_gen, additional_gen)
            generators.append(result_gen)

    # Tag union generators
    generators.extend(TagUnionHanziToPinyin(key_name, tags) for key_name, tags in HANZI_TO_PINYIN_UNIONS)

    # Two-character phrase generators (by common character)
    print(f"Finding whitelisted characters with {TWO_CHAR_PHRASE_MIN_COUNT}+ two-char phrases...")
    two_char_characters = get_two_char_phrase_characters_above_threshold(
        min_count=TWO_CHAR_PHRASE_MIN_COUNT, whitelist=TWO_CHAR_PHRASE_WHITELIST
    )
    print(f"Found {len(two_char_characters)} characters: {', '.join(two_char_characters)}\n")
    generators.extend(TwoCharPhraseByCharacter(character) for character in two_char_characters)

    # Custom hanzi set generators
    print(f"Adding {len(CUSTOM_HANZI_TO_PINYIN_SETS)} custom hanzi set(s)...")
    for name, characters in CUSTOM_HANZI_TO_PINYIN_SETS.items():
        generators.append(CustomHanziToPinyin(name, characters))

    # Combined sound component generators
    print(f"Adding {len(COMBINED_SOUND_COMPONENTS_TO_PINYIN)} combined sound component(s)...")
    for key_name, components in COMBINED_SOUND_COMPONENTS_TO_PINYIN.items():
        generators.append(CombinedSoundComponentHanziToPinyin(key_name, components))

    # Sentence generators: match each word of a sentence to its part of speech
    pos_sentences = load_pos_sentences()
    pos_names = load_pos_names()
    pos_colors = load_pos_colors()
    print(f"Adding {len(pos_sentences)} POS sentence(s)...")
    generators.extend(PosSentenceToPos(sentence, pos_names, pos_colors) for sentence in pos_sentences)

    if not generators:
        print("No generators to run")
        return

    print(f"\nRunning {len(generators)} generator(s)...\n")
    stats, notes_by_type = manager.process_generators(generators)

    # Get all Hanzi characters for coverage calculation
    all_hanzi_characters = get_all_hanzi_characters()

    # Calculate coverage from generated notes
    coverage = calculate_coverage_from_notes(notes_by_type, all_hanzi_characters)

    print("\n=== Summary ===")
    print(f"Created: {stats['created']}")
    print(f"Updated: {stats['updated']}")
    print(f"Unchanged: {stats['unchanged']}")
    print(f"Skipped (single right): {stats['skipped_single_right']}")
    print(f"Untracked: {stats['untracked']}")
    print(f"Errors: {stats['errors']}")

    print("\n=== Hanzi Coverage ===")
    print(f"Total Hanzi: {coverage.total_hanzi}")
    print(f"Covered: {coverage.covered_hanzi} ({coverage.coverage_percentage:.1f}%)")
    print(f"Uncovered: {len(coverage.uncovered_characters)}")
    print("\nBy generator type:")
    for gen_type, chars in sorted(coverage.coverage_by_type.items()):
        print(f"  {gen_type}: {len(chars)} characters")

    # Print uncovered characters
    if coverage.uncovered_characters:
        print(f"\n=== Uncovered Characters ({len(coverage.uncovered_characters)}) ===")
        uncovered_sorted = sorted(coverage.uncovered_characters)
        print("".join(uncovered_sorted))

        # Analyze prop tags of uncovered characters
        print("\n=== Top 30 Prop Tags Among Uncovered Characters ===")
        tag_counts = analyze_uncovered_character_tags(coverage.uncovered_characters)
        print(f"{'Rank':<6}{'Uncov':<8}{'Total':<8}Tag")
        print("-" * 70)
        for rank, (tag, uncovered_count, total_count) in enumerate(tag_counts[:30], 1):
            print(f"{rank:<6}{uncovered_count:<8}{total_count:<8}{tag}")

    data_store = get_data_store()
    data_store_stats = data_store.stats()
    print("\n=== Data Store Stats ===")
    print(f"Hanzi notes: {data_store_stats['hanzi_notes']}")
    print(f"TOCFL notes: {data_store_stats['tocfl_notes']}")


if __name__ == "__main__":
    main()
