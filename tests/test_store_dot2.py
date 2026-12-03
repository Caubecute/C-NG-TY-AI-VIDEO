import sqlite3

from congty.store import Store

OLD_SCHEMA = """
CREATE TABLE workers (
  worker_id TEXT PRIMARY KEY, runs TEXT NOT NULL DEFAULT '[]',
  blocked_until REAL, busy_project INTEGER);
"""


def test_migrates_old_db_adds_columns(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(str(db))
    c.executescript(OLD_SCHEMA)
    c.execute("INSERT INTO workers (worker_id, busy_project) VALUES ('y', 3)")
    c.commit()
    c.close()
    with Store(db) as s:
        assert s.worker_state("x").busy_label is None
        assert s.worker_state("y").busy_project == 3
        ws = s.worker_state("x")
        ws.busy_label, ws.busy_since = "Phòng Ý tưởng: abc", 12.5
        s.save_worker_state(ws)
        got = s.worker_state("x")
        assert (got.busy_label, got.busy_since) == ("Phòng Ý tưởng: abc", 12.5)
    with Store(db) as s:  # mở lại không lỗi
        assert s.worker_state("x").busy_label == "Phòng Ý tưởng: abc"


def test_settings_roundtrip_and_delete(tmp_path):
    with Store(tmp_path / "s.db") as s:
        assert s.get_setting("default_mode") is None
        assert s.get_setting("default_mode", "step") == "step"
        s.set_setting("default_mode", "auto")
        s.set_setting("default_mode", "final")
        assert s.get_setting("default_mode", "step") == "final"
        s.set_setting("default_mode", None)
        assert s.get_setting("default_mode") is None
