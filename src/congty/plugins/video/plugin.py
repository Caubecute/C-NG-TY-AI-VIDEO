"""Video tool plugin: narration + gameplay + subtitles -> mp4 files."""
from __future__ import annotations

import random
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from congty.plugins import ToolContext, ToolResult
from congty.plugins.video import preflight
from congty.plugins.video.batch import Batch, Job, digest, stamp
from congty.plugins.video.check import LONG_SIZE, SHORT_SIZE, check_one, check_outputs
from congty.plugins.video.director import Direction, parse_direction
from congty.plugins.video.gameplay import VIDEO_EXTS, candidates, pick_clip
from congty.plugins.video.music import music_candidates, music_moods, pick_track
from congty.plugins.video.narration import narration
from congty.plugins.video.render import render
from congty.plugins.video.subtitles import chunk_words, write_ass, write_srt
from congty.plugins.video.tts import synthesize


MOODS_NOTE = "Các loại clip có sẵn (chọn đúng một tên cho mood): "
MUSIC_NOTE = "Các loại nhạc có sẵn: "
DEFAULT_MUSIC_DB = -18.0


def music_dir(company) -> Path:
    """Thư mục nhạc nền: `video.music_dir` nếu có, mặc định thư mục `nhac` cạnh `gameplay`."""
    configured = getattr(company.video, "music_dir", None)
    return Path(configured) if configured else Path(company.video.gameplay_dir).parent / "nhac"


def _music_volume(settings: dict[str, str]) -> float:
    try:
        return float(str(settings.get("music_volume_db", DEFAULT_MUSIC_DB)).strip())
    except ValueError:
        return DEFAULT_MUSIC_DB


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
        music = music_moods(music_dir(company))
        return (MOODS_NOTE + (", ".join(moods) if moods else "bất kỳ") + "\n"
                + MUSIC_NOTE + (", ".join(music) if music else "bất kỳ"))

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
            direction = Direction(settings.default_voice, "+0%", "bất kỳ", "bất kỳ")

        rng = self._rng or random.Random()
        use_music = str(ctx.settings.get("music_enabled", "1")).strip() != "0"
        music_db = _music_volume(ctx.settings)
        mdir = music_dir(ctx.company)
        video_dir = folder / "video"
        tam = video_dir / "_tam"
        # Mỗi kho chỉ duyệt một lần. Khi tư liệu hoặc cấu hình thay đổi, dựng lại
        # để không ghép video từ hai bộ đầu vào khác nhau sau một lần gián đoạn.
        clips = candidates(Path(settings.gameplay_dir), VIDEO_EXTS, direction.mood)
        edit = ctx.video_edit
        if edit:
            direction.voice = edit.get("voice") or direction.voice
            direction.rate = edit.get("rate") or direction.rate
            if edit.get("mute_music"):
                use_music = False
        tracks = music_candidates(mdir, direction.music) if use_music else []
        base = digest(1, vars(direction), music_db if tracks else None, edit,
                      [(str(p), stamp(p)) for p in clips + tracks])
        jobs: list[Job] = []
        for src in [story, *parts]:
            name = "ban_dai" if src == story else src.stem
            if edit and name != edit["name"]:
                continue
            text = clean_narration(src.read_text(encoding="utf-8"))
            if not text:
                raise ValueError(f"Nội dung rỗng: {src.name}")
            label = None
            if src != story:
                m = re.fullmatch(r"phan_(\d+)", name)
                if not m:
                    raise ValueError(f"Tên phần không hợp lệ: {src.name}")
                label = f"Phần {int(m.group(1))}"
            jobs.append(Job(name, text, "long" if src == story else "short",
                            label, digest(base, name, text)))
        if not jobs:
            raise ValueError("Không tìm thấy kịch bản cần dựng lại")

        tam.mkdir(parents=True, exist_ok=True)
        batch = Batch(folder, jobs)
        if batch.reused:
            ctx.log(f"Dùng lại {batch.reused}/{batch.total} video đã dựng")
        if edit:
            ctx.log(f"Dựng lại {edit['name']}.mp4 · {direction.voice} · {direction.rate}")

        def prepare(job: Job) -> bool:
            words, reused = narration(job.text, direction.voice, direction.rate,
                                      tam / f"{job.name}.mp3", video_dir / "_giong", synthesize)
            chunks = chunk_words(words, 8 if job.layout == "long" else 3)
            write_ass(chunks, tam / f"{job.name}.ass", job.layout, label=job.label)
            write_srt(chunks, tam / f"{job.name}.srt")
            return reused

        # Chỉ chuẩn bị trước một phần. Một luồng gọi TTS, một FFmpeg, không chia
        # sẻ SQLite, bộ sinh số ngẫu nhiên hoặc nhật ký với luồng phụ.
        try:
            if batch.pending:
                with ThreadPoolExecutor(max_workers=1, thread_name_prefix="giong-doc") as pool:
                    ready = pool.submit(prepare, batch.pending[0])
                    for i, job in enumerate(batch.pending):
                        batch.save(job.name)
                        if ready.result():
                            ctx.log(f"Dùng lại giọng đọc cho {job.name}")
                        if i + 1 < len(batch.pending):
                            ready = pool.submit(prepare, batch.pending[i + 1])
                        clip = pick_clip(settings.gameplay_dir, direction.mood, rng, clips)
                        track = pick_track(mdir, direction.music, rng, tracks)
                        target = batch.target(job)
                        draft = tam / target.name if edit else target
                        self._render(ctx, job, clip, track, music_db, tam, draft, rng)
                        if edit:
                            # Giữ nguyên bản đang duyệt tới khi bản thay thế đạt kiểm tra.
                            size = LONG_SIZE if job.layout == "long" else SHORT_SIZE
                            if problem := check_one(draft, size):
                                raise RuntimeError(f"Kiểm tra kỹ thuật không đạt: {problem}")
                            draft.replace(target)
                        (tam / f"{job.name}.srt").replace(target.with_suffix(".srt"))
                        batch.finish(job)
                        ctx.log(f"Đã dựng {job.name}.mp4 ({len(batch.completed)}/{batch.total})")
            else:
                batch.save()
            problems = check_outputs(folder)
            files = [batch.target(job) for job in jobs]
            if problems:
                # Bản hỏng không được đánh dấu xong ở lần thử tiếp theo.
                for job in jobs:
                    size = LONG_SIZE if job.layout == "long" else SHORT_SIZE
                    if check_one(batch.target(job), size):
                        batch.completed.pop(job.name, None)
                batch.save()
                return ToolResult(ok=False, files=files,
                                  error="Kiểm tra kỹ thuật không đạt: " + "; ".join(problems))
            ctx.log("Kiểm tra kỹ thuật: đạt")
            return ToolResult(ok=True, files=files)
        finally:
            shutil.rmtree(tam, ignore_errors=True)

    @staticmethod
    def _render(ctx: ToolContext, job: Job, clip: Path, track: Path | None,
                music_db: float, tam: Path, target: Path, rng: random.Random) -> None:
        args = (clip, rng, tam / f"{job.name}.mp3", tam / f"{job.name}.ass", job.layout, target)
        if track is not None:
            try:
                render(*args, music=track, music_volume_db=music_db)
                return
            except RuntimeError as exc:
                reason = " ".join(str(exc).split())[-160:]
                ctx.log(f"Bỏ nhạc nền cho {target.name}: {reason}")
        render(*args)
