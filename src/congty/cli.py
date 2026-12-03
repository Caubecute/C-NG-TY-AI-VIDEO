"""Dòng lệnh `congty` (tiếng Việt)."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from .config import ConfigError, load_company, load_workers
from .engine import Engine
from .lock import EngineLock
from .plugins import check_environment, load_builtin_plugins
from .quota import usage
from .runner import run_worker
from .scheduler import clear_busy, serve
from .store import Store

STATUS_VI = {"running": "đang chạy", "awaiting_approval": "chờ duyệt",
             "waiting_quota": "chờ hạn mức", "error": "lỗi", "done": "xong",
             "dropped": "đã bỏ"}


WAIT_VI = {"y_tuong": "chờ chọn ý tưởng (dùng --chon)", "content": "chờ duyệt truyện",
           "video": "chờ duyệt video"}


def _waiting(engine: Engine, pid: int) -> str:
    pend = engine.pending_step(pid)
    if pend is None:
        return "chờ duyệt"
    step_id, kind = pend
    label = WAIT_VI.get(step_id, f"chờ duyệt bước {step_id}")
    if kind == "escalation":
        label += f" - chưa đạt sau {engine.company.max_returns} lần, xem nhật ký"
    return label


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
    sub.add_parser("trang-thai", help="xem thợ, dự án và nhật ký gần đây")
    d = sub.add_parser("duyet", help="duyệt dự án đang chờ")
    d.add_argument("pid", type=int)
    d.add_argument("--chon", type=int, help="chọn ý tưởng số N")
    d.add_argument("--gop-y", help="góp ý để làm lại bước này")
    b = sub.add_parser("bo", help="bỏ một dự án")
    b.add_argument("pid", type=int)
    t = sub.add_parser("thu-lai", help="chạy lại dự án bị lỗi (sau khi đã sửa nguyên nhân)")
    t.add_argument("pid", type=int)
    sub.add_parser("chay", help="chạy tiếp các dự án dang dở (một lần)")
    sub.add_parser("phuc-vu", help="chạy liên tục theo lịch trong company.yaml")
    m = sub.add_parser("mo", help="mở thư mục dự án")
    m.add_argument("pid", type=int)
    return p


def _vi(status: str) -> str:
    return STATUS_VI.get(status, status)


def _print_status(engine: Engine, store: Store) -> None:
    now = engine.clock()
    ts = now.timestamp()
    print("Thợ AI:")
    for wid, w in engine.workers.items():
        ws = store.worker_state(wid)
        if ws.busy_project is not None:
            state = "đang làm"
        elif ws.blocked_until is not None and ws.blocked_until > ts:
            state = f"hết hạn mức tới {datetime.fromtimestamp(ws.blocked_until):%H:%M}"
        else:
            state = "rảnh tay"
        u5, uw = usage(w, ws, ts)
        lead = " (trưởng nhóm)" if wid == engine.company.leader else ""
        print(f"  {wid} - {w.label}{lead}: {state}; 5 giờ: {u5:.0f}% · tuần: {uw:.0f}% (ước tính)")
    print("Dự án:")
    projects = [p for p in store.list_projects() if p.company_id == engine.company.id]
    if not projects:
        print("  (chưa có)")
    for p in projects:
        state = _waiting(engine, p.id) if p.status == "awaiting_approval" else _vi(p.status)
        print(f"  #{p.id} [{state}] {p.title or p.request} - {p.folder or '-'}")
    print("Nhật ký gần đây:")
    for e in reversed(store.events(10)):
        print(f"  {datetime.fromtimestamp(e.ts):%d/%m %H:%M} [{e.kind}] {e.message}")


LOCK_BUSY = "phuc-vu đang chạy, sẽ tự làm tiếp."
LOCK_SERVE_BUSY = ("Đã có một tiến trình congty khác đang chạy (phuc-vu hoặc một lệnh khác). "
                   "Đợi nó xong rồi chạy lại.")
ADVANCING = ("giao", "duyet", "chay", "thu-lai", "phuc-vu")
PREFLIGHT = ("giao", "thu-lai", "phuc-vu")


def _run(args, runner, clock) -> int:
    company = load_company(Path(args.company), Path(args.workers) if args.workers else None)
    workers_path = Path(args.workers) if args.workers else company.dir.parent.parent / "workers.yaml"
    workers = load_workers(workers_path)
    load_builtin_plugins()
    db = Path(args.db) if args.db else company.dir / "congty.db"
    if args.cmd in PREFLIGHT:
        problems = check_environment(company)
        if problems:
            print("Chưa sẵn sàng làm việc, cần sửa:")
            for msg in problems:
                print(f"  - {msg}")
            return 2
    lock = EngineLock(company.dir / "congty.lock")
    try:
        # Chỉ một tiến trình được chạy tiếp dự án; ai không giữ khóa thì chỉ ghi nhận.
        locked = args.cmd in ADVANCING and lock.try_acquire()
        if args.cmd == "phuc-vu" and not locked:
            print(LOCK_SERVE_BUSY)
            return 1
        with Store(db) as store:
            kwargs = {"runner": runner or run_worker}
            if clock is not None:
                kwargs["clock"] = clock
            engine = Engine(company, workers, store, **kwargs)
            return _dispatch(args, engine, store, locked)
    finally:
        lock.release()


def _dispatch(args, engine: Engine, store: Store, locked: bool) -> int:
    cmd = args.cmd
    if locked and cmd in ("giao", "duyet", "chay", "thu-lai"):
        clear_busy(engine, store)  # chỉ người giữ khóa mới xóa cờ "đang làm" còn sót
    if cmd == "giao":
        pid = engine.start(args.yeu_cau, args.che_do)
        if not locked:
            print(f"Dự án #{pid}: đã nhận việc. {LOCK_BUSY}")
            return 0
        status = engine.advance(pid)
        print(f"Dự án #{pid}: {_vi(status)} ({status})")
    elif cmd == "trang-thai":
        _print_status(engine, store)
    elif cmd == "duyet":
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
    elif cmd == "phuc-vu":
        print("Đang phục vụ theo lịch. Nhấn Ctrl+C để dừng.")
        serve(engine, store)
    elif cmd == "mo":
        folder = store.get_project(args.pid).folder
        if not folder:
            print(f"Dự án #{args.pid} chưa có thư mục")
            return 1
        if sys.platform == "win32":
            os.startfile(folder)  # type: ignore[attr-defined]
        print(folder)
    return 0


def main(argv: list[str] | None = None, runner=None, clock=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return _run(args, runner, clock)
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
