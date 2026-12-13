"""Dòng lệnh `congty` (tiếng Việt)."""
from __future__ import annotations

import argparse
import os
import errno
import sys
import threading
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

from .config import ConfigError, load_company, load_workers
from .diagnostics import inspect_system
from .engine import Engine
from .engine_parts import parse_briefs
from .lock import EngineLock
from .plugins import check_environment, load_builtin_plugins
from .runner import run_worker
from .posting.outbox import install_auto_post
from .scheduler import clear_busy, serve
from .snapshot import STATUS_VI, WAIT_VI, snapshot
from .store import Store
from .web.server import make_server, start_in_thread

def _port(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        n = 0
    if not 1 <= n <= 65535:
        raise argparse.ArgumentTypeError(f"cổng phải là số từ 1 đến 65535 (nhận được: {text})")
    return n


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="congty", description="Công ty AI làm video truyện tiếng Việt")
    p.add_argument("--company", required=True, help="thư mục công ty, ví dụ companies/video_ai")
    p.add_argument("--db", help="file dữ liệu (mặc định: <thư mục công ty>/congty.db)")
    p.add_argument("--workers", help="file workers.yaml (mặc định: hai cấp trên thư mục công ty)")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="lệnh")
    g = sub.add_parser("giao", help="giao một việc mới cho công ty")
    g.add_argument("yeu_cau", help="yêu cầu, ví dụ: \"truyện ma trường học\"")
    g.add_argument("--che-do", choices=["step", "final", "auto"], default="step",
                   help="step: duyệt ý tưởng và truyện; final: chỉ duyệt video; auto: không duyệt")
    batch = sub.add_parser("giao-lo", help="giao nhiều dự án từ tệp UTF-8, mỗi dòng một yêu cầu")
    batch.add_argument("tep", type=Path)
    batch.add_argument("--che-do", choices=("step", "final", "auto"), default="final")
    sub.add_parser("kiem-tra", help="kiểm tra lệnh AI, công cụ dựng, tư liệu và ổ đĩa")
    sub.add_parser("trang-thai", help="xem thợ, dự án và nhật ký gần đây")
    d = sub.add_parser("duyet", help="duyệt dự án đang chờ")
    d.add_argument("pid", type=int)
    d.add_argument("--chon", type=int, help="chọn ý tưởng số N")
    d.add_argument("--gop-y", help="góp ý để làm lại bước này")
    r = sub.add_parser("dung-lai", help="dựng lại một video đang chờ duyệt")
    r.add_argument("pid", type=int)
    r.add_argument("ten", help="ban_dai hoặc phan_01, phan_02…")
    r.add_argument("--giong", choices=("HoaiMy", "NamMinh"), help="mặc định theo đạo diễn")
    r.add_argument("--toc-do", type=int, choices=(-10, -5, 0, 5, 10, 15, 20),
                   help="phần trăm thay đổi tốc độ giọng đọc")
    r.add_argument("--tat-nhac", action="store_true", help="bỏ nhạc nền cho bản này")
    b = sub.add_parser("bo", help="bỏ một dự án")
    b.add_argument("pid", type=int)
    t = sub.add_parser("thu-lai", help="chạy lại dự án bị lỗi (sau khi đã sửa nguyên nhân)")
    t.add_argument("pid", type=int)
    sub.add_parser("chay", help="chạy tiếp các dự án dang dở (một lần)")
    for name, hlp in (("phuc-vu", "chạy liên tục theo lịch trong company.yaml (kèm bảng điều khiển)"),
                      ("bang-dieu-khien", "như phuc-vu và tự mở bảng điều khiển trên trình duyệt")):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--cong", type=_port, default=8765, help="cổng của bảng điều khiển (mặc định 8765)")
        sp.add_argument("--ten-mien", action="append", default=[], metavar="TEN_MIEN",
                        help="tên miền Cloudflare Tunnel được phép mở bảng điều khiển từ xa, "
                             "ví dụ congty.tenmien.com (cần bật Cloudflare Access)")
        sp.add_argument("--khong-web", action="store_true", help="không bật bảng điều khiển")
    m = sub.add_parser("mo", help="mở thư mục dự án")
    m.add_argument("pid", type=int)
    return p


def _vi(status: str) -> str:
    return STATUS_VI.get(status, status)


