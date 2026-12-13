"""SQLite store: projects, steps, events, worker state."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field, fields
from pathlib import Path

from .util import now


@dataclass
class Project:
    id: int
    company_id: str
    request: str
    mode: str
    scheduled: bool
    status: str = "running"
    folder: str | None = None
    title: str | None = None
    replacements_used: int = 0
    error: str | None = None


@dataclass
class Event:
    id: int
    ts: float
    kind: str
    message: str
    pid: int | None = None
    worker_id: str | None = None


@dataclass
class WorkerState:
    worker_id: str
    runs: list[float] = field(default_factory=list)
    blocked_until: float | None = None
    busy_project: int | None = None
    busy_label: str | None = None
    busy_since: float | None = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id TEXT NOT NULL, request TEXT NOT NULL, mode TEXT NOT NULL,
  scheduled INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'running',
  folder TEXT, title TEXT, replacements_used INTEGER NOT NULL DEFAULT 0, error TEXT,
  created_ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pid INTEGER NOT NULL, step_id TEXT NOT NULL, status TEXT NOT NULL,
  attempt INTEGER NOT NULL, worker_id TEXT, output_path TEXT, feedback TEXT, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL, pid INTEGER, worker_id TEXT);
CREATE TABLE IF NOT EXISTS workers (
  worker_id TEXT PRIMARY KEY, runs TEXT NOT NULL DEFAULT '[]',
  blocked_until REAL, busy_project INTEGER, busy_label TEXT, busy_since REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, remote_id TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '', auto_post INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ok', token_expires_at REAL, created_at REAL NOT NULL,
  UNIQUE(platform, remote_id));
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL, platform TEXT NOT NULL, kind TEXT NOT NULL,
  file TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
  scheduled_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'cho',
  attempts INTEGER NOT NULL DEFAULT 0, next_try_at REAL, remote_id TEXT, url TEXT, error TEXT,
  created_at REAL NOT NULL, posted_at REAL,
  UNIQUE(project_id, account_id, file));
CREATE INDEX IF NOT EXISTS projects_company ON projects(company_id, id);
CREATE INDEX IF NOT EXISTS projects_status ON projects(company_id, status, id);
CREATE INDEX IF NOT EXISTS steps_latest ON steps(pid, step_id, id);
CREATE INDEX IF NOT EXISTS events_kind ON events(kind, id);
CREATE INDEX IF NOT EXISTS posts_queue ON posts(account_id, status, scheduled_at);
CREATE INDEX IF NOT EXISTS posts_status ON posts(status, scheduled_at);
"""

