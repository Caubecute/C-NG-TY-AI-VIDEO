"""Narration synthesis with edge-tts, returning word timings."""
from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from pathlib import Path

_TICKS_PER_SECOND = 1e7  # edge-tts offsets/durations are in 100-ns units


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


def synthesize(text: str, voice: str, rate: str, out_mp3: Path) -> list[WordTiming]:
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError("Chưa cài edge-tts: pip install edge-tts") from exc

    kwargs = {"rate": rate}
    try:
        if "boundary" in inspect.signature(edge_tts.Communicate).parameters:
            kwargs["boundary"] = "WordBoundary"
    except (TypeError, ValueError):
        pass

    audio = bytearray()
    words: list[WordTiming] = []

    async def _run() -> None:
        communicate = edge_tts.Communicate(text, voice, **kwargs)
        async for chunk in communicate.stream():
            kind = chunk.get("type")
            if kind == "audio":
                audio.extend(chunk["data"])
            elif kind == "WordBoundary":
                start = chunk["offset"] / _TICKS_PER_SECOND
                end = start + chunk["duration"] / _TICKS_PER_SECOND
                words.append(WordTiming(chunk["text"], start, end))

    asyncio.run(_run())
    if not words:
        raise RuntimeError("Không nhận được mốc thời gian từ edge-tts")
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    out_mp3.write_bytes(bytes(audio))
    return words
