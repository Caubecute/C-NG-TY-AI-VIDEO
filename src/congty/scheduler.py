"""Lịch chạy tự động: giờ yên tĩnh, đếm lượt đến hạn và vòng phục vụ."""
from __future__ import annotations

import importlib
import json
import logging
import re
import sqlite3
import threading
import time as _time
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Callable

from .config import Schedule
from .engine import Engine
from .posting import oauth as _oauth
from .posting import outbox as _outbox
from .secrets_store import SecretsStore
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


def schedule_enabled(company, store: Store) -> bool:
    """Cài đặt `schedule_enabled` ("1"/"0") ghi đè company.yaml; chưa đặt thì theo yaml."""
    v = store.get_setting("schedule_enabled")
    if v in ("0", "1"):
        return v == "1"
    return bool(company.schedule.enabled)


def _slots(text: str, quiet: bool = False) -> list[str]:
    hhmm = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
    pattern = f"{hhmm}-{hhmm}" if quiet else hhmm
    slots = sorted({s.strip() for s in text.split(",") if s.strip()})
    if len(slots) > 24 or (not slots and not quiet):
        raise ValueError("Chọn từ 1 đến 24 mốc giờ giao việc và tối đa 24 khoảng yên tĩnh.")
    for slot in slots:
        if not re.fullmatch(pattern, slot) or (quiet and slot[:5] == slot[-5:]):
            if quiet:
                raise ValueError("Giờ yên tĩnh cần hai mốc khác nhau, ví dụ 22:00-06:00.")
            raise ValueError("Nhập giờ theo dạng HH:MM, cách nhau bằng dấu phẩy.")
    return slots


def plan_settings(company, store: Store) -> dict:
    raw = store.get_setting("production_plan")
    if raw:
        plan = json.loads(raw)
    else:
        plan = {"times": company.schedule.times, "quiet_hours": company.schedule.quiet_hours,
                "request": "", "final_review": company.schedule.final_review}
    return {**plan, "custom": bool(raw), "review_required": company.schedule.final_review}


def set_plan(company, store: Store, times: str, quiet: str, request: str, review: bool) -> None:
    request = request.strip()
    if len(request) > 1000 or "\x00" in request:
        raise ValueError("Chủ đề tối đa 1.000 ký tự.")
    plan = {"times": _slots(times), "quiet_hours": _slots(quiet, True),
            "request": request, "final_review": review or company.schedule.final_review}
    store.set_production_plan(json.dumps(plan, ensure_ascii=False))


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
    if not schedule_enabled(engine.company, store):
        return
    plan = plan_settings(engine.company, store)
    sched = engine.company.schedule.model_copy(update={
        "enabled": True, "times": plan["times"], "quiet_hours": plan["quiet_hours"]})
    for _ in range(due_runs(sched, last, now)):
        # Có thể chủ máy vừa đổi lịch trong khi xử lý dự án trước.
        if not schedule_enabled(engine.company, store) or plan_settings(engine.company, store) != plan:
            break
        store.add_event("schedule", f"Chạy theo lịch lúc {now:%H:%M}")
        mode = "final" if plan["custom"] and plan["final_review"] else "auto"
        pid = engine.start(plan["request"] or AUTO_REQUEST, mode, scheduled=True)
        engine.advance(pid)


UPLOADERS_MODULE = "congty.posting.uploaders"


def _load_uploaders(store: Store) -> dict:
    """Bộ tải lên thật theo nền tảng. Chưa có mô-đun → rỗng (bài giữ chờ); mô-đun có nhưng
    hỏng (thiếu thư viện, lỗi cú pháp, thiếu REGISTRY) → ghi lỗi rõ ràng, cũng dùng rỗng."""
    try:
        mod = importlib.import_module(UPLOADERS_MODULE)
        return dict(mod.REGISTRY)
    except ModuleNotFoundError as exc:
        if exc.name == UPLOADERS_MODULE:
            return {}
        err: Exception = exc
    except Exception as exc:  # noqa: BLE001 - lỗi trong mô-đun bộ tải lên
        err = exc
    store.add_event("error", f"Không nạp được bộ tải lên: {type(err).__name__}: {err}")
    return {}


def _post_iteration(clock: Callable[[], datetime], store: Store,
                    secrets: SecretsStore | None, uploaders: dict) -> None:
    """Mỗi vòng: cảnh báo token Meta sắp hết hạn, dời bài trễ, đăng bài đến hạn."""
    if secrets is None:
        return
    _oauth.check_expiry(store, secrets)
    now_ts = clock().timestamp()
    _outbox.respace_overdue(store, now_ts, _outbox.spacing_hours(store))
    _outbox.process_due(store, secrets, uploaders, now_ts)


