"""Mô hình cấu hình và nạp file YAML cho công ty AI."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

# Các plugin công cụ hợp lệ (đăng ký thật ở congty.plugins).
KNOWN_PLUGINS = {"video"}


class ConfigError(Exception):
    """Lỗi cấu hình, thông điệp bằng tiếng Việt."""

    def __init__(self, message_vi: str):
        super().__init__(message_vi)
        self.message_vi = message_vi


class Worker(BaseModel):
    id: str
    kind: Literal["claude", "codex", "gemini"]
    label: str
    command: list[str]
    env: dict[str, str] = Field(default_factory=dict)
    limit_patterns: list[str] = Field(default_factory=list)
    reset_patterns: list[str] = Field(default_factory=list)
    runs_per_5h: int
    runs_per_week: int
    timeout_seconds: int = 900


class Department(BaseModel):
    id: str
    name: str
    prompt_file: str
    workers: list[str]
    output_file: str
    criteria: list[str] = Field(default_factory=list)


class Step(BaseModel):
    id: str
    type: Literal["ai", "tool"]
    department: str | None = None
    plugin: str | None = None
    approval_in_modes: list[Literal["step", "final", "auto"]] = Field(default_factory=list)


class Schedule(BaseModel):
    enabled: bool = False
    times: list[str] = Field(default_factory=list)  # "HH:MM"
    quiet_hours: list[str] = Field(default_factory=list)  # "HH:MM-HH:MM"
    final_review: bool = False


class VideoSettings(BaseModel):
    gameplay_dir: Path
    default_voice: str = "vi-VN-HoaiMyNeural"
    words_per_minute: int = 150


class Company(BaseModel):
    id: str
    name: str
    leader: str
    dir: Path
    departments: list[Department]
    pipeline: list[Step]
    max_returns: int = 2
    reserve_percent: int = 20
    schedule: Schedule = Field(default_factory=Schedule)
    video: VideoSettings


def _read_yaml(path: Path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"Không đọc được file cấu hình: {path}")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ConfigError(f"File cấu hình {path} sai cú pháp YAML: {e}")
    if not isinstance(data, dict):
        raise ConfigError(f"File cấu hình {path} phải là một bảng khóa-giá trị")
    return data


def _validate(model, data: dict, path: Path):
    try:
        return model.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"Cấu hình không hợp lệ trong {path}: {e}")


def load_workers(path: Path) -> dict[str, Worker]:
    path = Path(path)
    data = _read_yaml(path)
    items = data.get("workers")
    if not isinstance(items, list):
        raise ConfigError(f"File {path} thiếu danh sách 'workers'")
    workers: dict[str, Worker] = {}
    for item in items:
        w = _validate(Worker, item if isinstance(item, dict) else {}, path)
        if w.id in workers:
            raise ConfigError(f"Thợ '{w.id}' bị khai báo trùng trong {path}")
        workers[w.id] = w
    return workers


def load_company(company_dir: Path, workers_path: Path | None = None) -> Company:
    company_dir = Path(company_dir).resolve()
    if workers_path is None:
        workers_path = company_dir.parent.parent / "workers.yaml"
    workers = load_workers(workers_path)
    cfg_path = company_dir / "company.yaml"
    data = _read_yaml(cfg_path)
    data["dir"] = company_dir
    video = data.get("video")
    if isinstance(video, dict) and "gameplay_dir" in video:
        gp = Path(str(video["gameplay_dir"]))
        video["gameplay_dir"] = gp if gp.is_absolute() else company_dir / gp
    company = _validate(Company, data, cfg_path)

    if company.leader not in workers:
        raise ConfigError(f"Trưởng nhóm dùng thợ không tồn tại: '{company.leader}'")
    dept_ids = set()
    for dept in company.departments:
        dept_ids.add(dept.id)
        if not dept.workers:
            raise ConfigError(f"Phòng '{dept.id}' chưa có thợ nào")
        for wid in dept.workers:
            if wid not in workers:
                raise ConfigError(f"Phòng '{dept.id}' dùng thợ không tồn tại: '{wid}'")
        if not (company_dir / "prompts" / dept.prompt_file).is_file():
            raise ConfigError(
                f"Phòng '{dept.id}' thiếu file prompt: prompts/{dept.prompt_file}")
    if not (company_dir / "prompts" / "leader.md").is_file():
        raise ConfigError("Thiếu file prompt của trưởng nhóm: prompts/leader.md")
    for step in company.pipeline:
        if step.type == "ai" and step.department not in dept_ids:
            raise ConfigError(
                f"Bước '{step.id}' trỏ tới phòng không tồn tại: '{step.department}'")
        if step.type == "tool" and step.plugin not in KNOWN_PLUGINS:
            raise ConfigError(
                f"Bước '{step.id}' dùng plugin không tồn tại: '{step.plugin}'")
    return company
