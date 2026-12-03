"""Ước lượng hạn mức, nhận diện báo hết hạn mức và đọc giờ reset."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .config import Worker
from .store import WorkerState

WINDOW_5H = 5 * 3600
WINDOW_WEEK = 7 * 24 * 3600


def _pct(count: int, limit: int) -> float:
    if limit <= 0:
        return 100.0
    return min(100.0, count / limit * 100)


def usage(worker: Worker, ws: WorkerState, now: float) -> tuple[float, float]:
    """Phần trăm đã dùng trong 5 giờ qua và 7 ngày qua."""
    n5 = sum(1 for t in ws.runs if now - WINDOW_5H < t <= now)
    nw = sum(1 for t in ws.runs if now - WINDOW_WEEK < t <= now)
    return _pct(n5, worker.runs_per_5h), _pct(nw, worker.runs_per_week)


def is_available(worker: Worker, ws: WorkerState, now: float, reserve_percent: int,
                 scheduled: bool) -> bool:
    if ws.busy_project is not None:
        return False
    if ws.blocked_until is not None and ws.blocked_until > now:
        return False
    if scheduled:
        limit = 100 - reserve_percent
        u5, uw = usage(worker, ws, now)
        if u5 > limit or uw > limit:
            return False
    return True


def _safe_search(pattern: str, text: str) -> re.Match | None:
    try:
        return re.search(pattern, text, re.IGNORECASE)
    except re.error:
        return None


def detect_limit(worker: Worker, output: str, now: datetime) -> datetime | None:
    """None nếu không có dấu hiệu hết hạn mức; ngược lại là thời điểm có thể chạy lại."""
    if not any(_safe_search(p, output) for p in worker.limit_patterns):
        return None
    for pattern in worker.reset_patterns:
        m = _safe_search(pattern, output)
        if not m or "time" not in m.groupdict() or not m.group("time"):
            continue
        try:
            hh, mm = m.group("time").split(":")[:2]
            reset = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        except ValueError:
            continue
        if reset <= now:
            reset += timedelta(days=1)
        return reset
    return now + timedelta(hours=5)