WAIT_SLICE = 1.0  # giây


def _wait(poll_seconds: float, wake: threading.Event | None, stop: threading.Event | None) -> None:
    """Chờ tối đa poll_seconds, theo từng lát ≤ 1 s: trên Windows trước Python 3.14,
    Event.wait dài không ngắt được bằng Ctrl+C. Thoát sớm khi có `wake` hoặc `stop`."""
    end = _time.monotonic() + poll_seconds
    try:
        while True:
            if stop is not None and stop.is_set():
                return
            step = min(WAIT_SLICE, max(0.0, end - _time.monotonic()))
            ev = wake if wake is not None else stop
            if ev is not None:
                if ev.wait(step):
                    return
            else:
                _time.sleep(step)
            if _time.monotonic() >= end:
                return
    finally:
        if wake is not None:
            wake.clear()


def _guarded(store: Store, label: str, step: Callable[[], None],
             previous: str | None) -> str | None:
    try:
        step()
    except Exception as exc:  # lỗi cùng nguyên nhân chỉ báo một lần cho đến khi hết
        msg = f"{label}: {exc}"
        if msg != previous:
            store.add_event("error", msg)
        return msg
    return None


def _post_loop(db_path: Path, clock: Callable[[], datetime], secrets: SecretsStore,
               uploaders: dict, interval: float, signal: threading.Event,
               closing: threading.Event) -> None:
    # Chỉ luồng này dùng kết nối posts. Không chia sẻ engine hoặc SQLite với luồng dựng.
    previous = None
    while not closing.is_set():
        try:
            with Store(db_path) as posts:
                while not closing.is_set():
                    signal.clear()
                    previous = _guarded(posts, "Lỗi khi đăng bài",
                                        lambda: _post_iteration(clock, posts, secrets, uploaders),
                                        previous)
                    if not closing.is_set():
                        signal.wait(interval)
        except (OSError, sqlite3.Error) as exc:
            # Bản thân việc mở CSDL hoặc ghi sự kiện có thể thất bại.
            logging.getLogger(__name__).warning("Hàng đăng sẽ kết nối lại: %s", exc)
            closing.wait(interval)


def serve(engine: Engine, store: Store, poll_seconds: int = 60, once: bool = False,
          wake: threading.Event | None = None, stop: threading.Event | None = None,
          secrets: SecretsStore | None = None, uploaders: dict | None = None) -> None:
    clear_busy(engine, store)
    # Chỉ một tiến trình phục vụ (giữ khóa engine): bài còn "đang tải" là của lần trước.
    _outbox.recover_interrupted(store)
    _outbox.install_auto_post(engine, store)
    if secrets is None:
        try:
            secrets = SecretsStore()  # cùng đường dẫn mặc định với máy chủ web
        except ValueError as exc:
            store.add_event("error", f"Không đăng bài được: {exc}")
    if uploaders is None:
        uploaders = _load_uploaders(store)
    last = _last_run(store)
    today = engine.clock().date()
    # Mốc nền: không chạy bù các giờ đã qua. Khi lịch đang tắt, mọi mốc cũ đều vô nghĩa, nên
    # đặt mốc mới nếu chưa có mốc hôm nay (bật lịch sau đó chỉ tính các giờ còn lại).
    if last is None or (not schedule_enabled(engine.company, store) and last.date() != today):
        store.add_event("schedule", "Bắt đầu phục vụ")
    signal, closing = threading.Event(), threading.Event()
    worker = None
    if not once and secrets is not None:
        worker = threading.Thread(
            target=_post_loop, name="hang-dang",
            args=(store.db_path, engine.clock, secrets, uploaders,
                  max(1, min(15, poll_seconds)), signal, closing))
        worker.start()
    previous = None
    try:
        while True:
            previous = _guarded(store, "Lỗi khi phục vụ",
                                lambda: _iteration(engine, store), previous)
            if once:
                _guarded(store, "Lỗi khi đăng bài",
                         lambda: _post_iteration(engine.clock, store, secrets, uploaders), None)
                return
            if stop is not None and stop.is_set():
                return
            signal.set()  # có thể vừa xếp thêm bài mới
            _wait(poll_seconds, wake, stop)
            if stop is not None and stop.is_set():
                return
    except KeyboardInterrupt:
        print("Đã dừng phục vụ.")
    finally:
        closing.set()
        signal.set()
        if worker is not None:
            worker.join()  # hoàn tất lượt tải đang chạy trước khi nhả khóa công ty
