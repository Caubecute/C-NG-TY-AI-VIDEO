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


_CLOCK_RE = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?m\.?)?\s*$", re.IGNORECASE)


def _parse_clock(text: str) -> tuple[int, int] | None:
    """'15:30', '3pm', '3:30 pm', '12am' -> (giờ, phút) 24h; None nếu không hợp lệ."""
    m = _CLOCK_RE.match(text)
    if not m:
        return None
    hh, mm, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if m.group(2) is None and not ap:
        return None  # chỉ có số giờ trơn: quá mơ hồ
    if ap:
        if not 1 <= hh <= 12:
            return None
        hh = hh % 12 + (12 if ap == "p" else 0)
    if hh > 23 or mm > 59:
        return None
    return hh, mm


def detect_limit(worker: Worker, output: str, now: datetime) -> datetime | None:
    """None nếu không có dấu hiệu hết hạn mức; ngược lại là thời điểm có thể chạy lại."""
    if not any(_safe_search(p, output) for p in worker.limit_patterns):
        return None
    for pattern in worker.reset_patterns:
        m = _safe_search(pattern, output)
        if not m or "time" not in m.groupdict() or not m.group("time"):
            continue
        hm = _parse_clock(m.group("time"))
        if hm is None:
            continue
        reset = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
        if reset <= now:
            reset += timedelta(days=1)
        return reset
    return now + timedelta(hours=5)
