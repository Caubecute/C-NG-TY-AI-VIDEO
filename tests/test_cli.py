import shutil
from datetime import datetime
from pathlib import Path

import pytest

from congty import cli, notify
from congty.plugins import clear_registry, register
from congty.store import Store, WorkerState
from test_engine import DEFAULT_OUTPUTS, FakeRunner, StubVideo, Clock

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cenv(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: None)
    cdir = tmp_path / "companies" / "video_ai"
    shutil.copytree(ROOT / "companies" / "video_ai", cdir)
    fx = Path(__file__).resolve().parent / "fixtures"  # cấu hình 3 AI cũ (xem test_engine)
    shutil.copy(fx / "company_3_ai.yaml", cdir / "company.yaml")
    shutil.copy(fx / "workers_3_ai.yaml", tmp_path / "workers.yaml")
    for d in DEFAULT_OUTPUTS:
        p = cdir / "prompts" / f"{d}.md"
        p.write_text(f"[[DEPT:{d}]]\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    clear_registry()
    register(StubVideo())
    yield cdir
    clear_registry()


def run(cdir, *args, runner=None, clock=None):
    return cli.main(["--company", str(cdir), *args], runner=runner or FakeRunner(), clock=clock)


def test_cli_giao_and_trang_thai(cenv, capsys):
    assert run(cenv, "giao", "truyện ma trường học", "--che-do", "auto") == 0
    out = capsys.readouterr().out
    assert "done" in out and "#1" in out
    assert run(cenv, "trang-thai") == 0
    out = capsys.readouterr().out
    assert "rảnh tay" in out
    assert "ước tính" in out
    assert "(trưởng nhóm)" in out
    assert "xong" in out


def test_cli_status_busy_and_blocked(cenv, capsys):
    run(cenv, "trang-thai")
    capsys.readouterr()
    store = Store(cenv / "congty.db")
    store.save_worker_state(WorkerState("chatgpt1", [], datetime(2030, 1, 1, 9, 5).timestamp(), None))
    store.close()
    store = Store(cenv / "congty.db")
    store.save_worker_state(WorkerState("claude1", [], None, 7))
    store.close()
    run(cenv, "trang-thai", clock=Clock())
    out = capsys.readouterr().out
    assert "hết hạn mức tới 09:05" in out
    assert "đang làm" in out  # trang-thai không xóa cờ


def test_cli_clears_stale_busy_on_startup(cenv, capsys):
    run(cenv, "trang-thai")
    store = Store(cenv / "congty.db")
    store.save_worker_state(WorkerState("claude1", [], None, 99))
    store.close()
    run(cenv, "trang-thai")
    store = Store(cenv / "congty.db")
    assert store.worker_state("claude1").busy_project == 99
    store.close()
    run(cenv, "chay")
    store = Store(cenv / "congty.db")
    assert store.worker_state("claude1").busy_project is None
    store.close()


def test_cli_approve_and_drop(cenv, capsys):
    assert run(cenv, "giao", "truyện ma", "--che-do", "step") == 0
    assert "chờ duyệt" in capsys.readouterr().out
    assert run(cenv, "duyet", "1", "--chon", "2") == 0
    assert run(cenv, "bo", "1") == 0
    assert run(cenv, "mo", "1") == 0
    assert "du_an" in capsys.readouterr().out
    assert run(cenv, "duyet", "99") == 1


def test_cli_chay(cenv):
    assert run(cenv, "chay") == 0


def test_cli_bad_company_exit_2(tmp_path, capsys):
    assert cli.main(["--company", str(tmp_path / "khong_co"), "trang-thai"], runner=FakeRunner()) == 2
    assert capsys.readouterr().out.strip()


BUSY_MSG = "phuc-vu đang chạy, sẽ tự làm tiếp."


@pytest.fixture
def held_lock(cenv):
    from congty.lock import EngineLock
    lk = EngineLock(cenv / "congty.lock")
    assert lk.try_acquire()
    yield lk
    lk.release()


def test_cli_giao_with_lock_held_starts_without_advancing(cenv, held_lock, capsys):
    runner = FakeRunner()
    assert run(cenv, "giao", "truyện ma", "--che-do", "auto", runner=runner) == 0
    out = capsys.readouterr().out
    assert BUSY_MSG in out and "#1" in out
    assert runner.calls == []
    store = Store(cenv / "congty.db")
    assert store.get_project(1).status == "running"
    store.close()


def test_cli_duyet_with_lock_held_only_approves(cenv, capsys):
    assert run(cenv, "giao", "truyện ma", "--che-do", "step") == 0
    from congty.lock import EngineLock
    lk = EngineLock(cenv / "congty.lock")
    assert lk.try_acquire()
    try:
        runner = FakeRunner()
        capsys.readouterr()
        assert run(cenv, "duyet", "1", "--chon", "2", runner=runner) == 0
        assert BUSY_MSG in capsys.readouterr().out
        assert runner.calls == []
        store = Store(cenv / "congty.db")
        assert store.get_project(1).status == "running"
        store.close()
    finally:
        lk.release()


def test_cli_chay_with_lock_held_keeps_busy_flags(cenv, held_lock, capsys):
    run(cenv, "trang-thai")
    store = Store(cenv / "congty.db")
    store.save_worker_state(WorkerState("claude1", [], None, 99))
    store.close()
    capsys.readouterr()
    runner = FakeRunner()
    assert run(cenv, "chay", runner=runner) == 0
    assert BUSY_MSG in capsys.readouterr().out
    store = Store(cenv / "congty.db")
    assert store.worker_state("claude1").busy_project == 99  # cờ của phuc-vu không bị xóa
    store.close()


def test_cli_phuc_vu_holds_lock_while_serving(cenv, monkeypatch, capsys):
    from congty.lock import EngineLock
    seen = []

    def fake_serve(engine, store, **_kw):
        seen.append(EngineLock(cenv / "congty.lock").try_acquire())

    monkeypatch.setattr(cli, "serve", fake_serve)
    assert run(cenv, "phuc-vu", "--khong-web") == 0
    assert seen == [False]
    lk = EngineLock(cenv / "congty.lock")
    assert lk.try_acquire()  # đã nhả khi dừng
    lk.release()


def test_cli_phuc_vu_refuses_when_lock_held(cenv, held_lock, monkeypatch, capsys):
    monkeypatch.setattr(cli, "serve", lambda e, s, **k: pytest.fail("không được phục vụ"))
    assert run(cenv, "phuc-vu", "--khong-web") == 1
    assert capsys.readouterr().out.strip()


PROBLEM = "Chưa có ffmpeg: chạy `winget install Gyan.FFmpeg` rồi mở lại cửa sổ dòng lệnh."


def test_cli_giao_preflight_problems_exit_2_without_starting(cenv, monkeypatch, capsys):
    monkeypatch.setattr(cli, "check_environment", lambda company: [PROBLEM, "Chưa có clip"])
    runner = FakeRunner()
    assert run(cenv, "giao", "truyện ma", runner=runner) == 2
    out = capsys.readouterr().out
    assert PROBLEM in out and "Chưa có clip" in out
    assert runner.calls == []
    store = Store(cenv / "congty.db")
    assert store.list_projects() == []
    store.close()


def test_cli_phuc_vu_preflight_problems_exit_2(cenv, monkeypatch, capsys):
    monkeypatch.setattr(cli, "check_environment", lambda company: [PROBLEM])
    monkeypatch.setattr(cli, "serve", lambda e, s: pytest.fail("không được phục vụ"))
    assert run(cenv, "phuc-vu") == 2
    assert PROBLEM in capsys.readouterr().out


def _error_project(cenv):
    from congty.runner import RunResult
    bad = RunResult(False, "", None, "exit 1: hỏng", 0.1)
    runner = FakeRunner()
    runner.overrides[("chatgpt1", "y_tuong")] = [bad]
    runner.overrides[("gemini1", "y_tuong")] = [bad]
    assert run(cenv, "giao", "truyện ma", "--che-do", "auto", runner=runner) == 0


def test_cli_thu_lai_resumes_error_project(cenv, capsys):
    _error_project(cenv)
    assert "lỗi" in capsys.readouterr().out
    assert run(cenv, "thu-lai", "1") == 0
    assert "done" in capsys.readouterr().out
    assert run(cenv, "thu-lai", "1") == 1  # không còn lỗi
    assert "chỉ thử lại được dự án lỗi" in capsys.readouterr().out


def test_cli_thu_lai_with_lock_held_only_marks_running(cenv, capsys):
    _error_project(cenv)
    from congty.lock import EngineLock
    lk = EngineLock(cenv / "congty.lock")
    assert lk.try_acquire()
    try:
        runner = FakeRunner()
        assert run(cenv, "thu-lai", "1", runner=runner) == 0
        assert BUSY_MSG in capsys.readouterr().out
        assert runner.calls == []
        store = Store(cenv / "congty.db")
        assert store.get_project(1).status == "running"
        store.close()
    finally:
        lk.release()


def test_trang_thai_shows_which_step_waits(cenv, capsys):
    run(cenv, "giao", "truyện ma", "--che-do", "step")
    capsys.readouterr()
    run(cenv, "trang-thai")
    assert "chờ chọn ý tưởng (dùng --chon)" in capsys.readouterr().out
    run(cenv, "duyet", "1", "--chon", "2")
    capsys.readouterr()
    run(cenv, "trang-thai")
    assert "chờ duyệt truyện" in capsys.readouterr().out
    run(cenv, "giao", "truyện ma 2", "--che-do", "final")
    capsys.readouterr()
    run(cenv, "trang-thai")
    assert "chờ duyệt video" in capsys.readouterr().out


def test_duyet_chon_with_gop_y_rejected(cenv, capsys):
    run(cenv, "giao", "truyện ma", "--che-do", "step")
    capsys.readouterr()
    assert run(cenv, "duyet", "1", "--chon", "2", "--gop-y", "thêm biển") == 1
    assert "--chon" in capsys.readouterr().out


def test_main_reconfigures_stdout_and_stderr_utf8(cenv, monkeypatch):
    import sys

    class S:
        def __init__(self):
            self.enc = None

        def reconfigure(self, encoding):
            self.enc = encoding

        def write(self, s):
            return len(s)

        def flush(self):
            pass

    out, err = S(), S()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    run(cenv, "trang-thai")
    assert out.enc == "utf-8" and err.enc == "utf-8"


# ---- bảng điều khiển trong phuc-vu ----
import socket
import threading
import time
import urllib.error
import urllib.request


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_serve(cdir, cmd, port, runner=None):
    stop = threading.Event()
    box = {}

    def target():
        box["code"] = cli.main(["--company", str(cdir), cmd, "--cong", str(port)],
                               runner=runner or FakeRunner(), _serve_stop=stop)

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, stop, box


def _get(url, tries=100):
    for _ in range(tries):
        try:
            return urllib.request.urlopen(url, timeout=5)
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.1)
    raise AssertionError("máy chủ web không lên")


