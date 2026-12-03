from datetime import datetime
from pathlib import Path

import pytest

from congty.config import Company, Department, Worker
from congty.leader import LeaderError, Verdict, build_review_prompt, review
from congty.runner import RunResult


def make_company(tmp_path: Path) -> tuple[Company, Department]:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "leader.md").write_text("LEADER_RULES", encoding="utf-8")
    dept = Department(id="y_tuong", name="Phòng Ý tưởng", prompt_file="y_tuong.md",
                      workers=["codex"], output_file="y_tuong.md",
                      criteria=["Hook mạnh", "Có twist"])
    content = Department(id="content", name="Phòng Content", prompt_file="content.md",
                         workers=["codex"], output_file="truyen.md", criteria=["Hay"])
    company = Company.model_validate({
        "id": "c", "name": "C", "leader": "claude", "dir": tmp_path,
        "departments": [dept.model_dump(), content.model_dump()], "pipeline": [],
        "schedule": {}, "video": {"gameplay_dir": tmp_path},
    })
    return company, dept


def worker() -> Worker:
    return Worker(id="claude", kind="claude", label="Claude", command=["claude"],
                  runs_per_5h=10, runs_per_week=100)


def ok(text: str) -> RunResult:
    return RunResult(True, text, None, None, 0.1)


class FakeRunner:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts: list[str] = []

    def __call__(self, w, prompt, workdir):
        self.prompts.append(prompt)
        return self.outputs.pop(0)


def test_prompt_contains_criteria_and_json_schema(tmp_path):
    company, dept = make_company(tmp_path)
    p = build_review_prompt(company, dept, "YÊU CẦU", "SẢN PHẨM", 2, ["sửa hook"])
    assert "LEADER_RULES" in p and "YÊU CẦU" in p and "SẢN PHẨM" in p
    assert "Phòng Ý tưởng" in p
    assert "- Hook mạnh" in p and "- Có twist" in p
    assert "verdict" in p and "chosen_index" in p and "title" in p
    assert "sửa hook" in p
    assert "1-based" in p or "bắt đầu từ 1" in p


def test_prompt_content_asks_title_not_index(tmp_path):
    company, _ = make_company(tmp_path)
    p = build_review_prompt(company, company.departments[1], "r", "o", 1, [])
    assert "tiêu đề" in p.lower()
    assert "bắt đầu từ 1" not in p


def test_parse_accept_in_fence():
    text = ('Xong:\n```json\n{"verdict":"accept","feedback":"tốt",'
            '"next_instructions":"viết tiếp","chosen_index":"2","title":"T"}\n```')
    r = FakeRunner([ok(text)])
    v = review(r, worker(), "p", Path("."))
    assert v == Verdict("accept", "tốt", "viết tiếp", 2, "T")


def test_missing_fields_default():
    v = review(FakeRunner([ok('{"verdict":"return"}')]), worker(), "p", Path("."))
    assert v == Verdict("return", "", "", None, None)


def test_garbage_then_valid_retries_once():
    r = FakeRunner([ok("ừm"), ok('{"verdict":"return","feedback":"x"}')])
    v = review(r, worker(), "p", Path("."))
    assert isinstance(v, Verdict) and v.verdict == "return"
    assert len(r.prompts) == 2
    assert r.prompts[1].endswith("Chỉ trả về JSON hợp lệ.")


def test_bad_verdict_value_retries():
    r = FakeRunner([ok('{"verdict":"approve"}'), ok('{"verdict":"accept"}')])
    v = review(r, worker(), "p", Path("."))
    assert v.verdict == "accept" and len(r.prompts) == 2


def test_garbage_twice_raises():
    r = FakeRunner([ok("ừm"), ok("vẫn rác")])
    with pytest.raises(LeaderError) as e:
        review(r, worker(), "p", Path("."))
    assert e.value.raw == "vẫn rác"


def test_limit_passthrough():
    res = RunResult(False, "", datetime(2026, 1, 1, 5, 0), "hết hạn mức", 0.1)
    assert review(FakeRunner([res]), worker(), "p", Path(".")) is res


def test_failure_on_retry_passthrough():
    res = RunResult(False, "", None, "exit 1", 0.1)
    assert review(FakeRunner([ok("rác"), res]), worker(), "p", Path(".")) is res
