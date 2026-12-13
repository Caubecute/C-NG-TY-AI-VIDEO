import time
from datetime import datetime, time as dtime, timedelta

from congty.config import Schedule
from congty.scheduler import due_runs, in_quiet_hours, serve
from congty.store import Store, WorkerState


def test_quiet_hours_overnight():
    assert in_quiet_hours(dtime(23, 30), ["22:00-07:00"])
    assert in_quiet_hours(dtime(3, 0), ["22:00-07:00"])
    assert not in_quiet_hours(dtime(12, 0), ["22:00-07:00"])
    assert in_quiet_hours(dtime(13, 0), ["12:00-14:00"])
    assert not in_quiet_hours(dtime(12, 0), [])


def test_due_runs_counts_passed_times():
    s = Schedule(enabled=True, times=["08:00", "20:00"])
    last = datetime(2026, 12, 3, 7, 0)
    assert due_runs(s, last, datetime(2026, 12, 3, 21, 0)) == 2
    assert due_runs(s, last, datetime(2026, 12, 3, 9, 0)) == 1
    assert due_runs(s, datetime(2026, 12, 3, 8, 30), datetime(2026, 12, 3, 21, 0)) == 1
    assert due_runs(s, datetime(2026, 12, 2, 23, 0), datetime(2026, 12, 3, 9, 0)) == 1
    assert due_runs(s, None, datetime(2026, 12, 3, 21, 0)) == 2
    assert due_runs(Schedule(enabled=False, times=["08:00"]), last, datetime(2026, 12, 3, 21, 0)) == 0
    q = Schedule(enabled=True, times=["08:00", "20:00"], quiet_hours=["20:30-22:00"])
    assert due_runs(q, last, datetime(2026, 12, 3, 21, 0)) == 0


class FakeEngine:
    def __init__(self, schedule, now_dt, store):
        class C:
            pass
        self.company = C()
        self.company.schedule = schedule
        self.company.id = "x"
        self.workers = {}
        self.clock = lambda: now_dt
        self.store = store
        self.started = []
        self.resumed = 0

    def resume_all(self):
        self.resumed += 1

    def start(self, request, mode, scheduled=False):
        self.started.append((request, mode, scheduled))
        return len(self.started)

    def advance(self, pid):
        return "done"


def test_serve_once_runs_due_and_persists(tmp_path):
    store = Store(tmp_path / "a.db")
    now_dt = datetime.fromtimestamp(time.time())
    # a time that has just passed today
    t = (now_dt - timedelta(minutes=1))
    if t.date() != now_dt.date():
        t = now_dt
    sched = Schedule(enabled=True, times=[f"{t:%H:%M}"])
    store.add_event("schedule", "x")
    ev_ts = store.events(1)[0].ts
    eng = FakeEngine(sched, now_dt, store)
    # last run was yesterday -> one due run
    store._conn.execute("UPDATE events SET ts=?", (ev_ts - 86400,))
    store._conn.commit()
    serve(eng, store, once=True)
    assert eng.resumed == 1
    assert eng.started == [("Tự chọn đề tài", "auto", True)]
    n = len([e for e in store.events(50) if e.kind == "schedule"])
    assert n == 2
    serve(eng, store, once=True)
    assert len(eng.started) == 1  # not re-run
    store.close()


def test_serve_swallows_errors(tmp_path):
    store = Store(tmp_path / "a.db")
    eng = FakeEngine(Schedule(), datetime.now(), store)

    def boom():
        raise RuntimeError("hỏng")
    eng.resume_all = boom
    serve(eng, store, once=True)  # must not raise
    assert any(e.kind == "error" for e in store.events(10))
    store.close()


def test_serve_clears_stale_busy(tmp_path):
    store = Store(tmp_path / "a.db")
    store.save_worker_state(WorkerState("w1", [], None, 5))
    eng = FakeEngine(Schedule(), datetime.now(), store)
    eng.workers = {"w1": object()}
    serve(eng, store, once=True)
    assert store.worker_state("w1").busy_project is None
    store.close()


