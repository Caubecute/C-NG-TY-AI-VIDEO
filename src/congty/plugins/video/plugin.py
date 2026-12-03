"""Video tool plugin: narration + gameplay + subtitles -> mp4 files."""
from __future__ import annotations

import random
import re
import shutil
from pathlib import Path

from congty.plugins import ToolContext, ToolResult
from congty.plugins.video.check import check_outputs
from congty.plugins.video.director import Direction, parse_direction
from congty.plugins.video import preflight
from congty.plugins.video.gameplay import pick_clip
from congty.plugins.video.render import render
from congty.plugins.video.subtitles import chunk_words, write_ass
from congty.plugins.video.tts import synthesize


MOODS_NOTE = "Các loại clip có sẵn (chọn đúng một tên cho mood): "


def clean_narration(md: str) -> str:
    lines = []
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("#"):
            continue
        s = re.sub(r"^>+\s*", "", s)
        s = s.replace("*", "").replace("_", "").strip()
        if s:
            lines.append(s)
    return "\n".join(lines)


class VideoPlugin:
    name = "video"
    done_message = "Video xong"  # engine: "Video xong, chờ bạn duyệt: <tiêu đề>"

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng

    def check(self, company) -> list[str]:
        """Kiểm tra môi trường trước khi nhận việc (danh sách lỗi kèm cách sửa)."""
        return preflight.check_environment(company)

    def prompt_notes(self, company, dept_id: str) -> str | None:
        """Cho Phòng Đạo diễn biết các loại clip (thư mục con của gameplay) đang có."""
        if dept_id != "dao_dien":
            return None
        gp = Path(company.video.gameplay_dir)
        moods = sorted(p.name for p in gp.iterdir() if p.is_dir()) if gp.is_dir() else []
        return MOODS_NOTE + (", ".join(moods) if moods else "bất kỳ")

    def run(self, ctx: ToolContext) -> ToolResult:
        try:
            return self._run(ctx)
        except Exception as e:  # noqa: BLE001 - reported to the engine
            return ToolResult(ok=False, error=str(e))

    def _run(self, ctx: ToolContext) -> ToolResult:
        folder = Path(ctx.project_folder)
        settings = ctx.company.video
        story = folder / "truyen.md"
        if not story.is_file():
            return ToolResult(ok=False, error="Thiếu file truyen.md")
        parts = sorted((folder / "kich_ban").glob("phan_*.md"))
        if not parts:
            return ToolResult(ok=False, error="Không có kịch bản phần nào trong kich_ban")

        dd = folder / "dao_dien.json"
        if dd.is_file():
            direction = parse_direction(dd.read_text(encoding="utf-8"), settings.default_voice)
        else:
            ctx.log("Thiếu dao_dien.json, dùng giọng và tốc độ mặc định")
            direction = Direction(settings.default_voice, "+0%", "bất kỳ")

        rng = self._rng or random.Random()
        video_dir = folder / "video"
        tam = video_dir / "_tam"
        tam.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []

        jobs = [("ban_dai", story, "long", 8, None)]
        for p in parts:
            m = re.search(r"phan_(\d+)", p.stem)
            n = int(m.group(1)) if m else len(jobs)
            jobs.append((p.stem, p, "short", 3, f"Phần {n}"))

        for name, src, layout, per_chunk, label in jobs:
            text = clean_narration(src.read_text(encoding="utf-8"))
            if not text:
                raise ValueError(f"Nội dung rỗng: {src.name}")
            audio = tam / f"{name}.mp3"
            ass = tam / f"{name}.ass"
            words = synthesize(text, direction.voice, direction.rate, audio)
            write_ass(chunk_words(words, per_chunk), ass, layout, label=label)
            clip = pick_clip(settings.gameplay_dir, direction.mood, rng)
            out = render(clip, rng, audio, ass, layout, video_dir / f"{name}.mp4")
            ctx.log(f"Đã dựng {out.name}")
            files.append(out)

        shutil.rmtree(tam, ignore_errors=True)
        problems = check_outputs(folder)
        if problems:
            return ToolResult(ok=False, files=files,
                              error="Kiểm tra kỹ thuật không đạt: " + "; ".join(problems))
        ctx.log("Kiểm tra kỹ thuật: đạt")
        return ToolResult(ok=True, files=files)
