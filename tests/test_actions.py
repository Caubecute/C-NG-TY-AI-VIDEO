import threading

import pytest

from congty.actions import Actions, ActionError
from test_engine import env  # noqa: F401


def _err(fn, *a, **k) -> ActionError:
    with pytest.raises(ActionError) as ei:
        fn(*a, **k)
    return ei.value


def test_giao_validates_and_creates(env):
    act = Actions(env.engine, env.store)
    for bad in ("", "   \n"):
        e = _err(act.giao, bad, "step")
        assert e.status == 400 and "Yêu cầu không được để trống" in str(e)
    e = _err(act.giao, "x", "bậy")
    assert e.status == 400
    r = act.giao("  truyện mới ", "final")
    p = env.store.get_project(r["pid"])
    assert p.request == "truyện mới" and p.mode == "final" and p.status == "running"


def test_giao_uses_default_mode_setting(env):
    act = Actions(env.engine, env.store)
    assert env.store.get_project(act.giao("a", None)["pid"]).mode == "step"
    env.store.set_setting("default_mode", "auto")
    assert env.store.get_project(act.giao("b", None)["pid"]).mode == "auto"


def test_actions_set_wake(env):
    wake = threading.Event()
    act = Actions(env.engine, env.store, wake)
    pid = act.giao("a", "step")["pid"]
    assert wake.is_set()
    wake.clear()
    act.cai_dat(default_mode="auto")
    assert wake.is_set()
    wake.clear()
    act.bo(pid)
    assert wake.is_set()


def test_duyet_errors_and_double_approve_is_409(env):
    act = Actions(env.engine, env.store)
    assert _err(act.duyet, 999).status == 404
    pid = act.giao("a", "step")["pid"]
    e = _err(act.duyet, pid)
    assert e.status == 409 and f"Dự án #{pid} không ở trạng thái chờ duyệt" in str(e)
    env.engine.advance(pid)
    e = _err(act.duyet, pid, 99)
    assert e.status == 400 and "99" in str(e)
    assert act.duyet(pid, 1) == {"ok": True}
    assert _err(act.duyet, pid, 1).status == 409


def test_bo_and_thu_lai(env):
    act = Actions(env.engine, env.store)
    assert _err(act.bo, 999).status == 404
    assert _err(act.thu_lai, 999).status == 404
    pid = act.giao("a", "step")["pid"]
    e = _err(act.thu_lai, pid)
    assert e.status == 409
    env.store.set_project(pid, status="error", error="hỏng")
    assert act.thu_lai(pid) == {"ok": True}
    assert env.store.get_project(pid).status == "running"
    assert act.bo(pid) == {"ok": True}
    assert env.store.get_project(pid).status == "dropped"
    assert _err(act.bo, pid).status == 409
    env.store.set_project(pid, status="done")
    assert _err(act.bo, pid).status == 409


def test_actions_never_advance(env, monkeypatch):
    calls = []
    monkeypatch.setattr(env.engine, "advance", lambda pid: calls.append(("advance", pid)))
    monkeypatch.setattr(env.engine, "resume_all", lambda: calls.append(("resume_all",)))
    act = Actions(env.engine, env.store)
    pid = act.giao("a", "step")["pid"]

    env.store.set_project(pid, status="error")
    act.thu_lai(pid)
    env.store.set_project(pid, status="awaiting_approval")
    try:
        act.duyet(pid)
    except ActionError:
        pass
    act.cai_dat(default_mode="auto", schedule_enabled=True)
    act.chi_tiet(pid)
    act.bo(pid)
    assert calls == []


def test_enabling_schedule_writes_baseline_and_no_catch_up(env):
    from datetime import datetime
    from congty.scheduler import due_runs, _last_run
    env.company.schedule.enabled = False
    env.company.schedule.times = ["00:00"]
    act = Actions(env.engine, env.store)
    assert env.store.last_event("schedule") is None
    act.cai_dat(schedule_enabled=True)
    assert env.store.last_event("schedule") is not None
    n = len([e for e in env.store.events(50) if e.kind == "schedule"])
    act.cai_dat(schedule_enabled=True)  # đã bật: không thêm mốc
    assert len([e for e in env.store.events(50) if e.kind == "schedule"]) == n
    last = _last_run(env.store)
    assert due_runs(env.company.schedule.model_copy(update={"enabled": True}), last,
                    datetime.fromtimestamp(last.timestamp() + 5)) == 0


def test_cai_dat(env):
    act = Actions(env.engine, env.store)
    s = act.cai_dat(default_mode="final", schedule_enabled=True)
    assert s["default_mode"] == "final" and s["schedule_enabled"] is True
    s = act.cai_dat(schedule_enabled=False)
    assert s["default_mode"] == "final" and s["schedule_enabled"] is False
    assert env.store.get_setting("schedule_enabled") == "0"
    assert _err(act.cai_dat, default_mode="lung tung").status == 400


