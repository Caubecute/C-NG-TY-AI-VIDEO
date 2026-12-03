from datetime import datetime

from congty.config import Worker
from congty.quota import detect_limit, is_available, usage
from congty.store import WorkerState

NOW = 1_000_000.0
H = 3600.0


def mk(**kw):
    d = dict(id="w", kind="codex", label="W", command=["x"], runs_per_5h=10, runs_per_week=100,
             limit_patterns=["quota reached", "rate limit"],
             reset_patterns=[r"try again at (?P<time>\d{1,2}:\d{2})"])
    d.update(kw)
    return Worker(**d)


def test_usage_counts_window():
    ws = WorkerState("w", runs=[NOW - H] * 3 + [NOW - 6 * H] * 2)
    u5, uw = usage(mk(), ws, NOW)
    assert u5 == 30.0
    assert uw == 5.0


def test_usage_capped_and_week_excludes_old():
    ws = WorkerState("w", runs=[NOW - H] * 20 + [NOW - 8 * 24 * H])
    u5, uw = usage(mk(runs_per_week=10), ws, NOW)
    assert u5 == 100.0 and uw == 100.0
    assert usage(mk(), WorkerState("w", runs=[NOW - 8 * 24 * H]), NOW) == (0.0, 0.0)


def test_reserve_only_for_scheduled():
    ws = WorkerState("w", runs=[NOW - 60.0] * 17)
    w = mk(runs_per_5h=20)  # 85% used
    assert is_available(w, ws, NOW, 20, scheduled=True) is False
    assert is_available(w, ws, NOW, 20, scheduled=False) is True


def test_blocked_and_busy():
    w = mk()
    assert not is_available(w, WorkerState("w", blocked_until=NOW + 10), NOW, 20, False)
    assert is_available(w, WorkerState("w", blocked_until=NOW - 10), NOW, 20, False)
    assert not is_available(w, WorkerState("w", busy_project=3), NOW, 20, False)


def test_detect_limit_with_time():
    out = "Individual quota reached... try again at 09:49"
    assert detect_limit(mk(), out, datetime(2026, 1, 1, 8, 0)) == datetime(2026, 1, 1, 9, 49)
    assert detect_limit(mk(), out, datetime(2026, 1, 1, 10, 0)) == datetime(2026, 1, 2, 9, 49)


def test_detect_limit_no_time_defaults_5h():
    now = datetime(2026, 1, 1, 8, 0)
    assert detect_limit(mk(), "Rate limit hit", now) == datetime(2026, 1, 1, 13, 0)


def test_detect_limit_none():
    assert detect_limit(mk(), "all good", datetime(2026, 1, 1, 8, 0)) is None


def test_detect_limit_bad_time_falls_back():
    now = datetime(2026, 1, 1, 8, 0)
    assert detect_limit(mk(), "quota reached, try again at 99:99", now) == datetime(2026, 1, 1, 13, 0)
