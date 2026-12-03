"""Lịch chạy tự động: giờ yên tĩnh, đếm lượt đến hạn và vòng phục vụ."""
from __future__ import annotations

import importlib
import threading
import time as _time
from datetime import datetime, time as dtime, timedelta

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
    sched = engine.company.schedule
    if not schedule_enabled(engine.company, store):
        n = 0
    else:
        n = due_runs(sched if sched.enabled else sched.model_copy(update={"enabled": True}), last, now)
    for _ in range(n):
        # ghi mốc trước khi chạy để lần sau không chạy lại nếu bị tắt máy giữa chừng
        store.add_event("schedule", f"Chạy theo lịch lúc {now:%H:%M}")
        pid = engine.start(AUTO_REQUEST, "auto", scheduled=True)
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


def _post_iteration(engine: Engine, store: Store, secrets: SecretsStore | None,
                    uploaders: dict) -> None:
    """Mỗi vòng: cảnh báo token Meta sắp hết hạn, dời bài trễ, đăng bài đến hạn."""
    if secrets is None:
        return
    _oauth.check_expiry(store, secrets)
    now_ts = engine.clock().timestamp()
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
    last_err: dict[str, str | None] = {"run": None, "post": None}
    steps = (("run", "Lỗi khi phục vụ", lambda: _iteration(engine, store)),
             ("post", "Lỗi khi đăng bài",
              lambda: _post_iteration(engine, store, secrets, uploaders)))
    try:
        while True:
            for key, label, step in steps:  # lỗi phần đăng không chặn dự án và ngược lại
                try:
                    step()
                    last_err[key] = None
                except Exception as exc:  # noqa: BLE001 - vòng phục vụ không được chết
                    msg = f"{label}: {exc}"
                    if msg != last_err[key]:
                        store.add_event("error", msg)
                    last_err[key] = msg
            if once or (stop is not None and stop.is_set()):
                return
            _wait(poll_seconds, wake, stop)
            if stop is not None and stop.is_set():
                return
    except KeyboardInterrupt:
        print("Đã dừng phục vụ.")
