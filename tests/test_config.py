from pathlib import Path

import pytest
import yaml

from congty.config import ConfigError, load_company, load_workers

ROOT = Path(__file__).resolve().parent.parent


def test_load_real_video_company():
    company = load_company(ROOT / "companies" / "video_ai")
    assert {d.id for d in company.departments} == {
        "y_tuong", "content", "tao_noi_dung", "dao_dien"}
    assert [s.id for s in company.pipeline] == [
        "y_tuong", "content", "tao_noi_dung", "dao_dien", "video"]
    assert company.max_returns == 2
    assert company.reserve_percent == 20
    assert company.video.default_voice == "vi-VN-HoaiMyNeural"
    assert company.dir.is_absolute()
    assert company.video.gameplay_dir == company.dir / "gameplay"
    assert company.video.gameplay_dir.is_dir()


def test_load_workers():
    workers = load_workers(ROOT / "workers.yaml")
    assert set(workers) == {"claude1", "gemini1"}  # không còn ChatGPT
    assert workers["claude1"].kind == "claude"
    assert workers["gemini1"].kind == "gemini"


def test_claude_is_the_brain_gemini_directs_video():
    company = load_company(ROOT / "companies" / "video_ai")
    by = {d.id: d.workers for d in company.departments}
    assert company.leader == "claude1"
    assert by["y_tuong"] == by["content"] == by["tao_noi_dung"] == ["claude1"]
    assert by["dao_dien"] == ["gemini1", "claude1"]


def _make_company(tmp_path, dept_workers=("claude1",), prompt="p.md", pipeline=None):
    d = tmp_path / "co"
    (d / "prompts").mkdir(parents=True)
    (d / "prompts" / "p.md").write_text("x", encoding="utf-8")
    (d / "prompts" / "leader.md").write_text("x", encoding="utf-8")
    cfg = {
        "id": "co", "name": "Co", "leader": "claude1",
        "departments": [{"id": "a", "name": "A", "prompt_file": prompt,
                         "workers": list(dept_workers), "output_file": "a.md",
                         "criteria": ["c"]}],
        "pipeline": pipeline or [{"id": "a", "type": "ai", "department": "a"}],
        "schedule": {}, "video": {"gameplay_dir": "gameplay"},
    }
    (d / "company.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return d


def test_minimal_company_ok(tmp_path):
    d = _make_company(tmp_path)
    c = load_company(d, Path(__file__).resolve().parent.parent / "workers.yaml")
    assert c.dir == d.resolve()


def test_unknown_worker_rejected(tmp_path):
    d = _make_company(tmp_path, dept_workers=("chatgpt9",))
    with pytest.raises(ConfigError) as e:
        load_company(d, ROOT / "workers.yaml")
    assert "chatgpt9" in str(e.value)


def test_missing_prompt_rejected(tmp_path):
    d = _make_company(tmp_path, prompt="khong_co.md")
    with pytest.raises(ConfigError) as e:
        load_company(d, ROOT / "workers.yaml")
    assert "khong_co.md" in str(e.value)


def test_unknown_step_department_rejected(tmp_path):
    d = _make_company(tmp_path, pipeline=[{"id": "x", "type": "ai", "department": "zzz"}])
    with pytest.raises(ConfigError) as e:
        load_company(d, ROOT / "workers.yaml")
    assert "zzz" in str(e.value)


def test_unknown_plugin_rejected(tmp_path):
    d = _make_company(tmp_path, pipeline=[{"id": "x", "type": "tool", "plugin": "nope"}])
    with pytest.raises(ConfigError) as e:
        load_company(d, ROOT / "workers.yaml")
    assert "nope" in str(e.value)
