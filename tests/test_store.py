import pytest

from congty.store import Store, WorkerState


def test_store_roundtrip_survives_reopen(tmp_path):
    db = tmp_path / "x.db"
    s = Store(db)
    pid = s.create_project("video_ai", "truyện ma", "step", False)
    s.set_project(pid, status="awaiting_approval", title="Nhà số 13", folder="/tmp/f", replacements_used=1)
    s.record_step(pid, "y_tuong", "running", 1, "codex1", None, None)
    s.record_step(pid, "y_tuong", "accepted", 1, "codex1", "y_tuong.md", None)
    s.close()
    with Store(db) as s2:
        assert s2.step_status(pid, "y_tuong") == "accepted"
        assert s2.step_status(pid, "nope") is None
        p = s2.get_project(pid)
        assert (p.company_id, p.request, p.mode, p.scheduled) == ("video_ai", "truyện ma", "step", False)
        assert (p.status, p.title, p.folder, p.replacements_used) == ("awaiting_approval", "Nhà số 13", "/tmp/f", 1)
        assert p.error is None


def test_default_status_and_list_filter(tmp_path):
    s = Store(tmp_path / "x.db")
    a = s.create_project("c", "r1", "auto", True)
    b = s.create_project("c", "r2", "auto", False)
    assert s.get_project(a).status == "running" and s.get_project(a).scheduled is True
    s.set_project(b, status="done")
    assert [p.id for p in s.list_projects()] == [a, b]
    assert [p.id for p in s.list_projects("done")] == [b]


def test_set_project_rejects_unknown_field(tmp_path):
    s = Store(tmp_path / "x.db")
    pid = s.create_project("c", "r", "auto", False)
    with pytest.raises(ValueError):
        s.set_project(pid, **{"status = 'x'; --": 1})
    with pytest.raises(ValueError):
        s.set_project(pid, id=5)


def test_events_order(tmp_path):
    s = Store(tmp_path / "x.db")
    for i in range(3):
        s.add_event("k", f"m{i}", pid=None, worker_id="w")
    ev = s.events(2)
    assert [e.message for e in ev] == ["m2", "m1"]
    assert ev[0].worker_id == "w" and ev[0].pid is None and isinstance(ev[0].ts, float)


def test_worker_state(tmp_path):
    db = tmp_path / "x.db"
    s = Store(db)
    assert s.worker_state("w1") == WorkerState("w1", [], None, None)
    s.save_worker_state(WorkerState("w1", [1.5, 2.5], 99.0, 3))
    s.save_worker_state(WorkerState("w1", [1.5, 2.5, 3.5], None, None))
    s.close()
    assert Store(db).worker_state("w1") == WorkerState("w1", [1.5, 2.5, 3.5], None, None)


def test_second_store_can_write_while_first_open(tmp_path):
    db = tmp_path / "shared.sqlite"
    a = Store(db)
    b = Store(db)
    try:
        a.add_event("k", "from a")
        b.add_event("k", "from b")
        a.add_event("k", "again a")
        assert {e.message for e in b.events()} == {"from a", "from b", "again a"}
    finally:
        a.close()
        b.close()


def test_last_event_by_kind(tmp_path):
    from congty.store import Store
    s = Store(tmp_path / "x.db")
    assert s.last_event("schedule") is None
    s.add_event("schedule", "a")
    for i in range(300):
        s.add_event("other", str(i))
    assert s.last_event("schedule").message == "a"
    s.close()
