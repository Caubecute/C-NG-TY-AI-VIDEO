import sys

from congty import notify
from congty.store import Store


def test_log_writes_event_and_file(tmp_path):
    with Store(tmp_path / "db.sqlite") as st:
        folder = tmp_path / "p"
        folder.mkdir()
        notify.log(st, "info", "một", pid=1, project_folder=folder)
        notify.log(st, "info", "hai", pid=1, project_folder=folder)
        lines = (folder / "nhat_ky.txt").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        assert lines[0].endswith("] một") and lines[0].startswith("[")
        assert len(lines[0].split("]")[0]) == 9  # [HH:MM:SS
        assert [e.message for e in st.events()] == ["hai", "một"]


def test_log_toast_only_when_asked(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "show_toast", lambda title, message: calls.append((title, message)))
    with Store(tmp_path / "db.sqlite") as st:
        notify.log(st, "info", "a")
        notify.log(st, "warn", "b", toast=True)
    assert calls == [("Công ty AI", "b")]


def test_show_toast_never_raises(monkeypatch):
    notify.show_toast("t", "m")  # no-op off Windows
    monkeypatch.setattr(sys, "platform", "win32")

    def boom(*a, **k):
        raise OSError("x")

    monkeypatch.setattr(notify.subprocess, "run", boom)
    notify.show_toast("t", "m")
