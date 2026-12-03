import json
import os
import stat
import sys
from pathlib import Path

import pytest

import congty
from congty import secrets_store
from congty.secrets_store import SecretsStore


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX")
def test_secrets_roundtrip_and_mode_600(tmp_path):
    s = SecretsStore(tmp_path / "d" / "secrets.json")
    assert s.get("a") is None
    s.set("a", {"x": "1"})
    s.set("b", {"y": "ü"})
    assert s.get("a") == {"x": "1"} and s.get("b") == {"y": "ü"}
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600
    assert not list(s.path.parent.glob("*.tmp"))
    s.delete("a")
    s.delete("không-có")
    assert SecretsStore(s.path).get("a") is None and SecretsStore(s.path).get("b") == {"y": "ü"}


def test_secrets_dpapi_path_used_on_win32(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []

    def prot(b):
        calls.append("p")
        return b"ENC" + bytes(x ^ 0x5A for x in b)

    def unprot(b):
        calls.append("u")
        assert b.startswith(b"ENC")
        return bytes(x ^ 0x5A for x in b[3:])

    s = SecretsStore(tmp_path / "secrets.json", protect=prot, unprotect=unprot)
    s.set("app:youtube", {"client_secret": "SUPERSECRET"})
    raw = s.path.read_bytes()
    assert b"SUPERSECRET" not in raw and raw.startswith(b"ENC")
    assert s.get("app:youtube") == {"client_secret": "SUPERSECRET"}
    assert "p" in calls and "u" in calls


def test_secrets_refuses_repo_path():
    root = Path(congty.__file__).resolve().parent
    while not (root / "pyproject.toml").is_file():
        root = root.parent
    with pytest.raises(ValueError):
        SecretsStore(root / "secrets.json")
    with pytest.raises(ValueError):
        SecretsStore(root / "sub" / ".." / "x" / "secrets.json")


def test_default_path_per_platform(monkeypatch, tmp_path):
    monkeypatch.undo()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert secrets_store.default_path() == tmp_path / "congty" / "secrets.json"
    monkeypatch.setattr(sys, "platform", "linux")
    assert secrets_store.default_path() == Path.home() / ".config" / "congty" / "secrets.json"
