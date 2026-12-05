#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "pytest",
#   "requests",
#   "dragonmapper",
#   "google-genai",
#   "hanziconv",
#   "opencc-python-reimplemented",
# ]
# ///

"""
Unit tests for the hand-made links of fill_connections_field: the Related Words
field, linking back, and the Related words section of Connections HTML.
"""

import json
import sys
from typing import cast

import pytest
from fill_connections_field import (
    SCHEMA_VERSION,
    Connections,
    DeckWord,
    PinyinLookup,
    build_deck_index,
    merge_connections,
    needs_connections,
    parse_related_words,
    related_words_without_diff,
    render_connections_html,
    sync_related_words,
)


def make_word(note_id: int, word: str, related_words: list[str], connections: Connections | None = None) -> DeckWord:
    return DeckWord(
        note_id=note_id,
        word=word,
        forms=frozenset([word]),
        alternatives=(),
        pinyin="",
        pos_codes=("V",),
        meaning="",
        cedict_measure_words=(),
        related_words=related_words,
        connections_json=json.dumps(connections, ensure_ascii=False) if connections else "",
        connections_html="",
        meaning_hint="",
    )


def make_connections(**overrides: object) -> Connections:
    connections: dict[str, object] = {
        "v": SCHEMA_VERSION,
        "hint": "",
        "synonyms": [],
        "antonyms": [],
        "measure_words": [],
        "register": "neutral",
        "region": {"usage": "both", "equivalents": []},
        "pairs_with": [],
    }
    connections.update(overrides)
    return cast("Connections", connections)


class TestParseRelatedWords:
    def test_separators_and_editor_html(self):
        assert parse_related_words("出示\uff0c展示、 擺<br>陳列&nbsp;出示", "Note 1") == ["出示", "展示", "擺", "陳列"]

    def test_empty(self):
        assert parse_related_words("", "Note 1") == []

    def test_rejects_non_chinese(self):
        with pytest.raises(ValueError, match="not a Chinese word"):
            parse_related_words("出示, show", "Note 1")


class TestNeedsConnections:
    def test_missing_related_diff(self):
        word = make_word(1, "陳列", ["出示"], make_connections())
        assert related_words_without_diff(word) == ["出示"]
        assert needs_connections(word)

    def test_related_diff_present(self):
        word = make_word(1, "陳列", ["出示"], make_connections(related=[{"w": "出示", "diff": "陳列 ..., whereas 出示 ..."}]))
        assert related_words_without_diff(word) == []
        assert not needs_connections(word)


class TestSyncRelatedWords:
    def test_links_back_once(self):
        a = make_word(1, "陳列", ["出示", "展覽"])
        b = make_word(2, "出示", [])
        words = [a, b]
        assert sync_related_words(words, build_deck_index(words), dry_run=True) == 1
        assert b.related_words == ["陳列"]
        assert sync_related_words(words, build_deck_index(words), dry_run=True) == 0


class TestMergeConnections:
    def test_keeps_dropped_words(self):
        old = make_connections(
            synonyms=[{"w": "放", "diff": "擺 ... 放"}, {"w": "陳列", "diff": "擺 ... 陳列"}, {"w": "安排", "diff": "擺 ... 安排"}],
            antonyms=[{"w": "收", "diff": "擺 ... 收"}],
            pinyin={"安排": "ānpái"},
        )
        new = make_connections(
            synonyms=[{"w": "放", "diff": "擺 new 放"}],
            antonyms=[{"w": "安排", "diff": "擺 ... 安排 as antonym"}],
        )
        # 陳列 is linked by hand, so it stays out of synonyms
        target = make_word(1, "擺", ["陳列"])
        kept = merge_connections(new, old, target, build_deck_index([target]))
        assert kept == ["收"]
        assert new["synonyms"] == [{"w": "放", "diff": "擺 new 放"}]
        assert [a["w"] for a in new["antonyms"]] == ["安排", "收"]
        assert "pinyin" not in new


class TestRenderRelated:
    def test_related_section_hides_synonym_and_uses_other_side_diff(self):
        a = make_word(1, "陳列", ["出示", "擺"])
        b = make_word(2, "出示", ["陳列"])
        deck_index = build_deck_index([a, b])
        connections = make_connections(
            synonyms=[{"w": "擺", "diff": "陳列 is formal, whereas 擺 is everyday."}],
            related=[{"w": "擺", "diff": "陳列 is for display, whereas 擺 is placing."}],
        )
        rendered = render_connections_html(
            connections,
            a.related_words,
            [],
            [],
            [{"w": "出示", "diff": "出示 shows documents, whereas 陳列 displays goods."}],
            deck_index,
            PinyinLookup(deck_index, {}),
        )
        assert "Similar words" not in rendered
        assert "<u>Related words</u>" in rendered
        assert "出示 shows documents" in rendered
        assert "陳列 is for display" in rendered


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
