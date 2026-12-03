import pytest


@pytest.fixture(autouse=True)
def _no_real_secrets(tmp_path_factory, monkeypatch):
    """Không test nào được ghi vào %APPDATA% / ~/.config thật."""
    p = tmp_path_factory.mktemp("secrets_default") / "secrets.json"
    try:
        import congty.secrets_store as ss
    except ImportError:
        return
    monkeypatch.setattr(ss, "default_path", lambda: p)
