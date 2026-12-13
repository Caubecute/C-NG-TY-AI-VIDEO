"""Kiểm tra cục bộ theo yêu cầu, không chạy lệnh AI hoặc đọc token."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .engine import Engine
from .plugins.video import preflight
from .plugins.video.gameplay import VIDEO_EXTS
from .plugins.video.music import MUSIC_EXTS
from .plugins.video.plugin import music_dir
from .plugins.video.render import FFMPEG_HINT
from .posting.accounts import list_accounts


def _count(root: Path, extensions: set[str]) -> int:
    try:
        return sum(1 for p in root.rglob("*") if p.suffix.lower() in extensions
                   and p.is_file() and p.stat().st_size)
    except OSError:
        return 0


def inspect_system(engine: Engine) -> dict:
    company = engine.company
    checks = []

    def add(name: str, ok: bool, detail: str, optional: bool = False):
        checks.append({"name": name, "ok": ok, "detail": detail, "optional": optional})

    used = {company.leader}
    depts = {s.department for s in company.pipeline if s.type == "ai"}
    for dept in company.departments:
        if dept.id in depts:
            used.update(dept.workers)
    for wid, worker in engine.workers.items():
        if wid not in used:
            continue
        path = worker.env.get("PATH", os.environ.get("PATH"))
        found = bool(worker.command and shutil.which(worker.command[0], path=path))
        add(worker.label, found, "Đã tìm thấy lệnh" if found else
            f"Cài {worker.kind} và kiểm tra PATH trong workers.yaml.")
    if any(s.plugin == "video" for s in company.pipeline):
        for tool in ("ffmpeg", "ffprobe"):
            found = bool(shutil.which(tool))
            add(tool, found, "Đã tìm thấy lệnh" if found else FFMPEG_HINT)
        tts = preflight._has_edge_tts()
        add("edge-tts", tts, "Đã cài bộ tạo giọng đọc" if tts else "Chạy pip install edge-tts.")
        clips = _count(company.video.gameplay_dir, VIDEO_EXTS)
        tracks = _count(music_dir(company), MUSIC_EXTS)
        add("Clip nền", clips > 0, f"{clips} tệp" if clips else
            "Thêm tệp MP4, MKV hoặc MOV vào thư mục gameplay.")
        add("Nhạc nền", tracks > 0, f"{tracks} tệp" if tracks else
            "Có thể thêm nhạc vào thư mục nhac.", True)
    try:
        free = shutil.disk_usage(company.dir).free / 2**30
        add("Ổ lưu dự án", free >= 5, f"Còn {free:.1f} GiB" +
            (" · Nên dọn dung lượng trước khi dựng cả lô." if free < 5 else ""), True)
    except OSError:
        add("Ổ lưu dự án", False, "Không đọc được dung lượng trống.", True)
    accounts = list_accounts(engine.store)
    active = sum(a.status == "ok" for a in accounts)
    add("Kênh đăng", active > 0, f"{active}/{len(accounts)} tài khoản ở trạng thái tốt"
        if accounts else "Kết nối ở mục Tài khoản khi cần đăng.", True)
    blockers = sum(not item["ok"] and not item["optional"] for item in checks)
    return {"checks": checks, "missing": blockers}
