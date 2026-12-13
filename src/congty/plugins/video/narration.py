"""Giữ tối đa một bản đọc kèm mốc từ cho mỗi kịch bản trong một dự án."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from congty.engine_parts import write_json_atomic
from .batch import digest
from .tts import WordTiming


def _checksum(audio: Path) -> str:
    with audio.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def narration(text: str, voice: str, rate: str, audio: Path, cache: Path, synthesize
              ) -> tuple[list[WordTiming], bool]:
    key = digest("edge-tts-1", text, voice, rate)
    saved = cache / audio.name
    meta = saved.with_suffix(".json")
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        if data["key"] == key:
            rows = data["words"]
            if rows and data["checksum"] == digest(key, rows, _checksum(saved)):
                words = [WordTiming(*row) for row in rows]
                shutil.copyfile(saved, audio)
                return words, True
    except (OSError, ValueError, TypeError, KeyError):
        pass  # chưa có hoặc bản lưu bị gián đoạn

    words = synthesize(text, voice, rate, audio)
    if words and audio.is_file():
        tmp = audio.with_suffix(".part")
        try:
            cache.mkdir(exist_ok=True)
            rows = [[w.text, w.start, w.end] for w in words]
            shutil.copyfile(audio, tmp)
            checksum = digest(key, rows, _checksum(tmp))
            tmp.replace(saved)
            write_json_atomic(meta, {"key": key, "words": rows, "checksum": checksum})
        except OSError:
            pass  # còn bản làm việc trong _tam, có thể tiếp tục dựng
    return words, False
