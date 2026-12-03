"""Lịch chạy tự động: giờ yên tĩnh, đếm lượt đến hạn và vòng phục vụ."""
from __future__ import annotations

import time as _time
from datetime import datetime, time as dtime, timedelta

from .config import Schedule
from .engine import Engine
from .store import Store

AUTO_REQUEST = "Tự chọn đề tài"


def _parse(hhmm: str) -> dtime:
    h, m = hhmm.strip().split(":")
    return dtime(int(h), int(m))


def in_quiet_hours(t: dtime, ranges: list[str]) -> bool:
    for r in ranges:
        try:
            a, b = (_parse(x) for x in r.split("-"))
        except ValueError:
            continue
        if a <= b:
            if a <= t < b:
                return True
        elif t >= a or t < b:  # qua đêm
            return True
    return False


def due_runs(schedule: Schedule, last_run: datetime | None, now: datetime) -> int:
    if not schedule.enabled or in_quiet_hours(now.time(), schedule.quiet_hours):
        return 0
    midnight = datetime.combine(now.date(), dtime(0, 0))
    inclusive = last_run is None or last_run < midnight  # nửa đêm tính cả mốc 00:00
    start = midnight if inclusive else last_run
    count = 0
    for t in schedule.times:
        try:
            at = datetime.combine(now.date(), _parse(t))
        except ValueError:
            continue
        if (start <= at if inclusive else start < at) and at <= now:
            count += 1
    return count


def _last_run(store: Store) -> datetime | None:
    e = store.last_event("schedule")
    return datetime.fromtimestamp(e.ts) if e else None


def clear_busy(engine: Engine, store: Store) -> None:
    """Chỉ gọi khi đang giữ khóa engine (congty.lock): khi đó không tiến trình nào khác đang
    chạy, nên cờ 'đang làm' còn sót là của lần chạy trước bị tắt giữa chừng."""
    for wid in engine.workers:
        ws = store.worker_state(wid)
        if ws.busy_project is not None:
            ws.busy_project = None
            ws.busy_label = None
            ws.busy_since = None
            store.save_worker_state(ws)


def _iteration(engine: Engine, store: Store) -> None:
    engine.resume_all()
    now = engine.clock()
    last = _last_run(store)
    n = due_runs(engine.company.schedule, last, now)
    for _ in range(n):
        # ghi mốc trước khi chạy để lần sau không chạy lại nếu bị tắt máy giữa chừng
        store.add_event("schedule", f"Chạy theo lịch lúc {now:%H:%M}")
        pid = engine.start(AUTO_REQUEST, "auto", scheduled=True)
        engine.advance(pid)


def serve(engine: Engine, store: Store, poll_seconds: int = 60, once: bool = False) -> None:
    clear_busy(engine, store)
    if _last_run(store) is None and engine.company.schedule.enabled:
        # lần đầu: không chạy bù các giờ đã qua trước khi bật phục vụ
        store.add_event("schedule", "Bắt đầu phục vụ")
    last_err: str | None = None
    try:
        while True:
            try:
                _iteration(engine, store)
                last_err = None
            except Exception as exc:  # noqa: BLE001 - vòng phục vụ không được chết
                msg = f"Lỗi khi phục vụ: {exc}"
                if msg != last_err:
                    store.add_event("error", msg)
                last_err = msg
            if once:
                return
            _time.sleep(poll_seconds)
    except KeyboardInterrupt:
        print("Đã dừng phục vụ.")