def test_cli_phuc_vu_starts_web_once(cenv, capsys):
    port = _free_port()
    t, stop, box = _start_serve(cenv, "phuc-vu", port)
    try:
        r = _get(f"http://127.0.0.1:{port}/api/trang-thai")
        assert r.status == 200
    finally:
        stop.set()
        t.join(10)
    assert not t.is_alive() and box["code"] == 0
    assert f"Bảng điều khiển: http://127.0.0.1:{port}" in capsys.readouterr().out
    with pytest.raises(OSError):  # máy chủ đã tắt hẳn
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/trang-thai", timeout=2)


def test_port_in_use_exit_2(cenv, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        code = cli.main(["--company", str(cenv), "phuc-vu", "--cong", str(port)], runner=FakeRunner())
    out = capsys.readouterr().out
    assert code == 2
    assert f"Cổng {port} đang bận — dùng --cong khác" in out
    assert not (cenv / "congty.lock").exists()  # chưa đụng tới khóa


def test_khong_web_has_no_server(cenv):
    stop = threading.Event()
    stop.set()
    port = _free_port()
    code = cli.main(["--company", str(cenv), "phuc-vu", "--khong-web", "--cong", str(port)],
                    runner=FakeRunner(), _serve_stop=stop)
    assert code == 0
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)


