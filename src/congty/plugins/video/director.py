"""Parse the 'director' department output into voice/rate/mood."""
from __future__ import annotations

import re
from dataclasses import dataclass

from congty.util import extract_json

DEFAULT_RATE = "+0%"
DEFAULT_MOOD = "bất kỳ"
_RATE_RE = re.compile(r"^[+-]\d{1,2}%$")


@dataclass
class Direction:
    voice: str
    rate: str
    mood: str
    music: str = DEFAULT_MOOD


def parse_direction(text: str, default_voice: str) -> Direction:
    data = extract_json(text)
    if data is None:
        return Direction(default_voice, DEFAULT_RATE, DEFAULT_MOOD)
    voice = data.get("voice")
    if not isinstance(voice, str) or not voice.startswith("vi-VN-"):
        voice = default_voice
    rate = data.get("rate")
    if not isinstance(rate, str) or not _RATE_RE.fullmatch(rate):
        rate = DEFAULT_RATE
    mood = data.get("mood")
    mood = mood.strip().lower() if isinstance(mood, str) else ""
    music = data.get("music")
    music = music.strip().lower() if isinstance(music, str) else ""
    return Direction(voice, rate, mood or DEFAULT_MOOD, music or DEFAULT_MOOD)