def test_midnight_slot_counts():
    s = Schedule(enabled=True, times=["00:00"])
    assert due_runs(s, None, datetime(2026, 12, 3, 0, 5)) == 1
    assert due_runs(s, datetime(2026, 12, 2, 23, 0), datetime(2026, 12, 3, 0, 5)) == 1
    assert due_runs(s, datetime(2026, 12, 3, 0, 1), datetime(2026, 12, 3, 9, 0)) == 0


def test_no_replay_after_many_events(tmp_path):
    store = Store(tmp_path / "a.db")
    now_dt = datetime.fromtimestamp(time.time())
    sched = Schedule(enabled=True, times=["00:00"])
    store.add_event("schedule", "x")
    for i in range(250):
        store.add_event("error", f"e{i}")
    eng = FakeEngine(sched, now_dt, store)
    serve(eng, store, once=True)
    assert eng.started == []
    store.close()


def test_serve_logs_same_error_once(tmp_path, monkeypatch):
    store = Store(tmp_path / "a.db")
    eng = FakeEngine(Schedule(), datetime.now(), store)

    def boom():
        raise RuntimeError("hỏng")
    eng.resume_all = boom
    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] >= 5:
            raise KeyboardInterrupt
    monkeypatch.setattr("congty.scheduler._time.sleep", fake_sleep)
    serve(eng, store, poll_seconds=0)
    assert len([e for e in store.events(50) if e.kind == "error"]) == 1
    store.close()


def test_clear_busy_also_clears_label_and_since(tmp_path):
    from congty.scheduler import clear_busy
    store = Store(tmp_path / "a.db")
    store.save_worker_state(WorkerState("w1", [], None, 5, "Phòng X: y", 123.0))
    eng = FakeEngine(Schedule(), datetime.now(), store)
    eng.workers = {"w1": object()}
    clear_busy(eng, store)
    ws = store.worker_state("w1")
    assert (ws.busy_project, ws.busy_label, ws.busy_since) == (None, None, None)
    store.close()


def test_schedule_enabled_setting_overrides_yaml(tmp_path):
    from congty.scheduler import schedule_enabled

    class Co:
        schedule = Schedule(enabled=False)
    store = Store(tmp_path / "a.db")
    assert schedule_enabled(Co, store) is False
    store.set_setting("schedule_enabled", "1")
    assert schedule_enabled(Co, store) is True
    Co.schedule = Schedule(enabled=True)
    store.set_setting("schedule_enabled", "0")
    assert schedule_enabled(Co, store) is False
    store.set_setting("schedule_enabled", None)
    assert schedule_enabled(Co, store) is True
    store.close()


def test_setting_enables_due_runs_in_serve(tmp_path):
    store = Store(tmp_path / "a.db")
    now_dt = datetime.fromtimestamp(time.time())
    eng = FakeEngine(Schedule(enabled=False, times=["00:00"]), now_dt, store)
    store.add_event("schedule", "x")
    store._conn.execute("UPDATE events SET ts=ts-86400")
    store._conn.commit()
    store.set_setting("schedule_enabled", "1")
    serve(eng, store, once=True)
    assert len(eng.started) == 1
    store.close()


def test_serve_wakes_early(tmp_path):
    import threading
    store = Store(tmp_path / "a.db")  # mỗi luồng một kết nối sqlite
    eng = FakeEngine(Schedule(), datetime.now(), store)
    wake, stop = threading.Event(), threading.Event()

    def run():
        with Store(tmp_path / "a.db") as s2:
            serve(eng, s2, poll_seconds=30, wake=wake, stop=stop)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.time() + 5
    while eng.resumed < 1 and time.time() < deadline:
        time.sleep(0.01)
    assert eng.resumed == 1
    t0 = time.time()
    wake.set()
    while eng.resumed < 2 and time.time() < t0 + 2:
        time.sleep(0.01)
    assert eng.resumed == 2 and time.time() - t0 < 1
    assert not wake.is_set()  # cleared after waking
    stop.set()
    wake.set()
    t.join(2)
    assert not t.is_alive()
    store.close()


