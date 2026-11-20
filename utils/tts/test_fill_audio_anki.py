#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "pytest",
#   "requests",
#   "dragonmapper",
#   "google.cloud.texttospeech",
# ]
# ///

"""
Unit tests for checking a Gemini TTS transcript against the text it was meant to say.
"""

import sys

import pytest
from fill_audio_anki import SpokenAudio, build_audio_filename, says_text, voice_of_audio_field

# Transcripts come with full-width Chinese punctuation.
COMMA = "\uff0c"
EXCLAMATION = "\uff01"


class TestSaysText:
    def test_exact(self):
        assert says_text("這是一個很大的負擔。", "這是一個很大的負擔")

    def test_ignores_punctuation_and_pinyin(self):
        assert says_text(f"我要還書{EXCLAMATION}", "我要還(huán)書")

    @pytest.mark.parametrize("filler", ["欸", "啊", "啦", "喔", "耶", "嗯", "呀啊"])
    def test_allows_trailing_filler(self, filler: str):
        assert says_text(f"這是一個很大的負擔{filler}", "這是一個很大的負擔")

    def test_allows_leading_hesitation(self):
        assert says_text(f"嗯{COMMA}這是一個很大的負擔", "這是一個很大的負擔")

    def test_allows_leading_and_trailing(self):
        assert says_text(f"嗯{COMMA}這是一個很大的負擔欸", "這是一個很大的負擔")

    @pytest.mark.parametrize("particle", ["嗎", "吧", "了", "囉", "呢", "嘛", "的"])
    def test_rejects_meaning_changing_particle(self, particle: str):
        assert not says_text(f"他們來學校參觀{particle}", "他們來學校參觀")

    def test_rejects_too_many_trailing_fillers(self):
        assert not says_text("他們來學校參觀啊啊啊", "他們來學校參觀")

    def test_rejects_filler_not_allowed_at_start(self):
        assert not says_text(f"啊{COMMA}他們來學校參觀", "他們來學校參觀")

    def test_rejects_changed_word(self):
        assert not says_text("沒有咖啡了我就要喝茶", "沒有咖啡了我只好喝茶")

    def test_rejects_added_word_mid_sentence(self):
        assert not says_text("我真的是受得了這種天氣", "我真的受得了這種天氣")

    def test_rejects_dropped_particle_of_text(self):
        assert not says_text("你好", "你好啊")

    def test_rejects_garbled_start(self):
        assert not says_text("倒是你沒有咖啡了我只好喝茶", "沒有咖啡了我只好喝茶")

    def test_text_starting_with_leading_filler(self):
        # Read from the start, 嗯 嗯啊啊 has three trailing fillers; read as a
        # leading 嗯 before the text, it has two.
        assert says_text("嗯嗯啊啊", "嗯")

    def test_rejects_too_long_leading(self):
        assert not says_text("嗯欸他們來學校參觀", "他們來學校參觀")


class TestAudioFilename:
    def test_gemini_flagship_tag(self):
        spoken = SpokenAudio(b"", "gemini-Charon", "g38")
        assert build_audio_filename("請輸入你的密碼。", spoken, 123) == "emir_tts_請輸入你的密碼_charon_g38_123.mp3"

    def test_gemini_lite_tag(self):
        spoken = SpokenAudio(b"", "gemini-Kore", "g38l")
        assert build_audio_filename("我要還書", spoken, 123) == "emir_tts_我要還書_kore_g38l_123.mp3"

    def test_wavenet_has_no_tag(self):
        spoken = SpokenAudio(b"", "cmn-TW-Wavenet-C", None)
        assert build_audio_filename("我要還書", spoken, 123) == "emir_tts_我要還書_twwc_123.mp3"

    def test_flagship_and_lite_names_differ(self):
        flagship = build_audio_filename("我要還書", SpokenAudio(b"", "gemini-Kore", "g38"), 123)
        lite = build_audio_filename("我要還書", SpokenAudio(b"", "gemini-Kore", "g38l"), 123)
        assert flagship != lite


class TestVoiceOfAudioField:
    @pytest.mark.parametrize(
        ("field", "voice"),
        [
            ("[sound:emir_tts_請輸入你的密碼_charon_g38_1699354502861.mp3]", "gemini-Charon"),
            ("[sound:emir_tts_請輸入你的密碼_kore_g38l_1699354502861.mp3]", "gemini-Kore"),
            # Named before model tags: a 2.5 preview Gemini clip and a Wavenet clip
            ("[sound:emir_tts_請輸入你的密碼_charon_1699354502861.mp3]", "gemini-Charon"),
            ("[sound:emir_tts_請輸入你的密碼_twwc_1699354502861.mp3]", "cmn-TW-Wavenet-C"),
        ],
    )
    def test_reads_voice(self, field: str, voice: str):
        assert voice_of_audio_field(field) == voice

    def test_round_trip(self):
        spoken = SpokenAudio(b"", "gemini-Aoede", "g38")
        assert voice_of_audio_field(f"[sound:{build_audio_filename('他們來學校參觀', spoken, 42)}]") == "gemini-Aoede"

    def test_unknown_voice(self):
        assert voice_of_audio_field("[sound:emir_tts_我要還書_puck_g38_123.mp3]") is None

    def test_not_a_tts_file(self):
        assert voice_of_audio_field("") is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
