"""Dữ liệu cho văn phòng 3D: phòng nào, thợ đứng phòng nào, dự án nằm phòng nào.

Chỉ đọc trạng thái có sẵn (cấu hình công ty, bảng steps/workers/projects), không đổi gì.
"""
from __future__ import annotations

from .config import Step
from .engine import DONE_AI, Engine
from .store import Project, Store

CEO = "ceo"
LOUNGE = "nghi"
TOOL_ROOM_NAMES = {"video": "Xưởng video"}
OFFICE_STATUSES = ("running", "awaiting_approval", "waiting_quota", "error")
MAX_OFFICE_PROJECTS = 50


def current_step(engine: Engine, pid: int, states: dict[str, str] | None = None) -> Step | None:
    """Bước đầu tiên chưa xong của dự án, giống thứ tự Engine._run_pipeline."""
    for step in engine.company.pipeline:
        status = states.get(step.id) if states is not None else engine.store.step_status(pid, step.id)
        if status not in DONE_AI:
            return step
    return None


def _free_id(wanted: str, taken: set[str]) -> str:
    if wanted not in taken:
        return wanted
    n = 2
    while f"{wanted}_{n}" in taken:
        n += 1
    return f"{wanted}_{n}"


def _room_map(company) -> tuple[list[dict], dict[str, str]]:
    """Danh sách phòng + bảng "khóa nguồn" → id phòng.

    Khóa nguồn: "dept:<id phòng ban>" hoặc "step:<id bước công cụ>".
    """
    taken = {CEO, LOUNGE}
    middle: list[dict] = []
    key_to_room: dict[str, str] = {}
    depts = {d.id: d for d in company.departments}

    def add(key: str, wanted: str, name: str, kind: str) -> None:
        if key in key_to_room:
            return
        rid = _free_id(wanted, taken)
        taken.add(rid)
        key_to_room[key] = rid
        middle.append({"id": rid, "name": name, "kind": kind})

    for step in company.pipeline:
        if step.type == "ai" and step.department in depts:
            d = depts[step.department]
            add(f"dept:{d.id}", d.id, d.name, "dept")
        elif step.type == "tool":
            add(f"step:{step.id}", step.id, TOOL_ROOM_NAMES.get(step.plugin or "", step.id), "tool")
    for d in company.departments:
        add(f"dept:{d.id}", d.id, d.name, "dept")
    rooms_ = ([{"id": CEO, "name": "Phòng họp CEO", "kind": "ceo"}] + middle
              + [{"id": LOUNGE, "name": "Góc nghỉ", "kind": "lounge"}])
    return rooms_, key_to_room


def rooms(company) -> list[dict]:
    return _room_map(company)[0]


def step_room(key_to_room: dict[str, str], step: Step | None) -> str | None:
    if step is None:
        return None
    key = f"dept:{step.department}" if step.type == "ai" else f"step:{step.id}"
    return key_to_room.get(key)


def office_dict(engine: Engine, store: Store, workers: list[dict], leader: dict,
                live: list[Project], stages: dict[int, Step | None]) -> dict:
    company = engine.company
    rooms_, key_to_room = _room_map(company)

    def project_room(pid: int) -> str | None:
        return step_room(key_to_room, stages.get(pid))

    worker_rooms: dict[str, str] = {}
    for w in [leader, *workers]:
        home = CEO if w is leader else LOUNGE
        room = None
        if w["status"] == "dang_lam":
            busy = store.worker_state(w["id"]).busy_project
            if busy is not None:
                room = project_room(busy)
        worker_rooms[w["id"]] = room or home

    projects = []
    for p in live:
        projects.append({"id": p.id, "title": p.title or p.request,
                         "room": project_room(p.id) or CEO,
                         "waiting": p.status == "awaiting_approval"})
    return {"rooms": rooms_, "worker_rooms": worker_rooms, "projects": projects}