def test_serve_stop_preset_runs_one_iteration(tmp_path):
    import threading
    store = Store(tmp_path / "a.db")
    eng = FakeEngine(Schedule(), datetime.now(), store)
    stop = threading.Event()
    stop.set()
    serve(eng, store, poll_seconds=30, stop=stop)
    assert eng.resumed == 1
    store.close()


def test_serve_disabled_startup_seeds_baseline_then_enable_no_burst(tmp_path):
    store = Store(tmp_path / "a.db")
    now_dt = datetime.fromtimestamp(time.time())
    eng = FakeEngine(Schedule(enabled=False, times=["00:00"]), now_dt, store)
    serve(eng, store, once=True)  # tắt: chỉ đặt mốc nền
    assert store.last_event("schedule") is not None
    store.set_setting("schedule_enabled", "1")
    serve(eng, store, once=True)
    assert eng.started == []  # mốc 00:00 đã qua nhưng không chạy bù
    store.close()


def test_serve_disabled_startup_reseeds_when_last_event_is_old(tmp_path):
    store = Store(tmp_path / "a.db")
    now_dt = datetime.fromtimestamp(time.time())
    store.add_event("schedule", "cũ")
    store._conn.execute("UPDATE events SET ts=ts-3*86400")
    store._conn.commit()
    eng = FakeEngine(Schedule(enabled=False, times=["00:00"]), now_dt, store)
    serve(eng, store, once=True)
    assert _last_ts(store) > time.time() - 60
    store.set_setting("schedule_enabled", "1")
    serve(eng, store, once=True)
    assert eng.started == []
    store.close()


def _last_ts(store):
    return store.last_event("schedule").ts


class _FakeClockEvent:
    """Event giả: wait(t) không ngủ thật mà đẩy đồng hồ giả lên t giây."""

    def __init__(self, clock):
        self.clock = clock
        self.waits = []
        self._set = False

    def wait(self, timeout=None):
        self.waits.append(timeout)
        self.clock[0] += timeout
        return self._set

    def is_set(self):
        return self._set

    def set(self):
        self._set = True

    def clear(self):
        self._set = False


def test_wait_in_short_slices_respecting_poll_seconds(monkeypatch):
    """Windows trước 3.14: Event.wait dài không ngắt được bằng Ctrl+C → chờ từng lát ≤ 1 s."""
    from congty import scheduler
    clock = [1000.0]
    monkeypatch.setattr(scheduler._time, "monotonic", lambda: clock[0])
    wake = _FakeClockEvent(clock)
    scheduler._wait(2.5, wake, None)
    assert all(0 < t <= 1 for t in wake.waits)
    assert abs(sum(wake.waits) - 2.5) < 1e-9
    stop = _FakeClockEvent(clock)
    scheduler._wait(3, None, stop)
    assert all(0 < t <= 1 for t in stop.waits) and abs(sum(stop.waits) - 3) < 1e-9


def test_wait_returns_soon_after_wake_or_stop():
    import threading
    from congty import scheduler
    wake, stop = threading.Event(), threading.Event()
    threading.Timer(0.2, wake.set).start()
    t0 = time.monotonic()
    scheduler._wait(30, wake, stop)
    assert time.monotonic() - t0 < 1.2 and not wake.is_set()
    threading.Timer(0.2, stop.set).start()
    t0 = time.monotonic()
    scheduler._wait(30, wake, stop)  # dừng (Ctrl+C/stop) cũng thoát trong ~1 s
    assert time.monotonic() - t0 < 1.5


