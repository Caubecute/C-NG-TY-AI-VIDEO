"""Dữ liệu văn phòng 3D trong snapshot: phòng, chỗ của thợ, chỗ của dự án."""
from congty.config import Department
from congty.office import current_step, rooms
from congty.snapshot import snapshot
from congty.store import WorkerState
from test_engine import env  # noqa: F401


def _at_content(env) -> int:
    """Dự án đang ở bước content (ý tưởng đã duyệt)."""
    pid = env.store.create_project(env.company.id, "Truyện ma", "step", False)
    env.store.record_step(pid, "y_tuong", "approved", 1, None, None, None)
    return pid


def _snap(env):
    return snapshot(env.engine, env.store, env.clock())


def test_rooms_order(env):
    rs = rooms(env.company)
    assert [r["id"] for r in rs] == ["ceo", "y_tuong", "content", "tao_noi_dung", "dao_dien",
                                     "video", "nghi"]
    names = {r["id"]: r["name"] for r in rs}
    assert names["ceo"] == "Phòng họp CEO"
    assert names["video"] == "Xưởng video"
    assert names["nghi"] == "Góc nghỉ"
    assert names["content"] == "Phòng Content"
    kinds = {r["id"]: r["kind"] for r in rs}
    assert kinds == {"ceo": "ceo", "y_tuong": "dept", "content": "dept", "tao_noi_dung": "dept",
                     "dao_dien": "dept", "video": "tool", "nghi": "lounge"}


def test_rooms_unused_department_and_collision(env):
    env.company.departments.append(Department(
        id="ceo", name="Phòng Lạ", prompt_file="x.md", workers=["gemini1"], output_file="x.md"))
    ids = [r["id"] for r in rooms(env.company)]
    assert ids == ["ceo", "y_tuong", "content", "tao_noi_dung", "dao_dien", "video", "ceo_2",
                   "nghi"]
    assert {r["id"]: r["name"] for r in rooms(env.company)}["ceo_2"] == "Phòng Lạ"


def test_current_step(env):
    pid = _at_content(env)
    assert current_step(env.engine, pid).id == "content"
    for s in ("content", "tao_noi_dung", "dao_dien", "video"):
        env.store.record_step(pid, s, "approved", 1, None, None, None)
    assert current_step(env.engine, pid) is None


def test_worker_rooms(env):
    pid = _at_content(env)
    ts = env.clock().timestamp()
    env.store.save_worker_state(WorkerState("gemini1", [], None, pid, "Phòng Content: x", ts - 5))
    env.store.save_worker_state(WorkerState("chatgpt1", [], ts + 3600, None))
    wr = _snap(env)["office"]["worker_rooms"]
    assert wr == {"claude1": "ceo", "gemini1": "content", "chatgpt1": "nghi"}
    env.store.save_worker_state(WorkerState("claude1", [], None, pid, "Duyệt Phòng Content: x", ts))
    env.store.save_worker_state(WorkerState("gemini1", [], None, None))
    wr = _snap(env)["office"]["worker_rooms"]
    assert wr == {"claude1": "content", "gemini1": "nghi", "chatgpt1": "nghi"}


def test_worker_busy_other_company(env):
    other = env.store.create_project("cong_ty_khac", "Việc khác", "step", False)
    ts = env.clock().timestamp()
    env.store.save_worker_state(WorkerState("gemini1", [], None, other, "Phòng X: y", ts))
    env.store.save_worker_state(WorkerState("claude1", [], None, other, "Duyệt X: y", ts))
    wr = _snap(env)["office"]["worker_rooms"]
    assert wr["gemini1"] == "nghi"
    assert wr["claude1"] == "ceo"


def test_office_projects(env):
    pid = env.engine.start("Truyện ma", "step")
    env.engine.advance(pid)
    assert env.store.get_project(pid).status == "awaiting_approval"
    done = env.store.create_project(env.company.id, "Xong", "step", False)
    env.store.set_project(done, status="done")
    dropped = env.store.create_project(env.company.id, "Bỏ", "step", False)
    env.store.set_project(dropped, status="dropped")
    mid = _at_content(env)
    projects = {p["id"]: p for p in _snap(env)["office"]["projects"]}
    assert set(projects) == {pid, mid}
    assert projects[pid]["room"] == "y_tuong" and projects[pid]["waiting"] is True
    assert projects[mid]["room"] == "content" and projects[mid]["waiting"] is False
    assert projects[mid]["title"] == "Truyện ma"
