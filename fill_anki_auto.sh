#!/bin/sh

echo use GOOGLE_GENAI_USE_VERTEXAI=1 in case of emergency

set -x
set -e

./utils/hanzi/fill_hanzi_chars.py
./utils/hanzi/process_simplified_cards.py
./utils/hanzi/connect_dots_notes.py
./utils/hanzi/upload_known_chars.py

./utils/hanzi/fill_props_field.py
./utils/hanzi/fill_connections_field.py --limit 40

./utils/zhuyin/fill_zhuyin_anki.py

./utils/tts/fill_audio_anki.py

./utils/video/augment_translation.py
./utils/video/fill_trimmed_audio.py --audio-preset speech
./utils/hackchinese/fill_example_sentences.py
./utils/sync_ankiweb.py