# ---------------------------------------------------------------- đăng bài trong vòng phục vụ
def _posting_setup(tmp_path, now_ts):
    from congty.posting import accounts as acc
    from congty.posting.outbox import enqueue_project
    from congty.secrets_store import SecretsStore

    store = Store(tmp_path / "a.db")
    secrets = SecretsStore(tmp_path / "sec" / "secrets.json")
    pid = store.create_project("x", "truyện", "auto", False)
    folder = tmp_path / "p"
    (folder / "video").mkdir(parents=True)
    for n in ("ban_dai", "phan_01", "phan_02"):
        (folder / "video" / f"{n}.mp4").write_bytes(b"v")
    store.set_project(pid, folder=str(folder), title="Truyện", status="done")
    a = acc.upsert_account(store, "youtube", "UC1", "Kênh")
    secrets.set(acc.token_key(a.id), {"access_token": "AT", "expires_at": now_ts + 86400})
    ids = enqueue_project(pid, [a.id], store, now_ts - 7 * 3600, 3)  # máy tắt 7 giờ
    return store, secrets, ids


def test_serve_recovers_respaces_and_posts(tmp_path, monkeypatch):
    from congty.posting import oauth
    from congty.posting.outbox import RECOVER_MESSAGE, UploadResult, get_post

    now_dt = datetime(2026, 12, 3, 12, 0)
    now_ts = now_dt.timestamp()
    store, secrets, (long_id, p1, p2) = _posting_setup(tmp_path, now_ts)
    store._conn.execute("UPDATE posts SET status='dang_tai' WHERE id=?", (long_id,))
    store._conn.commit()
    checks = []
    monkeypatch.setattr(oauth, "check_expiry", lambda s, sec: checks.append(1))
    # Mã quyền mẫu hết hạn theo đồng hồ giả của bài test, không theo giờ thật của máy chạy test.
    monkeypatch.setattr(oauth, "_now", lambda: now_ts)
    calls = []

    def up(post, account, token, path, settings):
        calls.append(post.id)
        return UploadResult("rid", "https://y/1")

    eng = FakeEngine(Schedule(), now_dt, store)
    serve(eng, store, once=True, secrets=secrets, uploaders={"youtube": up})
    assert get_post(store, long_id).status == "loi"
    assert get_post(store, long_id).error == RECOVER_MESSAGE
    assert calls == [p1]  # bài trễ đầu tiên đăng ngay
    assert get_post(store, p1).status == "da_dang"
    assert get_post(store, p2).status == "cho"
    assert get_post(store, p2).scheduled_at == now_ts + 3 * 3600  # dời lại từ bây giờ
    assert checks == [1]
    assert callable(eng.on_project_done)
    store.close()


def test_serve_without_uploaders_keeps_posts_waiting(tmp_path, monkeypatch):
    import congty.posting.outbox as ob
    from congty.posting.outbox import get_post

    ob._NO_UPLOADER_LOGGED.clear()
    now_dt = datetime(2026, 12, 3, 12, 0)
    store, secrets, ids = _posting_setup(tmp_path, now_dt.timestamp())
    monkeypatch.setattr("congty.scheduler._load_uploaders", lambda store: {})
    eng = FakeEngine(Schedule(), now_dt, store)
    serve(eng, store, once=True, secrets=secrets)
    assert all(get_post(store, i).status == "cho" for i in ids)
    assert not any(e.kind == "error" for e in store.events(50))
    assert any("Chưa có bộ tải lên cho YouTube" in e.message for e in store.events(50))
    store.close()


def test_serve_posting_error_does_not_stop_schedule(tmp_path, monkeypatch):
    store = Store(tmp_path / "a.db")
    eng = FakeEngine(Schedule(), datetime.now(), store)

    def boom(*a, **k):
        raise RuntimeError("hỏng đăng")
    monkeypatch.setattr("congty.posting.outbox.process_due", boom)
    serve(eng, store, once=True, uploaders={})
    assert eng.resumed == 1
    assert any("hỏng đăng" in e.message for e in store.events(10) if e.kind == "error")
    store.close()