def _print_status(engine: Engine, store: Store) -> None:
    snap = snapshot(engine, store, engine.clock())
    print("Thợ AI:")
    for w in [snap["leader"], *snap["workers"]]:
        lead = " (trưởng nhóm)" if w["id"] == snap["leader"]["id"] else ""
        print(f"  {w['id']} - {w['label']}{lead}: {w['status_vi']}; "
              f"5 giờ: {w['pct_5h']}% · tuần: {w['pct_week']}% (ước tính)")
    print("Dự án:")
    if not snap["projects"]:
        print("  (chưa có)")
    for p in reversed(snap["projects"]):
        state = p["waiting"] or p["status_vi"]
        if p.get("video"):
            v = p["video"]
            state += f" · {v['done']}/{v['total']} video"
            if v.get("current"):
                state += f" · {v['current']}"
        print(f"  #{p['id']} [{state}] {p['title'] or p['request']} - {p['folder'] or '-'}")
    print("Nhật ký gần đây:")
    for e in reversed(store.events(10)):
        print(f"  {datetime.fromtimestamp(e.ts):%d/%m %H:%M} [{e.kind}] {e.message}")


LOCK_BUSY = "phuc-vu đang chạy, sẽ tự làm tiếp."
LOCK_SERVE_BUSY = ("Đã có một tiến trình congty khác đang chạy (phuc-vu hoặc một lệnh khác). "
                   "Đợi nó xong rồi chạy lại.")
SERVING = ("phuc-vu", "bang-dieu-khien")
ADVANCING = ("giao", "giao-lo", "duyet", "chay", "thu-lai", "dung-lai", *SERVING)
PREFLIGHT = ("giao", "giao-lo", "thu-lai", "dung-lai", *SERVING)


def _port_busy(exc: OSError) -> bool:
    # Windows: 10048 = cổng đang dùng; 10013 = bị chặn (cổng do chương trình khác giữ riêng)
    return (exc.errno in (errno.EADDRINUSE, errno.EACCES)
            or getattr(exc, "winerror", None) in (10048, 10013))


def _open_running_dashboard(port: int) -> bool:
    """Nếu phuc-vu đã chạy và bảng điều khiển trả lời ở cổng này thì mở trang đó."""
    url = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # bỏ qua proxy
    try:
        with opener.open(url + "/api/trang-thai", timeout=3) as r:
            if r.status != 200:
                return False
    except (OSError, ValueError):
        return False
    webbrowser.open(url)
    print(f"phuc-vu đang chạy, đã mở bảng điều khiển: {url}")
    return True



def _run(args, runner, clock, serve_stop=None) -> int:
    company = load_company(Path(args.company), Path(args.workers) if args.workers else None)
    workers_path = Path(args.workers) if args.workers else company.dir.parent.parent / "workers.yaml"
    workers = load_workers(workers_path)
    load_builtin_plugins()
    db = Path(args.db) if args.db else company.dir / "congty.db"
    server = None
    wake = threading.Event()
    if args.cmd in SERVING and not args.khong_web:
        # Kiểm tra cổng trước mọi việc khác (khóa, kiểm tra môi trường).
        try:
            server = make_server(company, workers, db, wake, port=args.cong,
                                 clock=clock or datetime.now,
                                 remote_hosts=tuple(args.ten_mien))
        except OSError as exc:
            if not _port_busy(exc):
                raise
            if args.cmd == "bang-dieu-khien" and _open_running_dashboard(args.cong):
                return 0
            print(f"Cổng {args.cong} đang bận — dùng --cong khác")
            return 2
    try:
        return _run_locked(args, runner, clock, serve_stop, company, workers, db, server, wake)
    finally:
        if server is not None:
            server.server_close()


def _run_locked(args, runner, clock, serve_stop, company, workers, db, server, wake) -> int:
    lock = EngineLock(company.dir / "congty.lock")
    try:
        # Chỉ một tiến trình được chạy tiếp dự án; ai không giữ khóa thì chỉ ghi nhận.
        locked = args.cmd in ADVANCING and lock.try_acquire()
        if args.cmd in SERVING and not locked:
            if args.cmd == "bang-dieu-khien":
                if server is not None:
                    server.server_close()  # nhả cổng mình vừa giữ trước khi hỏi phuc-vu kia
                if _open_running_dashboard(args.cong):
                    return 0
            print(LOCK_SERVE_BUSY)
            return 1
        if args.cmd in PREFLIGHT:
            problems = check_environment(company)
            if problems:
                print("Chưa sẵn sàng làm việc, cần sửa:")
                for msg in problems:
                    print(f"  - {msg}")
                return 2
        with Store(db) as store:
            kwargs = {"runner": runner or run_worker}
            if clock is not None:
                kwargs["clock"] = clock
            engine = Engine(company, workers, store, **kwargs)
            if locked:  # dự án xong ở lệnh này cũng được xếp hàng tự đăng
                install_auto_post(engine, store)
            return _dispatch(args, engine, store, locked, server, wake, serve_stop)
    finally:
        lock.release()


