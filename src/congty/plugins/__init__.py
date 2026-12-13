"""Tool plugin interface and registry (non-AI pipeline steps)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from congty.config import Company, ConfigError


@dataclass
class ToolContext:
    company: Company
    project_folder: Path
    log: Callable[[str], None]
    settings: dict[str, str] = field(default_factory=dict)
    video_edit: dict = field(default_factory=dict)


@dataclass
class ToolResult:
    ok: bool
    files: list[Path] = field(default_factory=list)
    error: str | None = None


class ToolPlugin(Protocol):
    name: str

    def run(self, ctx: ToolContext) -> ToolResult: ...


_REGISTRY: dict[str, ToolPlugin] = {}
# Factories for built-in plugins.


def _video_factory() -> ToolPlugin:
    from congty.plugins.video.plugin import VideoPlugin  # lazy: avoid circular import

    return VideoPlugin()


_BUILTIN_FACTORIES: list[Callable[[], ToolPlugin]] = [_video_factory]


def register(plugin: ToolPlugin) -> None:
    _REGISTRY[plugin.name] = plugin


def get_plugin(name: str) -> ToolPlugin:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ConfigError(f"Không tìm thấy plugin công cụ '{name}'") from None


def load_builtin_plugins() -> None:
    for factory in _BUILTIN_FACTORIES:
        plugin = factory()
        if _REGISTRY.get(plugin.name) is None:
            register(plugin)


def check_environment(company: Company) -> list[str]:
    """Gọi `check(company)` của các plugin dùng trong quy trình (nếu có). Rỗng nghĩa là sẵn sàng."""
    problems: list[str] = []
    for step in company.pipeline:
        if step.type != "tool" or not step.plugin:
            continue
        check = getattr(get_plugin(step.plugin), "check", None)
        if check is not None:
            problems.extend(check(company))
    return problems


def clear_registry() -> None:
    _REGISTRY.clear()
