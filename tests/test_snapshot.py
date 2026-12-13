import time
from datetime import datetime, timedelta

from congty import cli
from congty.snapshot import snapshot
from congty.store import WorkerState
from test_cli import cenv, run  # noqa: F401
from test_engine import env  # noqa: F401


def _now(env):
    return env.clock()


def test_worker_statuses_and_bars(env):
    now = _now(env)
    ts = now.timestamp()
    env.store.save_worker_state(WorkerState(
        "chatgpt1", [ts - 100, ts - 200, ts - 6 * 3600],
        datetime(2026, 12, 3, 18, 6).timestamp(), None))
    env.store.save_worker_state(WorkerState(
        "gemini1", [], None, 7, "Phòng Ý tưởng: abc", ts - 150))
    snap = snapshot(env.engine, env.store, now)
    by = {w["id"]: w for w in snap["workers"]}
    assert set(by) == {"chatgpt1", "gemini1"}  # trưởng nhóm không nằm trong workers
    b = by["chatgpt1"]
    assert b["status"] == "het_han_muc" and b["reopen"] == "18:06"
    assert b["status_vi"] == "hết hạn mức tới 18:06"
    lim5, limw = env.workers["chatgpt1"].runs_per_5h, env.workers["chatgpt1"].runs_per_week
    assert b["pct_5h"] == round(2 / lim5 * 100) and b["pct_week"] == round(3 / limw * 100)
    g = by["gemini1"]
    assert g["status"] == "dang_lam" and g["status_vi"] == "đang làm"
    assert g["task"] == "Phòng Ý tưởng: abc" and g["elapsed"] == "02:30" and g["reopen"] is None
    assert snap["leader"]["id"] == "claude1" and snap["leader"]["status"] == "ranh"
    assert snap["leader"]["status_vi"] == "rảnh tay" and snap["leader"]["task"] is None
    assert "Phòng Ý tưởng" in g["departments"] and "Phòng Đạo diễn" in g["departments"]


def test_expired_block_and_stale_label_are_idle(env):
    now = _now(env)
    ts = now.timestamp()
    env.store.save_worker_state(WorkerState("gemini1", [], ts - 10, None, "cũ", ts - 99))
    w = {x["id"]: x for x in snapshot(env.engine, env.store, now)["workers"]}["gemini1"]
    assert w["status"] == "ranh" and w["task"] is None and w["elapsed"] is None
    assert w["reopen"] is None


def test_links_for_busy_workers(env):
    ts = time.time()  # Store.add_event dùng giờ thật
    env.store.save_worker_state(WorkerState("gemini1", [], None, 7, "Phòng Content: x", ts - 5))
    env.store.add_event("engine", "Phòng Ý tưởng nộp bài (chatgpt1)", pid=1, worker_id="chatgpt1")
    env.store.add_event("engine", "Bước y_tuong xong", pid=1, worker_id="chatgpt1")
    links = snapshot(env.engine, env.store, datetime.fromtimestamp(ts + 1))["links"]
    assert {"from": "leader", "to": "gemini1", "label": "Phòng Content: x", "state": "giao"} in links
    bao = [l for l in links if l["state"] == "bao_cao"]
    assert [l["to"] for l in bao] == ["chatgpt1"]
    # quá 60 giây thì hết báo cáo
    later = datetime.fromtimestamp(ts + 3600)
    assert not [l for l in snapshot(env.engine, env.store, later)["links"] if l["state"] == "bao_cao"]


def test_projects_newest_first_with_waiting_label(env):
    p1 = env.engine.start("truyện một", "auto")
    p2 = env.engine.start("truyện hai", "step")
    env.engine.advance(p2)
    snap = snapshot(env.engine, env.store, _now(env))
    assert [p["id"] for p in snap["projects"]] == [p2, p1]
    top = snap["projects"][0]
    assert top["status"] == "awaiting_approval" and top["status_vi"] == "chờ duyệt"
    assert top["waiting"] == "chờ chọn ý tưởng (dùng --chon)"
    assert top["pending"] == {"step": "y_tuong", "kind": "gate"}
    assert top["request"] == "truyện hai" and top["mode"] == "step" and top["folder"]
    assert snap["projects"][1]["waiting"] is None and snap["projects"][1]["pending"] is None