def _dispatch(args, engine: Engine, store: Store, locked: bool,
              server=None, wake=None, serve_stop=None) -> int:
    cmd = args.cmd
    if locked and cmd in ("giao", "giao-lo", "duyet", "chay", "thu-lai", "dung-lai"):
        clear_busy(engine, store)  # chỉ người giữ khóa mới xóa cờ "đang làm" còn sót
    if cmd == "giao":
        pid = engine.start(args.yeu_cau, args.che_do)
        if not locked:
            print(f"Dự án #{pid}: đã nhận việc. {LOCK_BUSY}")
            return 0
        status = engine.advance(pid)
        print(f"Dự án #{pid}: {_vi(status)} ({status})")
    elif cmd == "giao-lo":
        try:
            text = args.tep.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Không đọc được tệp UTF-8 {args.tep}: {exc}") from None
        requests, skipped = parse_briefs(text)
        ids = engine.start_many(requests, args.che_do)
        print(f"Đã nhận {len(ids)} dự án, bỏ {skipped} dòng trùng.")
        if not locked:
            print(LOCK_BUSY)
        for pid in ids:
            print(f"Dự án #{pid} · {_vi(engine.advance(pid)) if locked else 'đã xếp hàng'}")
    elif cmd == "kiem-tra":
        report = inspect_system(engine)
        for check in report["checks"]:
            mark = "Đạt" if check["ok"] else ("Lưu ý" if check["optional"] else "Thiếu")
            print(f"[{mark}] {check['name']} · {check['detail']}")
        print("Chỉ kiểm tra trên máy, chưa thử đăng nhập hay kết nối dịch vụ.")
        return 2 if report["missing"] else 0
    elif cmd == "trang-thai":
        _print_status(engine, store)
    elif cmd in ("duyet", "dung-lai"):
        if cmd == "dung-lai":
            voice = f"vi-VN-{args.giong}Neural" if args.giong else None
            rate = f"{args.toc_do:+d}%" if args.toc_do is not None else None
            engine.rerender(args.pid, args.ten, voice, rate, args.tat_nhac)
        else:
            engine.approve(args.pid, choice=args.chon, feedback=args.gop_y)
        if not locked:
            print(f"Dự án #{args.pid}: đã ghi nhận. {LOCK_BUSY}")
            return 0
        status = engine.advance(args.pid)
        print(f"Dự án #{args.pid}: {_vi(status)} ({status})")
    elif cmd == "thu-lai":
        engine.retry(args.pid)
        if not locked:
            print(f"Dự án #{args.pid}: sẽ thử lại. {LOCK_BUSY}")
            return 0
        status = engine.advance(args.pid)
        print(f"Dự án #{args.pid}: {_vi(status)} ({status})")
    elif cmd == "bo":
        engine.reject(args.pid)
        print(f"Đã bỏ dự án #{args.pid}")
    elif cmd == "chay":
        if not locked:
            print(LOCK_BUSY)
            return 0
        engine.resume_all()
        print("Đã chạy tiếp các dự án dang dở.")
    elif cmd in SERVING:
        stop = serve_stop if serve_stop is not None else threading.Event()
        if server is not None:
            start_in_thread(server)
            url = f"http://127.0.0.1:{server.server_address[1]}"
            print(f"Bảng điều khiển: {url}")
            for name in getattr(args, "ten_mien", []):
                print(f"Mở từ xa qua Cloudflare Tunnel: https://{name}")
            if cmd == "bang-dieu-khien":
                webbrowser.open(url)
        print("Đang phục vụ theo lịch. Nhấn Ctrl+C để dừng.")
        if serve_stop is not None and wake is not None:
            # hook thử nghiệm: dừng từ luồng khác phải đánh thức vòng chờ ngay
            threading.Thread(target=lambda: (stop.wait(), wake.set()), daemon=True).start()
        try:
            serve(engine, store, wake=wake, stop=stop)
        finally:
            stop.set()
            wake.set()  # để vòng chờ của serve thoát ngay
            if server is not None:
                server.shutdown()
    elif cmd == "mo":
        folder = store.get_project(args.pid).folder
        if not folder:
            print(f"Dự án #{args.pid} chưa có thư mục")
            return 1
        if sys.platform == "win32":
            os.startfile(folder)  # type: ignore[attr-defined]
        print(folder)
    return 0


def main(argv: list[str] | None = None, runner=None, clock=None, _serve_stop=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return _run(args, runner, clock, _serve_stop)
    except ConfigError as exc:
        print(exc.message_vi)
        return 2
    except ValueError as exc:
        print(str(exc))
        return 1
    except KeyError:
        print("Không tìm thấy dự án với số này.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
