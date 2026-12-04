"""Ảnh chụp trạng thái công ty: dùng chung cho `congty trang-thai` và bảng điều khiển web."""
from __future__ import annotations

import math
from datetime import datetime

from .config import Worker
from .engine import Engine
from .office import office_dict
from .quota import usage
from .scheduler import schedule_enabled
from .store import Project, Store

STATUS_VI = {"running": "đang chạy", "awaiting_approval": "chờ duyệt",
             "waiting_quota": "chờ hạn mức", "error": "lỗi", "done": "xong",
             "dropped": "đã bỏ"}

WAIT_VI = {"y_tuong": "chờ chọn ý tưởng (dùng --chon)", "content": "chờ duyệt truyện",
           "video": "chờ duyệt video"}

LEADER_TAG = " (trưởng nhóm)"
MAX_PROJECTS = 50
MAX_EVENTS = 50
# Engine ghi sự kiện "<Phòng> nộp bài (<worker>)" (kind "engine", có worker_id) khi thợ nộp bài.
REPORT_MARK = "nộp bài"
REPORT_WINDOW = 60.0  # giây


DEFAULT_MODE = "step"
DEFAULT_MUSIC_DB = -18.0
DEFAULT_SPACING_H = 3.0


def _float_setting(store: Store, key: str, default: float) -> float:
    raw = store.get_setting(key)
    try:
        v = float(str(raw).strip()) if raw is not None else default
    except ValueError:
        return default
    return v if math.isfinite(v) else default


def settings_dict(company, store: Store) -> dict:
    """Cài đặt đã lưu (chuỗi trong bảng settings) đổi sang kiểu dùng được: bool, float."""
    return {
        "default_mode": store.get_setting("default_mode") or DEFAULT_MODE,
        "schedule_enabled": schedule_enabled(company, store),
        "music_enabled": (store.get_setting("music_enabled") or "1").strip() != "0",
        "music_volume_db": _float_setting(store, "music_volume_db", DEFAULT_MUSIC_DB),
        "khoang_cach_dang_gio": _float_setting(store, "khoang_cach_dang_gio", DEFAULT_SPACING_H),
    }


def _waiting(engine: Engine, pid: int) -> str:
    pend = engine.pending_step(pid)
    if pend is None:
        return "chờ duyệt"
    step_id, kind = pend
    label = WAIT_VI.get(step_id, f"chờ duyệt bước {step_id}")
    if kind == "escalation":
        label += f" - chưa đạt sau {engine.company.max_returns} lần, xem nhật ký"
    return label


def _worker_dict(engine: Engine, store: Store, wid: str, w: Worker, now: datetime,
                 depts: dict[str, list[str]]) -> dict:
    ts = now.timestamp()
    ws = store.worker_state(wid)
    reopen = None
    task = None
    elapsed = None
    if ws.blocked_until is not None and ws.blocked_until > ts:
        status = "het_han_muc"
        reopen = datetime.fromtimestamp(ws.blocked_until).strftime("%H:%M")
        status_vi = f"hết hạn mức tới {reopen}"
    elif ws.busy_project is not None:
        status, status_vi = "dang_lam", "đang làm"
        task = ws.busy_label
        if ws.busy_since is not None:
            secs = max(0, int(ts - ws.busy_since))
            elapsed = f"{secs // 60:02d}:{secs % 60:02d}"
    else:
        status, status_vi = "ranh", "rảnh tay"
    u5, uw = usage(w, ws, ts)
    label = w.label.replace(LEADER_TAG, "").strip()
    return {"id": wid, "label": label, "kind": w.kind, "status": status, "status_vi": status_vi,
            "task": task, "elapsed": elapsed, "reopen": reopen,
            "pct_5h": round(u5), "pct_week": round(uw), "departments": depts.get(wid, [])}


def _others(engine: Engine) -> list[str]:
    parent = engine.company.dir.parent
    me = engine.company.dir.name
    try:
        return sorted(d.name for d in parent.iterdir()
                      if d.is_dir() and d.name != me and (d / "company.yaml").is_file())
    except OSError:
        return []


def project_dict(engine: Engine, p: Project) -> dict:
    waiting = p.status == "awaiting_approval"
    pend = engine.pending_step(p.id) if waiting else None
    return {
        "id": p.id, "title": p.title, "request": p.request, "status": p.status,
        "status_vi": STATUS_VI.get(p.status, p.status), "mode": p.mode,
        "waiting": _waiting(engine, p.id) if waiting else None,
        "pending": {"step": pend[0], "kind": pend[1]} if pend else None,
        "folder": p.folder}


def snapshot(engine: Engine, store: Store, now: datetime) -> dict:
    company = engine.company
    ts = now.timestamp()
    depts: dict[str, list[str]] = {}
    order: list[str] = []
    for d in company.departments:
        for wid in d.workers:
            depts.setdefault(wid, []).append(d.name)
            if wid != company.leader and wid in engine.workers and wid not in order:
                order.append(wid)
    leader = _worker_dict(engine, store, company.leader, engine.workers[company.leader], now, depts)
    workers = [_worker_dict(engine, store, wid, engine.workers[wid], now, depts) for wid in order]
    everyone = [leader, *workers]
    counts = {k: sum(1 for w in everyone if w["status"] == k) for k in ("dang_lam", "ranh", "het_han_muc")}

    links = [{"from": "leader", "to": w["id"], "label": w["task"] or "", "state": "giao"}
             for w in workers if w["status"] == "dang_lam"]
    events = store.events(MAX_EVENTS)
    reported: set[str] = set()
    for e in events:
        if (e.worker_id and REPORT_MARK in e.message and 0 <= ts - e.ts <= REPORT_WINDOW
                and e.worker_id in order and e.worker_id not in reported):
            reported.add(e.worker_id)
            links.append({"from": "leader", "to": e.worker_id, "label": e.message,
                          "state": "bao_cao"})

    mine = [p for p in store.list_projects() if p.company_id == company.id]
    projects = []
    for p in sorted(mine, key=lambda p: p.id, reverse=True)[:MAX_PROJECTS]:
        projects.append(project_dict(engine, p))

    posts_loi = store._conn.execute("SELECT COUNT(*) FROM posts WHERE status='loi'").fetchone()[0]

    return {
        "now": ts,
        "posts_loi": int(posts_loi),
        "company": {"id": company.id, "name": company.name, "others": _others(engine)},
        "settings": settings_dict(company, store),
        "counts": counts, "leader": leader, "workers": workers, "links": links,
        "projects": projects,
        "office": office_dict(engine, store, workers, leader),
        "events": [{"ts": datetime.fromtimestamp(e.ts).strftime("%H:%M:%S"), "kind": e.kind,
                    "message": e.message, "worker_id": e.worker_id} for e in events],
    }
