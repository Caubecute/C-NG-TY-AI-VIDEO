from pathlib import Path

import pytest

from congty import plugins
from congty.config import ConfigError
from congty.plugins import ToolContext, ToolResult


class Dummy:
    def __init__(self, name="dummy"):
        self.name = name

    def run(self, ctx: ToolContext) -> ToolResult:
        return ToolResult(ok=True, files=[Path("a")], error=None)


@pytest.fixture(autouse=True)
def _clean():
    plugins.clear_registry()
    yield
    plugins.clear_registry()


def test_register_get_roundtrip():
    p = Dummy()
    plugins.register(p)
    assert plugins.get_plugin("dummy") is p


def test_unknown_raises_config_error():
    with pytest.raises(ConfigError) as e:
        plugins.get_plugin("nope")
    assert "nope" in e.value.message_vi


def test_duplicate_replaces():
    a, b = Dummy(), Dummy()
    plugins.register(a)
    plugins.register(b)
    assert plugins.get_plugin("dummy") is b


def test_load_builtin_idempotent(monkeypatch):
    monkeypatch.setattr(plugins, "_BUILTIN_FACTORIES", [lambda: Dummy("x")])
    plugins.load_builtin_plugins()
    plugins.load_builtin_plugins()
    assert plugins.get_plugin("x").name == "x"