def test_chi_tiet_lists_ideas_story_parts_videos(env):
    act = Actions(env.engine, env.store)
    assert _err(act.chi_tiet, 999).status == 404
    pid = act.giao("a", "step")["pid"]
    folder = env.engine  # placeholder to keep name unused
    from pathlib import Path
    folder = Path(env.store.get_project(pid).folder)
    (folder / "y_tuong.md").write_text("1. Một\n2. Hai\n", encoding="utf-8")
    (folder / "truyen.md").write_text("# Truyện\nnội dung", encoding="utf-8")
    (folder / "dang_bai.md").write_text("## Đăng bài\nhello\n", encoding="utf-8")
    (folder / "kich_ban").mkdir()
    (folder / "kich_ban" / "phan_01.md").write_text("cảnh 1\n", encoding="utf-8")
    (folder / "video").mkdir()
    (folder / "video" / "a.mp4").write_bytes(b"x")
    d = act.chi_tiet(pid)
    assert d["project"]["id"] == pid and d["project"]["request"] == "a"
    assert d["ideas"] == ["1. Một", "2. Hai"]
    assert d["story"].startswith("# Truyện")
    assert d["parts"] == ["cảnh 1"]
    assert d["dang_bai"].startswith("## Đăng bài")
    assert d["videos"] == ["video/a.mp4"]
    assert "kich_ban/phan_01.md" in d["files"] and d["files"] == sorted(d["files"])
    assert all("\\" not in f and not f.startswith("/") for f in d["files"])


def test_chi_tiet_missing_folder(env, tmp_path):
    act = Actions(env.engine, env.store)
    pid = act.giao("a", "step")["pid"]
    env.store.set_project(pid, folder=str(tmp_path / "khong_co"))
    d = act.chi_tiet(pid)
    assert (d["files"], d["ideas"], d["parts"], d["videos"]) == ([], [], [], [])
    assert d["story"] is None and d["dang_bai"] is None
    env.store.set_project(pid, folder=None)
    assert act.chi_tiet(pid)["files"] == []


def test_bo_error_project_directly(env):
    act = Actions(env.engine, env.store)
    pid = act.giao("a", "step")["pid"]
    env.store.set_project(pid, status="error", error="hỏng")
    assert act.bo(pid) == {"ok": True}
    assert env.store.get_project(pid).status == "dropped"


def test_cai_dat_music_and_spacing_defaults(env):
    act = Actions(env.engine, env.store)
    s = act.cai_dat()
    assert s["music_enabled"] is True
    assert s["music_volume_db"] == -18.0
    assert s["khoang_cach_dang_gio"] == 3.0


def test_cai_dat_music_and_spacing_saved_as_strings(env):
    act = Actions(env.engine, env.store)
    s = act.cai_dat(music_enabled=False, music_volume_db=-25, khoang_cach_dang_gio=4.5)
    assert s["music_enabled"] is False
    assert s["music_volume_db"] == -25.0 and isinstance(s["music_volume_db"], float)
    assert s["khoang_cach_dang_gio"] == 4.5
    assert env.store.get_setting("music_enabled") == "0"
    assert float(env.store.get_setting("music_volume_db")) == -25.0
    assert float(env.store.get_setting("khoang_cach_dang_gio")) == 4.5
    act.cai_dat(music_enabled=True, music_volume_db=0, khoang_cach_dang_gio=0)
    assert env.store.get_setting("music_enabled") == "1"
    assert act.cai_dat(music_volume_db=-40)["music_volume_db"] == -40.0
    assert act.cai_dat(khoang_cach_dang_gio=48)["khoang_cach_dang_gio"] == 48.0


@pytest.mark.parametrize("bad", [-40.5, 0.1, 5, float("nan"), float("inf")])
def test_cai_dat_volume_out_of_range(env, bad):
    act = Actions(env.engine, env.store)
    e = _err(act.cai_dat, music_volume_db=bad)
    assert e.status == 400 and str(e) == "Âm lượng nhạc phải từ -40 đến 0 dB"
    assert env.store.get_setting("music_volume_db") is None


@pytest.mark.parametrize("bad", [-1, 48.5, float("nan")])
def test_cai_dat_spacing_out_of_range(env, bad):
    act = Actions(env.engine, env.store)
    e = _err(act.cai_dat, khoang_cach_dang_gio=bad)
    assert e.status == 400 and "0 đến 48" in str(e)
    assert env.store.get_setting("khoang_cach_dang_gio") is None


def test_cai_dat_invalid_value_saves_nothing(env):
    act = Actions(env.engine, env.store)
    _err(act.cai_dat, default_mode="final", music_enabled=False, music_volume_db=3)
    assert env.store.get_setting("default_mode") is None
    assert env.store.get_setting("music_enabled") is None


def test_snapshot_settings_tolerates_bad_stored_values(env):
    from congty.snapshot import snapshot
    env.store.set_setting("music_volume_db", "ồn")
    env.store.set_setting("khoang_cach_dang_gio", "")
    env.store.set_setting("music_enabled", "0")
    st = snapshot(env.engine, env.store, env.clock())["settings"]
    assert st["music_enabled"] is False
    assert st["music_volume_db"] == -18.0 and st["khoang_cach_dang_gio"] == 3.0
