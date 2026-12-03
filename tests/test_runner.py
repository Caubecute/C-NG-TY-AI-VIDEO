import sys
from datetime import datetime
from pathlib import Path

from congty.config import Worker
from congty.runner import run_worker

FAKE = Path(__file__).parent / "fakes" / "fake_cli.py"


def make_worker(mode: str, **kw) -> Worker:
    return Worker(
        id="w", kind="codex", label="W",
        command=kw.pop("command", [sys.executable, str(FAKE)]),
        env={"FAKE_MODE": mode},
        limit_patterns=[r"usage limit", r"quota", r"rate limit"],
        reset_patterns=[r"try again at (?P<time>\d{1,2}:\d{2})"],
        runs_per_5h=10, runs_per_week=100, **kw,
    )


def test_echo_passes_prompt_via_stdin(tmp_path):
    prompt = "Truyện ma\n" + "x" * 20000
    r = run_worker(make_worker("echo"), prompt, tmp_path)
    assert r.ok and r.error is None
    assert r.output.startswith("OUT: Truyện ma")


def test_limit_detected(tmp_path):
    r = run_worker(make_worker("limit"), "hi", tmp_path, now=lambda: datetime(2026, 1, 1, 10, 0))
    assert not r.ok
    assert r.limit_until.hour == 23 and r.limit_until.minute == 59
    assert r.error == "hết hạn mức"


def test_fail_nonzero(tmp_path):
    r = run_worker(make_worker("fail"), "hi", tmp_path)
    assert not r.ok and r.limit_until is None
    assert "boom" in r.error and r.error.startswith("exit 2")


def test_hang_times_out(tmp_path):
    r = run_worker(make_worker("hang", timeout_seconds=1), "hi", tmp_path)
    assert not r.ok
    assert r.error == "timeout 1s"
    assert r.duration < 5


def test_missing_command(tmp_path):
    r = run_worker(make_worker("echo", command=["lenh_khong_ton_tai_xyz"]), "hi", tmp_path)
    assert not r.ok
    assert r.error.startswith("Không tìm thấy lệnh")


def test_success_with_quota_words_in_stdout_is_not_limit(tmp_path):
    r = run_worker(make_worker("quota_ok"), "hi", tmp_path)
    assert r.ok and r.limit_until is None
    assert "quota" in r.output


def test_hang_with_grandchild_killed_fast(tmp_path):
    r = run_worker(make_worker("hang_child", timeout_seconds=1), "hi", tmp_path)
    assert r.error == "timeout 1s"
    assert r.duration < 5


def test_missing_workdir(tmp_path):
    r = run_worker(make_worker("echo"), "hi", tmp_path / "khong_co")
    assert not r.ok and r.error.startswith("Không tìm thấy thư mục làm việc")


def test_short_stdout_limit_notice_with_exit_0_is_limit(tmp_path):
    w = make_worker("limit_stdout_ok")
    w.limit_patterns.append("hit your limit")
    w.reset_patterns.append(r"resets?\s+(?P<time>\d{1,2}(?::\d{2})?\s*[ap]m)")
    r = run_worker(w, "hi", tmp_path, now=lambda: datetime(2026, 1, 1, 10, 0))
    assert not r.ok and r.error == "hết hạn mức"
    assert r.limit_until == datetime(2026, 1, 1, 15, 0)