def test_load_uploaders_missing_vs_broken(tmp_path, monkeypatch):
    import types

    import congty.scheduler as sch

    store = Store(tmp_path / "a.db")

    def missing(name):
        raise ModuleNotFoundError(f"No module named '{name}'", name=name)
    monkeypatch.setattr(sch.importlib, "import_module", missing)
    assert sch._load_uploaders(store) == {}
    assert not any(e.kind == "error" for e in store.events(10))

    def dep_missing(name):
        raise ModuleNotFoundError("No module named 'khongco'", name="khongco")
    monkeypatch.setattr(sch.importlib, "import_module", dep_missing)
    assert sch._load_uploaders(store) == {}
    errs = [e.message for e in store.events(10) if e.kind == "error"]
    assert len(errs) == 1 and "khongco" in errs[0]

    monkeypatch.setattr(sch.importlib, "import_module", lambda name: types.ModuleType(name))
    assert sch._load_uploaders(store) == {}
    errs = [e.message for e in store.events(10) if e.kind == "error"]
    assert len(errs) == 2 and "REGISTRY" in errs[0]

    up = object()
    mod = types.ModuleType("u")
    mod.REGISTRY = {"youtube": up}
    monkeypatch.setattr(sch.importlib, "import_module", lambda name: mod)
    assert sch._load_uploaders(store) == {"youtube": up}
    store.close()


def test_posting_while_production_is_busy(tmp_path, monkeypatch):
    import threading
    from congty.posting import oauth, outbox

    now = datetime.now()
    store, secrets, ids = _posting_setup(tmp_path, now.timestamp())
    monkeypatch.setattr(oauth, "_now", lambda: now.timestamp())
    entered, uploaded, stop = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def upload(post, account, token, path, settings):
        entered.wait(2)
        calls.append(post.id)
        uploaded.set()
        return outbox.UploadResult("rid", "https://y/1")

    eng = FakeEngine(Schedule(), now, store)
    observed = []

    def busy():
        entered.set()
        observed.append(uploaded.wait(3))
        stop.set()

    eng.resume_all = busy
    with store:
        serve(eng, store, stop=stop, secrets=secrets, uploaders={"youtube": upload})
        assert observed == [True] and calls == [ids[0]]
        assert outbox.get_post(store, ids[0]).status == "da_dang"
        assert not any(t.name == "hang-dang" for t in threading.enumerate())


def test_custom_plan_replaces_yaml_topic_and_review(tmp_path):
    from congty.scheduler import set_plan
    now = datetime(2026, 12, 12, 14)
    with Store(tmp_path / "a.db") as store:
        eng = FakeEngine(Schedule(enabled=True, times=["15:00"]), now, store)
        set_plan(eng.company, store, "12:30, 12:30, 20:00", "22:00-08:00", "Cổ tích", True)
        with store._conn:
            store._conn.execute("UPDATE events SET ts=?", (now.timestamp() - 86400,))
        serve(eng, store, once=True)
        assert eng.started == [("Cổ tích", "final", True)]


def test_posting_reconnects_after_database_open_error(tmp_path, monkeypatch):
    import sqlite3
    import threading
    from congty import scheduler
    from congty.secrets_store import SecretsStore

    db = tmp_path / "reconnect.db"
    closing, signal = threading.Event(), threading.Event()
    attempts = []

    def connect(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("Đang bị khóa")
        return Store(path)

    monkeypatch.setattr(scheduler, "Store", connect)
    monkeypatch.setattr(scheduler, "_post_iteration", lambda *args: closing.set())
    scheduler._post_loop(db, datetime.now, SecretsStore(tmp_path / "tokens.json"),
                         {}, 0.01, signal, closing)
    assert attempts == [db, db]
