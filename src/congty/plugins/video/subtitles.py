"""Group word timings into subtitle chunks and write ASS files."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from congty.plugins.video.tts import WordTiming

_SENTENCE_END = (".", "!", "?", "…")

_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{bold},0,0,0,100,100,0,0,1,{outline},0,{align},60,60,{margin_v},1
Style: Label,Arial,72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,{outline},0,8,60,60,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

_LAYOUTS = {
    "long": dict(w=1920, h=1080, size=54, bold=0, outline=3, align=2, margin_v=80),
    "short": dict(w=1080, h=1920, size=96, bold=-1, outline=6, align=5, margin_v=0),
}


def chunk_words(words: list[WordTiming], per_chunk: int) -> list[WordTiming]:
    chunks: list[WordTiming] = []
    group: list[WordTiming] = []

    def flush() -> None:
        if group:
            chunks.append(
                WordTiming(" ".join(w.text for w in group), group[0].start, group[-1].end)
            )
            group.clear()

    for w in words:
        group.append(w)
        if len(group) >= per_chunk or w.text.rstrip().endswith(_SENTENCE_END):
            flush()
    flush()
    return chunks


def _ts(seconds: float) -> str:
    cs = int(round(max(seconds, 0.0) * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    text = text.replace("{", "\\{").replace("}", "\\}")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\N")


def write_ass(
    chunks: list[WordTiming],
    out: Path,
    layout: Literal["long", "short"],
    label: str | None = None,
) -> None:
    lines = [_HEADER.format(**_LAYOUTS[layout])]
    if label and chunks:
        end = max(c.end for c in chunks)
        lines.append(f"Dialogue: 0,{_ts(0)},{_ts(end)},Label,,0,0,0,,{_escape(label)}\n")
    for c in chunks:
        lines.append(
            f"Dialogue: 1,{_ts(c.start)},{_ts(c.end)},Default,,0,0,0,,{_escape(c.text)}\n"
        )
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(lines), encoding="utf-8")


def _srt_time(ms: int) -> str:
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def write_srt(chunks: list[WordTiming], out: Path) -> None:
    """Phụ đề rời dùng cùng mốc lời kể với bản in trên hình, không gồm nhãn Phần."""
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for i, chunk in enumerate(chunks, 1):
            start = max(0, round(chunk.start * 1000))
            end = max(start + 1, round(chunk.end * 1000))
            text = " ".join(chunk.text.splitlines())
            f.write(f"{i}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n\n")