def test_counts_events_and_settings(env):
    now = _now(env)
    ts = now.timestamp()
    env.store.save_worker_state(WorkerState("gemini1", [], None, 7, "x", ts))
    env.store.save_worker_state(WorkerState("chatgpt1", [], ts + 600, None))
    snap = snapshot(env.engine, env.store, now)
    assert snap["counts"] == {"dang_lam": 1, "ranh": 1, "het_han_muc": 1}
    assert snap["settings"] == {"default_mode": "step",
                                "schedule_enabled": env.company.schedule.enabled,
                                "music_enabled": True, "music_volume_db": -18.0,
                                "khoang_cach_dang_gio": 3.0}
    env.store.set_setting("default_mode", "auto")
    env.store.set_setting("schedule_enabled", "1")
    env.store.set_setting("music_enabled", "0")
    env.store.set_setting("music_volume_db", "-24.5")
    env.store.set_setting("khoang_cach_dang_gio", "6")
    s = snapshot(env.engine, env.store, now)["settings"]
    assert s == {"default_mode": "auto", "schedule_enabled": True, "music_enabled": False,
                 "music_volume_db": -24.5, "khoang_cach_dang_gio": 6.0}
    env.store.set_setting("schedule_enabled", "0")
    assert snapshot(env.engine, env.store, now)["settings"]["schedule_enabled"] is False
    for i in range(60):
        env.store.add_event("engine", f"m{i}")
    evs = snapshot(env.engine, env.store, now)["events"]
    assert len(evs) == 50 and evs[0]["message"] == "m59"
    assert set(evs[0]) == {"ts", "kind", "message", "worker_id"}
    assert len(evs[0]["ts"]) == 8


def test_others_lists_sibling_companies(env):
    sib = env.company.dir.parent / "cong_ty_khac"
    sib.mkdir()
    (sib / "company.yaml").write_text("id: x\n", encoding="utf-8")
    (env.company.dir.parent / "khong_phai_cong_ty").mkdir()
    c = snapshot(env.engine, env.store, _now(env))["company"]
    assert c["others"] == ["cong_ty_khac"]
    assert c["id"] == env.company.id and c["name"] == env.company.name


def test_leader_label_not_duplicated(cenv, capsys):  # noqa: F811
    run(cenv, "trang-thai")
    out = capsys.readouterr().out
    lead_lines = [l for l in out.splitlines() if "claude1" in l]
    assert len(lead_lines) == 1 and lead_lines[0].count("(trưởng nhóm)") == 1
    assert "Claude Code" in lead_lines[0]


def test_posts_loi_count_and_server_time(env):
    now = _now(env)
    snap = snapshot(env.engine, env.store, now)
    assert snap["posts_loi"] == 0
    assert snap["now"] == now.timestamp()
    from congty.posting import accounts as acc
    a = acc.upsert_account(env.store, "youtube", "C1", "Kênh")
    pid = env.engine.start("Truyện", "auto")
    with env.store._conn:
        for i, status in enumerate(("loi", "loi", "cho", "da_dang")):
            env.store._conn.execute(
                "INSERT INTO posts (project_id, account_id, platform, kind, file, scheduled_at,"
                " status, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (pid, a.id, "youtube", "short", f"video/phan_0{i}.mp4", 0, status, 0))
    assert snapshot(env.engine, env.store, now)["posts_loi"] == 2


def test_one_step_query_and_older_unfinished_project(env):
    pid = env.engine.start("Đang chờ", "step")
    env.engine.advance(pid)
    for i in range(65):
        other = env.store.create_project(env.company.id, f"Khác {i}", "auto", False)
        env.store.set_project(other, status="done")
    foreign = env.store.create_project("khac", "Riêng", "auto", False)
    statements = []
    env.store._conn.set_trace_callback(statements.append)
    snap = snapshot(env.engine, env.store, env.clock())
    assert snap["projects"][-1]["id"] == pid
    assert snap["projects"][-1]["stage"] == "y_tuong"
    assert all(p["id"] != foreign for p in snap["projects"])
    assert len(snap["projects"]) == 51
    assert len([q for q in statements if "FROM steps" in q]) == 1
    assert snap["office"]["projects"][0]["room"] == "y_tuong"
