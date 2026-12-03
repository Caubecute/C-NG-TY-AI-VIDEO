"""Trưởng nhóm (Claude CLI) duyệt sản phẩm phòng ban và trả về phán quyết JSON."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .config import Company, Department, Worker
from .runner import Runner, RunResult
from .util import extract_json

RETRY_LINE = "Chỉ trả về JSON hợp lệ."


@dataclass
class Verdict:
    verdict: Literal["accept", "return"]
    feedback: str
    next_instructions: str
    chosen_index: int | None
    title: str | None


class LeaderError(Exception):
    def __init__(self, raw: str):
        super().__init__("Trưởng nhóm không trả về JSON hợp lệ")
        self.raw = raw


def build_review_prompt(company: Company, dept: Department, request: str,
                        output: str, attempt: int, history: list[str]) -> str:
    leader_md = (Path(company.dir) / "prompts" / "leader.md").read_text(encoding="utf-8")
    parts = [leader_md.strip(), f"# Yêu cầu của chủ dự án\n{request}",
             f"# Phòng ban đang nộp\n{dept.name}"]
    parts.append("# Tiêu chí của phòng ban\n" + "\n".join(f"- {c}" for c in dept.criteria))
    parts.append(f"# Lần nộp thứ\n{attempt}")
    if history:
        parts.append("# Phản hồi các lần trước (đã yêu cầu sửa)\n"
                     + "\n".join(f"- {h}" for h in history))
    parts.append(f"# Sản phẩm cần duyệt\n{output}")
    extra = []
    if dept.id == "y_tuong":
        extra.append('Đặt "chosen_index" là số thứ tự (bắt đầu từ 1) của ý tưởng được chọn.')
    if dept.id == "content":
        extra.append('Đặt "title" là tiêu đề truyện.')
    parts.append(
        "# Yêu cầu định dạng\n"
        + "\n".join(extra) + ("\n" if extra else "")
        + 'Chỉ trả về một đối tượng JSON với các khóa: '
          '{"verdict": "accept" | "return", "feedback": "...", '
          '"next_instructions": "...", "chosen_index": số hoặc null, "title": chuỗi hoặc null}.'
    )
    return "\n\n".join(parts)


def _parse(text: str) -> Verdict | None:
    data = extract_json(text)
    if data is None or data.get("verdict") not in ("accept", "return"):
        return None
    idx = data.get("chosen_index")
    if isinstance(idx, bool):
        idx = None
    elif isinstance(idx, str) and idx.strip().lstrip("-").isdigit():
        idx = int(idx.strip())
    elif isinstance(idx, float) and idx.is_integer():
        idx = int(idx)
    elif not isinstance(idx, int):
        idx = None
    title = data.get("title")
    return Verdict(
        verdict=data["verdict"],
        feedback=str(data.get("feedback") or ""),
        next_instructions=str(data.get("next_instructions") or ""),
        chosen_index=idx,
        title=title if isinstance(title, str) and title else None,
    )


def review(runner: Runner, leader: Worker, prompt: str, workdir: Path) -> Verdict | RunResult:
    result = runner(leader, prompt, workdir)
    if not result.ok:
        return result
    verdict = _parse(result.output)
    if verdict is not None:
        return verdict
    result = runner(leader, prompt + "\n\n" + RETRY_LINE, workdir)
    if not result.ok:
        return result
    verdict = _parse(result.output)
    if verdict is None:
        raise LeaderError(result.output)
    return verdict
