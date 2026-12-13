"""Hàm thuần cho engine: ngữ cảnh dự án, tách kịch bản, đọc ý tưởng, ghép prompt."""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

MAX_BRIEFS = 30


def parse_briefs(text: str) -> tuple[list[str], int]:
    """Mỗi dòng một dự án. Giữ thứ tự và cách viết của lần xuất hiện đầu tiên."""
    unique = {}
    count = 0
    for n, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = unicodedata.normalize("NFC", line.strip())
        if not line:
            continue
        if len(line) > 4000 or "\x00" in line:
            raise ValueError(f"Dòng {n} không hợp lệ. Tối đa 4.000 ký tự mỗi yêu cầu.")
        key = " ".join(line.lower().split())
        unique.setdefault(key, line)
        count += 1
        if len(unique) > MAX_BRIEFS:
            raise ValueError(f"Mỗi lô nhận tối đa {MAX_BRIEFS} dự án khác nhau.")
    if not unique:
        raise ValueError("Cần ít nhất một dòng yêu cầu.")
    return list(unique.values()), count - len(unique)


CONTEXT_FILE = "_ngu_canh.json"
REPLACE_TRIES = 10
REPLACE_PAUSE = 0.05  # giây
MISSING_PARTS = "Thiếu các phần ## Phần N"


# ---------------------------------------------------------------- ngữ cảnh dự án
def _default_context() -> dict:
    return {
        "chosen_index": None,
        "title": None,
        "next_instructions": {},   # step_id -> hướng dẫn cho bước kế tiếp
        "history": {},             # step_id -> [phản hồi các lần trả về]
        "returns": {},             # step_id -> số lần trưởng nhóm trả về
        "excluded": [],            # ý tưởng không dùng lại (đổi ý tưởng khi chạy theo lịch)
        "pending": None,           # {"step": id, "kind": "gate" | "escalation"}
        "video_edit": {},           # chỉ dựng lại tệp này, giữ qua lần thử lại
        "last_stall": None,        # thông báo hết hạn mức gần nhất (để không toast lặp lại)
    }


def load_context(folder: Path) -> dict:
    ctx = _default_context()
    path = Path(folder) / CONTEXT_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ctx
    if isinstance(data, dict):
        for k, default in list(ctx.items()):
            if k not in data:
                continue
            v = data[k]
            if default is None or isinstance(v, type(default)):
                ctx[k] = v
    return ctx


def save_context(folder: Path, ctx: dict) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder / CONTEXT_FILE, ctx)


def write_json_atomic(path: Path, ctx: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(ctx, ensure_ascii=False, indent=2), encoding="utf-8")
    # Windows: thay tệp đang được luồng khác (bảng điều khiển) đọc sẽ lỗi PermissionError
    # trong chốc lát → thử lại vài lần rồi mới báo lỗi.
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE)


def reset_context(ctx: dict) -> None:
    """Xóa mọi thứ của ý tưởng hiện tại, chỉ giữ danh sách ý tưởng bị loại."""
    excluded = list(ctx.get("excluded") or [])
    ctx.clear()
    ctx.update(_default_context())
    ctx["excluded"] = excluded


# ---------------------------------------------------------------- ý tưởng
_IDEA_RE = re.compile(r"^[ \t]{0,3}(\d{1,2})[.)][ \t]+", re.MULTILINE)


def parse_ideas(text: str) -> list[str]:
    """Tách danh sách ý tưởng đánh số `1. ...` (kèm các dòng thụt lề bên dưới)."""
    text = unicodedata.normalize("NFC", text)
    matches = list(_IDEA_RE.finditer(text))
    ideas = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        ideas.append(text[m.start():end].strip())
    return ideas


def idea_text(text: str, index: int | None) -> str | None:
    if not index or index < 1:
        return None
    ideas = parse_ideas(text)
    return ideas[index - 1] if index <= len(ideas) else None


# ---------------------------------------------------------------- kịch bản
@dataclass
class Script:
    parts: list[str] = field(default_factory=list)
    dang_bai: str | None = None


_H2_RE = re.compile(r"^##(?!#)[ \t]*(.*?)[ \t]*$", re.MULTILINE)
_PART_RE = re.compile(r"^phần\s+\d+", re.IGNORECASE)


def split_script(text: str) -> Script:
    """Tách kich_ban.md theo các tiêu đề `## Phần N` và mục `## Đăng bài`."""
    text = unicodedata.normalize("NFC", text)
    heads = list(_H2_RE.finditer(text))
    script = Script()
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end].strip()
        title = m.group(1).strip().strip("*").strip()
        if _PART_RE.match(title):
            if body:
                script.parts.append(body)
        elif title.lower().startswith("đăng bài") and body:
            script.dang_bai = body
    return script


def write_script(folder: Path, script: Script) -> None:
    folder = Path(folder)
    parts_dir = folder / "kich_ban"
    parts_dir.mkdir(parents=True, exist_ok=True)
    for old in parts_dir.glob("phan_*.md"):
        old.unlink()
    for i, body in enumerate(script.parts, start=1):
        (parts_dir / f"phan_{i:02d}.md").write_text(body + "\n", encoding="utf-8")
    if script.dang_bai:
        (folder / "dang_bai.md").write_text("## Đăng bài\n" + script.dang_bai + "\n",
                                            encoding="utf-8")


def read_parts(folder: Path) -> list[str]:
    parts_dir = Path(folder) / "kich_ban"
    if not parts_dir.is_dir():
        return []
    return [p.read_text(encoding="utf-8").strip() for p in sorted(parts_dir.glob("phan_*.md"))]


# ---------------------------------------------------------------- tiêu đề
def title_from_story(text: str) -> str | None:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return None


# ---------------------------------------------------------------- prompt
def compose_prompt(dept_prompt: str, request: str, *, past_titles: list[str] | None = None,
                   excluded: list[str] | None = None, earlier: list[tuple[str, str]] | None = None,
                   next_instructions: str | None = None, feedback: str | None = None) -> str:
    """Ghép prompt phòng ban theo thứ tự cố định (H3)."""
    parts = [dept_prompt.strip(), f"## Yêu cầu\n{request}"]
    if past_titles:
        parts.append("Truyện đã làm, không trùng đề tài:\n"
                     + "\n".join(f"- {t}" for t in past_titles))
    if excluded:
        parts.append("Không dùng lại ý tưởng:\n" + "\n".join(f"- {t}" for t in excluded))
    for heading, text in earlier or []:
        parts.append(f"## {heading}\n{text.strip()}")
    if next_instructions:
        parts.append(f"## Hướng dẫn của trưởng nhóm\n{next_instructions}")
    if feedback:
        parts.append(f"## Cần sửa\n{feedback}")
    return "\n\n".join(parts)