def test_bang_dieu_khien_opens_browser(cenv, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    port = _free_port()
    t, stop, box = _start_serve(cenv, "bang-dieu-khien", port)
    try:
        _get(f"http://127.0.0.1:{port}/api/trang-thai")
    finally:
        stop.set()
        t.join(10)
    assert opened == [f"http://127.0.0.1:{port}"]


# ---- phuc-vu đã chạy sẵn / cổng không hợp lệ ----
def _real_server(cenv, port):
    from congty.config import load_company, load_workers
    from congty.web.server import make_server, start_in_thread
    company = load_company(cenv)
    workers = load_workers(cenv.parent.parent / "workers.yaml")
    server = make_server(company, workers, cenv / "congty.db", threading.Event(), port=port)
    start_in_thread(server)
    return server


def test_bang_dieu_khien_when_phuc_vu_already_runs_opens_page(cenv, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(cli, "serve", lambda e, s, **k: pytest.fail("không được phục vụ lần hai"))
    port = _free_port()
    server = _real_server(cenv, port)
    try:
        code = cli.main(["--company", str(cenv), "bang-dieu-khien", "--cong", str(port)],
                        runner=FakeRunner())
    finally:
        server.shutdown()
        server.server_close()
    url = f"http://127.0.0.1:{port}"
    assert code == 0 and opened == [url]
    assert f"phuc-vu đang chạy, đã mở bảng điều khiển: {url}" in capsys.readouterr().out


def test_bang_dieu_khien_lock_held_and_page_answers_opens_page(cenv, held_lock, monkeypatch,
                                                                capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(cli, "check_environment", lambda company: ["không được kiểm tra"])
    port = _free_port()
    server = _real_server(cenv, port)
    try:
        code = cli.main(["--company", str(cenv), "bang-dieu-khien", "--khong-web",
                         "--cong", str(port)], runner=FakeRunner())
    finally:
        server.shutdown()
        server.server_close()
    assert code == 0 and opened == [f"http://127.0.0.1:{port}"]
    assert "phuc-vu đang chạy, đã mở bảng điều khiển" in capsys.readouterr().out


def test_bang_dieu_khien_lock_held_nothing_answers_keeps_error(cenv, held_lock, monkeypatch,
                                                                capsys):
    monkeypatch.setattr("webbrowser.open", lambda url: pytest.fail("không được mở"))
    port = _free_port()
    code = cli.main(["--company", str(cenv), "bang-dieu-khien", "--cong", str(port)],
                    runner=FakeRunner())
    assert code == 1 and cli.LOCK_SERVE_BUSY in capsys.readouterr().out


def test_bang_dieu_khien_port_busy_by_other_program_keeps_error(cenv, monkeypatch, capsys):
    monkeypatch.setattr("webbrowser.open", lambda url: pytest.fail("không được mở"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        code = cli.main(["--company", str(cenv), "bang-dieu-khien", "--cong", str(port)],
                        runner=FakeRunner())
    assert code == 2 and f"Cổng {port} đang bận" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["0", "65536", "-1", "abc"])
def test_invalid_port_exit_2(cenv, capsys, bad):
    with pytest.raises(SystemExit) as ei:
        cli.main(["--company", str(cenv), "phuc-vu", "--cong", bad])
    assert ei.value.code == 2
    assert "cổng phải là số từ 1 đến 65535" in capsys.readouterr().err


def test_port_permission_denied_counts_as_busy():
    import errno as _errno
    assert cli._port_busy(OSError(_errno.EACCES, "denied"))
    e = OSError(_errno.EACCES, "denied")
    e.winerror = 10013
    assert cli._port_busy(e)
    assert not cli._port_busy(OSError(_errno.ENOENT, "x"))


def test_windows_server_does_not_reuse_address(cenv, monkeypatch):
    from congty.web import server as srvmod
    monkeypatch.setattr(srvmod.sys, "platform", "win32")
    server = _real_server(cenv, 0)
    try:
        assert server.allow_reuse_address is False
    finally:
        server.shutdown()
        server.server_close()


def test_cli_done_project_is_queued_for_auto_post_accounts(cenv, capsys):
    from congty.posting import accounts as acc
    from congty.posting.outbox import list_posts

    with Store(cenv / "congty.db") as store:
        a = acc.upsert_account(store, "youtube", "UC1", "Kênh")
        acc.set_auto_post(store, a.id, True)
    assert run(cenv, "giao", "truyện ma", "--che-do", "auto") == 0
    assert "done" in capsys.readouterr().out
    with Store(cenv / "congty.db") as store:
        assert [(p.account_id, p.file) for p in list_posts(store)] == [(a.id, "video/ban_dai.mp4")]


def test_ten_mien_flag_parses():
    a = cli.build_parser().parse_args(
        ["--company", "x", "phuc-vu", "--ten-mien", "congty.tenmien.com"])
    assert a.ten_mien == ["congty.tenmien.com"]
    assert cli.build_parser().parse_args(["--company", "x", "phuc-vu"]).ten_mien == []


def test_cli_rerender_only_at_video_review(cenv, capsys):
    assert run(cenv, "giao", "truyện ma", "--che-do", "final") == 0
    assert run(cenv, "dung-lai", "1", "phan_99") == 1
    capsys.readouterr()
    assert run(cenv, "dung-lai", "1", "ban_dai", "--giong", "NamMinh",
               "--toc-do", "-10", "--tat-nhac") == 0
    assert "awaiting_approval" in capsys.readouterr().out
    assert run(cenv, "duyet", "1") == 0
    assert run(cenv, "dung-lai", "1", "ban_dai") == 1


def test_batch_file_utf8_bom_and_final_gate(cenv, tmp_path, capsys):
    path = tmp_path / "de-tai.txt"
    path.write_text("Mây trắng\n  MÂY   TRẮNG\n\nTrăng sáng", encoding="utf-8-sig")
    assert run(cenv, "giao-lo", str(path)) == 0
    assert "2 dự án, bỏ 1 dòng trùng" in capsys.readouterr().out
    with Store(cenv / "congty.db") as store:
        projects = store.list_projects()
        assert [p.request for p in projects] == ["Mây trắng", "Trăng sáng"]
        assert all(p.mode == "final" and p.status == "awaiting_approval" for p in projects)
    assert run(cenv, "giao-lo", str(tmp_path / "missing.txt")) == 1


def test_diagnostic_without_clips_or_worker(cenv, capsys, monkeypatch):
    monkeypatch.setattr("congty.diagnostics.shutil.which", lambda *a, **kw: None)
    assert run(cenv, "kiem-tra") == 2
    lines = capsys.readouterr().out
    assert "[Thiếu] Clip nền" in lines and "ffmpeg" in lines and "Kênh đăng" in lines