_PROJECT_COLS = [f.name for f in fields(Project)]
_SETTABLE = set(_PROJECT_COLS) - {"id"}


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=30)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(workers)")}
        for col, typ in (("busy_label", "TEXT"), ("busy_since", "REAL")):
            if col not in cols:
                self._conn.execute(f"ALTER TABLE workers ADD COLUMN {col} {typ}")
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(posts)")}
        if "posted_at" not in cols:  # giờ đăng thật (giãn cách tính từ đây)
            self._conn.execute("ALTER TABLE posts ADD COLUMN posted_at REAL")
        # Chỉ tạo sau khi nâng cấp CSDL cũ có thêm cột posted_at.
        self._conn.execute("CREATE INDEX IF NOT EXISTS posts_last ON posts(account_id, posted_at)")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # projects
    @staticmethod
    def _project(row: sqlite3.Row) -> Project:
        d = {c: row[c] for c in _PROJECT_COLS}
        d["scheduled"] = bool(d["scheduled"])
        return Project(**d)

    def create_project(self, company_id: str, request: str, mode: str, scheduled: bool) -> int:
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO projects (company_id, request, mode, scheduled, created_ts) VALUES (?,?,?,?,?)",
                (company_id, request, mode, int(scheduled), now()),
            )
        return int(cur.lastrowid)

    def enqueue_projects(self, company_id: str, entries: list[tuple[str, Path]],
                         mode: str, scheduled: bool) -> list[int]:
        """Công bố cả lô cùng lúc, sau khi mọi thư mục đã sẵn sàng."""
        ids = []
        with self._conn:
            for request, folder in entries:
                cur = self._conn.execute(
                    "INSERT INTO projects (company_id, request, folder, mode, scheduled, created_ts)"
                    " VALUES (?,?,?,?,?,?)",
                    (company_id, request, str(folder), mode, int(scheduled), now()))
                ids.append(int(cur.lastrowid))
        return ids

    def get_project(self, pid: int) -> Project:
        row = self._conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise KeyError(f"Không tìm thấy dự án {pid}")
        return self._project(row)

    def set_project(self, pid: int, **fields_: object) -> None:
        bad = set(fields_) - _SETTABLE
        if bad:
            raise ValueError(f"Trường dự án không hợp lệ: {sorted(bad)}")
        if not fields_:
            return
        vals = [int(v) if k == "scheduled" else v for k, v in fields_.items()]
        sets = ", ".join(f"{k}=?" for k in fields_)
        with self._conn:
            self._conn.execute(f"UPDATE projects SET {sets} WHERE id=?", (*vals, pid))

    def list_projects(self, status: str | None = None) -> list[Project]:
        if status is None:
            rows = self._conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM projects WHERE status=? ORDER BY id", (status,)).fetchall()
        return [self._project(r) for r in rows]

    def company_projects(self, company_id: str, statuses: tuple[str, ...] = (),
                         latest: int | None = None) -> list[Project]:
        sql = "SELECT * FROM projects WHERE company_id=?"
        params: list[str | int] = [company_id, *statuses]
        if statuses:
            sql += " AND status IN (" + ",".join("?" for _ in statuses) + ")"
        if latest is None:
            sql += " ORDER BY id"
        else:
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(latest)
        return [self._project(r) for r in self._conn.execute(sql, params)]

    def step_states(self, pids: list[int]) -> dict[int, dict[str, str]]:
        """Đọc bước mới nhất của từng dự án trong một lượt cho cả hai giao diện."""
        states = {pid: {} for pid in pids}
        if pids:
            marks = ",".join("?" for _ in pids)
            rows = self._conn.execute(
                "SELECT pid, step_id, status FROM steps WHERE id IN ("
                f"SELECT MAX(id) FROM steps WHERE pid IN ({marks}) GROUP BY pid, step_id)", pids)
            for row in rows:
                states[row["pid"]][row["step_id"]] = row["status"]
        return states

    # steps
    def record_step(self, pid: int, step_id: str, status: str, attempt: int, worker_id: str | None,
                    output_path: str | None, feedback: str | None) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO steps (pid, step_id, status, attempt, worker_id, output_path, feedback, ts)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (pid, step_id, status, attempt, worker_id, output_path, feedback, now()),
            )

    def step_status(self, pid: int, step_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT status FROM steps WHERE pid=? AND step_id=? ORDER BY id DESC LIMIT 1", (pid, step_id)
        ).fetchone()
        return row["status"] if row else None

    # events
    def add_event(self, kind: str, message: str, pid: int | None = None, worker_id: str | None = None) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO events (ts, kind, message, pid, worker_id) VALUES (?,?,?,?,?)",
                (now(), kind, message, pid, worker_id),
            )

    def events(self, limit: int = 50) -> list[Event]:
        rows = self._conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Event(r["id"], r["ts"], r["kind"], r["message"], r["pid"], r["worker_id"]) for r in rows]

    def last_event(self, kind: str) -> Event | None:
        r = self._conn.execute("SELECT * FROM events WHERE kind=? ORDER BY id DESC LIMIT 1",
                               (kind,)).fetchone()
        if r is None:
            return None
        return Event(r["id"], r["ts"], r["kind"], r["message"], r["pid"], r["worker_id"])

    # workers
    def worker_state(self, worker_id: str) -> WorkerState:
        row = self._conn.execute("SELECT * FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        if row is None:
            return WorkerState(worker_id, [], None, None)
        return WorkerState(worker_id, json.loads(row["runs"]), row["blocked_until"], row["busy_project"],
                           row["busy_label"], row["busy_since"])

    def save_worker_state(self, ws: WorkerState) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO workers (worker_id, runs, blocked_until, busy_project, busy_label, busy_since)"
                " VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(worker_id) DO UPDATE SET runs=excluded.runs,"
                " blocked_until=excluded.blocked_until, busy_project=excluded.busy_project,"
                " busy_label=excluded.busy_label, busy_since=excluded.busy_since",
                (ws.worker_id, json.dumps(ws.runs), ws.blocked_until, ws.busy_project,
                 ws.busy_label, ws.busy_since),
            )

    # settings
    def set_production_plan(self, value: str | None) -> None:
        # Mốc nền đi cùng lịch mới, không tự tạo việc cho các giờ đã qua.
        with self._conn:
            if value is None:
                self._conn.execute("DELETE FROM settings WHERE key='production_plan'")
            else:
                self._conn.execute("INSERT OR REPLACE INTO settings VALUES ('production_plan', ?)",
                                   (value,))
            self._conn.execute("INSERT INTO events(ts,kind,message) VALUES (?, 'schedule', ?)",
                               (now(), "Cập nhật lịch sản xuất" if value else "Dùng lịch company.yaml"))

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def all_settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in
                self._conn.execute("SELECT key, value FROM settings")}

    def set_setting(self, key: str, value: str | None) -> None:
        with self._conn:
            if value is None:
                self._conn.execute("DELETE FROM settings WHERE key=?", (key,))
            else:
                self._conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?,?)"
                    " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
