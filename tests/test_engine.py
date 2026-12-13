import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from congty import notify
from congty.config import load_company, load_workers
from congty.engine import Engine
from congty.plugins import ToolResult, clear_registry, register
from congty.runner import RunResult
from congty.store import Store

ROOT = Path(__file__).resolve().parents[1]
COMPANY_SRC = ROOT / "companies" / "video_ai"
# Test lõi dùng cấu hình 3 AI cũ để kiểm tra chuyển việc giữa nhiều thợ (cấu hình thật chỉ còn Claude + Gemini).
FIXTURES = Path(__file__).resolve().parent / "fixtures"
WORKERS_YAML = FIXTURES / "workers_3_ai.yaml"
COMPANY_YAML = FIXTURES / "company_3_ai.yaml"

IDEAS = """1. **Ngôi nhà bỏ hoang**
   - Tóm tắt: Một ngôi nhà không ai dám vào.
   - Lý do hút: bí ẩn.
2. **Chiếc gương cổ**
   - Tóm tắt: Gương phản chiếu người đã chết.
   - Lý do hút: rùng rợn.
3. **Cây đa đầu làng**
   - Tóm tắt: Tiếng khóc dưới gốc đa mỗi đêm rằm.
   - Lý do hút: dân gian.
4. **Con đò cuối cùng**
   - Tóm tắt: Chuyến đò lúc nửa đêm.
   - Lý do hút: hồi hộp.
5. **Tiếng gõ cửa**
   - Tóm tắt: Ai gõ cửa lúc ba giờ sáng.
   - Lý do hút: căng thẳng.
"""

STORY = "# Ngôi nhà số 13\n\nNgày xưa có một ngôi nhà... (truyện dài)"
SCRIPT = ("## Phần 1\nLời đọc phần một.\n\n## Phần 2\nLời đọc phần hai.\n\n"
          "## Đăng bài\n- Tiêu đề YouTube: Ngôi nhà số 13\n- Hashtag: #truyenma\n")
DIRECTION = '{"voice": "vi-VN-HoaiMyNeural", "rate": "+0%", "mood": "rùng rợn"}'

DEFAULT_OUTPUTS = {"y_tuong": IDEAS, "content": STORY, "tao_noi_dung": SCRIPT,
                   "dao_dien": DIRECTION}
DEPT_NAMES = {"Phòng Ý tưởng": "y_tuong", "Phòng Content": "content",
              "Phòng Tạo nội dung": "tao_noi_dung", "Phòng Đạo diễn": "dao_dien"}


def ok(text: str) -> RunResult:
    return RunResult(True, text, None, None, 0.1)


class FakeRunner:
    """Thợ giả: phân biệt phòng ban qua dấu [[DEPT:x]] trong prompt phòng ban."""

    def __init__(self, title: str = "Ngôi nhà số 13: Lời nguyền!"):
        self.calls: list[tuple[str, str, str]] = []  # (worker_id, dept_id|"leader:<dept>", prompt)
        self.outputs: dict[str, list[str]] = {}
        self.verdicts: dict[str, list] = {}
        self.overrides: dict[tuple[str, str], list[RunResult]] = {}
        self.title = title

    def _dept_of(self, prompt: str) -> str:
        for d in DEFAULT_OUTPUTS:
            if f"[[DEPT:{d}]]" in prompt:
                return d
        for name, d in DEPT_NAMES.items():
            if f"# Phòng ban đang nộp\n{name}" in prompt:
                return "leader:" + d
        raise AssertionError("không nhận ra prompt")

    def __call__(self, worker, prompt, workdir):
        assert Path(workdir).is_dir()
        dept = self._dept_of(prompt)
        self.calls.append((worker.id, dept, prompt))
        q = self.overrides.get((worker.id, dept))
        if q:
            return q.pop(0)
        if dept.startswith("leader:"):
            d = dept.split(":", 1)[1]
            q = self.verdicts.get(d)
            if q:
                v = q.pop(0)
                if isinstance(v, str):
                    return ok(v)
                return ok(_json(v))
            v = {"verdict": "accept", "feedback": "tốt", "next_instructions": f"HD_SAU_{d}",
                 "chosen_index": 1 if d == "y_tuong" else None,
                 "title": self.title if d == "content" else None}
            return ok(_json(v))
        q = self.outputs.get(dept)
        if q:
            return ok(q.pop(0))
        return ok(DEFAULT_OUTPUTS[dept])

    def dept_prompts(self, dept: str) -> list[str]:
        return [p for _, d, p in self.calls if d == dept]

    def dept_workers(self, dept: str) -> list[str]:
        return [w for w, d, _ in self.calls if d == dept]


def _json(v: dict) -> str:
    import json
    return json.dumps(v, ensure_ascii=False)


def ret(feedback: str) -> dict:
    return {"verdict": "return", "feedback": feedback, "next_instructions": "sửa đi",
            "chosen_index": None, "title": None}


class StubVideo:
    name = "video"
    done_message = "Video xong"

    def __init__(self):
        self.runs = 0
        self.fail: str | None = None
        self.notes: dict[str, str] = {}
        self.seen_settings: dict[str, str] | None = None

    def prompt_notes(self, company, dept_id):
        return self.notes.get(dept_id)

    def run(self, ctx):
        self.runs += 1
        self.seen_settings = dict(ctx.settings)
        if self.fail:
            return ToolResult(False, [], self.fail)
        out = Path(ctx.project_folder) / "video"
        out.mkdir(exist_ok=True)
        (out / "ban_dai.mp4").write_bytes(b"fake")
        ctx.log("Đã dựng video dài")
        return ToolResult(True, [out / "ban_dai.mp4"])


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 3, 10, 0, 0)

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    cdir = tmp_path / "video_ai"
    shutil.copytree(COMPANY_SRC, cdir)
    shutil.copy(COMPANY_YAML, cdir / "company.yaml")
    for d in DEFAULT_OUTPUTS:
        p = cdir / "prompts" / f"{d}.md"
        p.write_text(f"[[DEPT:{d}]]\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    company = load_company(cdir, WORKERS_YAML)
    workers = load_workers(WORKERS_YAML)
    toasts: list[str] = []
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: toasts.append(msg))
    store = Store(tmp_path / "congty.db")
    clear_registry()
    video = StubVideo()
    register(video)
    runner = FakeRunner()
    clock = Clock()

    class Env:
        pass

    e = Env()
    e.company, e.workers, e.store, e.runner, e.clock = company, workers, store, runner, clock
    e.toasts, e.video, e.tmp = toasts, video, tmp_path
    e.engine = Engine(company, workers, store, runner=runner, clock=clock)
    yield e
    store.close()
    clear_registry()


def folder(e, pid) -> Path:
    return Path(e.store.get_project(pid).folder)


def test_auto_mode_runs_to_done(env):
    pid = env.engine.start("Truyện ma làng quê", "auto")
    start_folder = folder(env, pid)
    assert start_folder.name == "2026-12-03_truyen-ma-lang-que"
    assert start_folder.parent == env.company.dir / "du_an"
    assert env.engine.advance(pid) == "done"
    f = folder(env, pid)
    assert f.name == "2026-12-03_ngoi-nha-so-13-loi-nguyen"
    assert not start_folder.exists()
    for name in ["y_tuong.md", "truyen.md", "kich_ban/phan_01.md", "kich_ban/phan_02.md",
                 "dang_bai.md", "dao_dien.json", "video/ban_dai.mp4", "nhat_ky.txt"]:
        assert (f / name).is_file(), name
    assert "Lời đọc phần hai." in (f / "kich_ban" / "phan_02.md").read_text(encoding="utf-8")
    assert "Hashtag" in (f / "dang_bai.md").read_text(encoding="utf-8")
    assert not (f / "kich_ban" / "phan_03.md").exists()
    p = env.store.get_project(pid)
    assert p.title == "Ngôi nhà số 13: Lời nguyền!"
    assert "Xong: Ngôi nhà số 13: Lời nguyền!" in env.toasts
    # chỉ toast khi xong
    assert len(env.toasts) == 1
    # mỗi lần gọi CLI ghi một mốc thời gian chạy
    assert len(env.store.worker_state("claude1").runs) == 4
    assert env.store.worker_state("chatgpt1").busy_project is None
    # hướng dẫn của trưởng nhóm được chuyển cho phòng kế tiếp
    assert "HD_SAU_y_tuong" in env.runner.dept_prompts("content")[0]
    assert "## Yêu cầu\nTruyện ma làng quê" in env.runner.dept_prompts("y_tuong")[0]
    assert "Truyện đã làm" not in env.runner.dept_prompts("y_tuong")[0]


def test_step_mode_pauses_for_idea_and_story(env):
    e = env.engine
    pid = e.start("Truyện ma", "step")
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "y_tuong") == "awaiting_approval"
    assert env.runner.dept_prompts("content") == []
    assert any(t.startswith("Cần bạn duyệt") for t in env.toasts)
    e.approve(pid, choice=3)
    assert env.store.get_project(pid).status == "running"
    assert e.advance(pid) == "awaiting_approval"
    story_prompt = env.runner.dept_prompts("content")[0]
    assert "Ý tưởng được chọn: số 3" in story_prompt
    assert "Cây đa đầu làng" in story_prompt
    assert env.store.step_status(pid, "content") == "awaiting_approval"
    assert env.runner.dept_prompts("tao_noi_dung") == []
    e.approve(pid)
    assert e.advance(pid) == "done"
    assert env.video.runs == 1


def test_final_mode_reviews_finished_video(env):
    e = env.engine
    pid = e.start("Truyện ma", "final")
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "video") == "awaiting_approval"
    assert env.video.runs == 1  # video đã dựng xong trước khi chờ duyệt
    assert (folder(env, pid) / "video" / "ban_dai.mp4").is_file()
    assert "Video xong, chờ bạn duyệt: Ngôi nhà số 13: Lời nguyền!" in env.toasts
    assert not any(t.startswith("Xong:") for t in env.toasts)
    # chạy tiếp khi đang chờ duyệt: không dựng lại
    assert e.advance(pid) == "awaiting_approval"
    e.resume_all()
    assert env.video.runs == 1
    e.approve(pid)
    assert env.store.step_status(pid, "video") == "approved"
    assert e.advance(pid) == "done"
    assert env.video.runs == 1
    assert "Xong: Ngôi nhà số 13: Lời nguyền!" in env.toasts


def test_final_mode_video_feedback_not_supported_and_drop(env):
    e = env.engine
    pid = e.start("Truyện ma", "final")
    assert e.advance(pid) == "awaiting_approval"
    with pytest.raises(ValueError) as exc:
        e.approve(pid, feedback="làm lại video")
    assert "dung-lai" in str(exc.value)
    assert env.store.get_project(pid).status == "awaiting_approval"
    e.reject(pid)
    assert env.store.get_project(pid).status == "dropped"


def test_final_mode_failed_video_is_error_not_review(env):
    env.video.fail = "Kiểm tra kỹ thuật không đạt: Thiếu video phan_02.mp4"
    pid = env.engine.start("Truyện ma", "final")
    assert env.engine.advance(pid) == "error"
    assert "phan_02.mp4" in env.store.get_project(pid).error


def test_auto_scheduled_final_review_pauses_after_video(env):
    env.company.schedule.final_review = True
    e = env.engine
    pid = e.start("Truyện ma", "auto", scheduled=True)
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "video") == "awaiting_approval"
    assert env.video.runs == 1


def test_return_then_accept_passes_feedback(env):
    env.runner.verdicts["content"] = [ret("Hook yếu, viết lại mở đầu")]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "done"
    prompts = env.runner.dept_prompts("content")
    assert len(prompts) == 2
    assert "Hook yếu, viết lại mở đầu" not in prompts[0]
    assert "## Cần sửa" in prompts[1] and "Hook yếu, viết lại mở đầu" in prompts[1]
    leader_prompts = env.runner.dept_prompts("leader:content")
    assert "Hook yếu, viết lại mở đầu" in leader_prompts[1]


def test_two_returns_manual_goes_awaiting_approval_no_video(env):
    env.runner.verdicts["content"] = [ret("dở 1"), ret("dở 2")]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "content") == "awaiting_approval"
    assert env.runner.dept_prompts("tao_noi_dung") == []
    assert env.video.runs == 0
    assert not (folder(env, pid) / "video").exists()
    assert "Cần bạn duyệt: content chưa đạt sau 2 lần" in env.toasts
    # chủ dự án chấp nhận bản tốt nhất → chạy tiếp tới xong
    env.engine.approve(pid)
    assert env.engine.advance(pid) == "done"
    p = env.store.get_project(pid)
    assert p.title == "Ngôi nhà số 13"  # lấy từ dòng đầu truyen.md
    assert folder(env, pid).name == "2026-12-03_ngoi-nha-so-13"


def test_two_returns_scheduled_drops_idea_and_retries(env):
    env.runner.verdicts["content"] = [ret("dở 1"), ret("dở 2")]
    pid = env.engine.start("Truyện ma", "auto", scheduled=True)
    assert env.engine.advance(pid) == "done"
    p = env.store.get_project(pid)
    assert p.replacements_used == 1
    y_prompts = env.runner.dept_prompts("y_tuong")
    assert len(y_prompts) == 2
    assert "không dùng lại ý tưởng" in y_prompts[1].lower()
    assert "Ngôi nhà bỏ hoang" in y_prompts[1].split("Không dùng lại ý tưởng:")[1]
    assert "không dùng lại ý tưởng" not in y_prompts[0].lower()
    assert any("Đổi ý tưởng" in t for t in env.toasts)
    # sau khi đổi ý tưởng, content làm lại từ đầu (không còn phản hồi cũ)
    assert "dở 2" not in env.runner.dept_prompts("content")[2]


def test_two_returns_scheduled_exhausted_goes_awaiting_approval(env):
    env.runner.verdicts["content"] = [ret(f"dở {i}") for i in range(6)]
    pid = env.engine.start("Truyện ma", "auto", scheduled=True)
    assert env.engine.advance(pid) == "awaiting_approval"
    p = env.store.get_project(pid)
    assert p.replacements_used == 2
    assert len(env.runner.dept_prompts("y_tuong")) == 3
    assert "Cần bạn duyệt: content chưa đạt sau 2 lần" in env.toasts
    assert env.video.runs == 0


def test_limit_moves_to_next_worker(env):
    until = env.clock.t + timedelta(hours=2)
    env.runner.overrides[("chatgpt1", "content")] = [
        RunResult(False, "usage limit", until, "hết hạn mức", 0.1)]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "done"
    assert env.runner.dept_workers("content") == ["chatgpt1", "gemini1"]
    assert env.store.worker_state("chatgpt1").blocked_until == until.timestamp()
    evs = env.store.events(200)
    assert any(ev.worker_id == "chatgpt1" and "hạn mức" in ev.message for ev in evs)
    truyen = (folder(env, pid) / "truyen.md").read_text(encoding="utf-8")
    assert truyen == STORY


def test_all_blocked_waiting_quota_then_resume(env):
    t = env.clock.t
    env.runner.overrides[("chatgpt1", "content")] = [
        RunResult(False, "usage limit", t + timedelta(hours=1), "hết hạn mức", 0.1)]
    env.runner.overrides[("gemini1", "content")] = [
        RunResult(False, "usage limit", t + timedelta(hours=2), "hết hạn mức", 0.1)]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "waiting_quota"
    assert "Hết hạn mức: phòng Content đang chờ, mở lại lúc 11:00" in env.toasts
    n = len(env.runner.calls)
    env.clock.t = t + timedelta(minutes=30)
    env.engine.resume_all()
    assert env.store.get_project(pid).status == "waiting_quota"
    assert len(env.runner.calls) == n  # vẫn bị chặn: không gọi CLI
    env.clock.t = t + timedelta(minutes=70)
    env.engine.resume_all()
    assert env.store.get_project(pid).status == "done"
    assert env.runner.dept_workers("content")[-1] == "chatgpt1"


def test_leader_blocked_waits_and_reviews_without_rerunning_department(env):
    t = env.clock.t
    env.runner.overrides[("claude1", "leader:content")] = [
        RunResult(False, "usage limit", t + timedelta(hours=1), "hết hạn mức", 0.1)]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "waiting_quota"
    assert any(m.startswith("Hết hạn mức: trưởng nhóm đang chờ") for m in env.toasts)
    assert len(env.runner.dept_prompts("content")) == 1
    env.clock.t = t + timedelta(hours=2)
    env.engine.resume_all()
    assert env.store.get_project(pid).status == "done"
    assert len(env.runner.dept_prompts("content")) == 1
    assert len(env.runner.dept_prompts("leader:content")) == 2


def test_department_failures_all_workers_sets_error(env):
    bad = RunResult(False, "", None, "exit 1: hỏng", 0.1)
    env.runner.overrides[("chatgpt1", "y_tuong")] = [bad]
    env.runner.overrides[("gemini1", "y_tuong")] = [bad]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "error"
    assert env.store.get_project(pid).error
    assert len(env.toasts) == 1


def test_resume_after_restart_skips_finished(env, tmp_path):
    e = env.engine
    pid = e.start("Truyện ma", "step")
    assert e.advance(pid) == "awaiting_approval"
    e.approve(pid, choice=2)
    assert e.advance(pid) == "awaiting_approval"  # sau content
    env.store.close()
    store2 = Store(tmp_path / "congty.db")
    env.store = store2
    e2 = Engine(env.company, env.workers, store2, runner=env.runner, clock=env.clock)
    e2.approve(pid)
    assert e2.advance(pid) == "done"
    assert len(env.runner.dept_prompts("y_tuong")) == 1
    assert len(env.runner.dept_prompts("content")) == 1
    assert "Ý tưởng được chọn: số 2" in env.runner.dept_prompts("tao_noi_dung")[0]


def test_leader_garbage_sets_error(env):
    env.runner.verdicts["y_tuong"] = ["tôi không biết", "vẫn là RÁC_KHÔNG_JSON"]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "error"
    assert any("RÁC_KHÔNG_JSON" in ev.message for ev in env.store.events(200))
    log = (folder(env, pid) / "nhat_ky.txt").read_text(encoding="utf-8")
    assert "RÁC_KHÔNG_JSON" in log
    assert len(env.toasts) == 1


def test_idea_prompt_lists_past_titles(env):
    env.runner.title = "Ngôi nhà số 13"
    e = env.engine
    p1 = e.start("Truyện ma", "auto")
    assert e.advance(p1) == "done"
    p2 = e.start("Truyện ma khác", "auto")
    assert e.advance(p2) == "done"
    second = env.runner.dept_prompts("y_tuong")[1]
    assert "Truyện đã làm, không trùng đề tài:" in second
    assert "Ngôi nhà số 13" in second.split("Truyện đã làm, không trùng đề tài:")[1]
    # cùng tiêu đề → thư mục thứ hai có hậu tố
    assert folder(env, p2).name == "2026-12-03_ngoi-nha-so-13-2"


def test_missing_parts_counts_as_return(env):
    env.runner.outputs["tao_noi_dung"] = ["Không có phần nào cả.", "Vẫn không có phần nào."]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "awaiting_approval"
    prompts = env.runner.dept_prompts("tao_noi_dung")
    assert len(prompts) == 2
    assert "Thiếu các phần ## Phần N" in prompts[1]
    assert "Cần bạn duyệt: tao_noi_dung chưa đạt sau 2 lần" in env.toasts


def test_approve_with_feedback_reruns_without_counting(env):
    e = env.engine
    pid = e.start("Truyện ma", "step")
    assert e.advance(pid) == "awaiting_approval"
    e.approve(pid, feedback="Thêm ý tưởng về biển")
    assert e.advance(pid) == "awaiting_approval"
    prompts = env.runner.dept_prompts("y_tuong")
    assert len(prompts) == 2 and "Thêm ý tưởng về biển" in prompts[1]
    e.approve(pid, feedback="Thêm nữa")
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "y_tuong") == "awaiting_approval"
    assert not any("chưa đạt" in t for t in env.toasts)


def test_reject_drops_project(env):
    e = env.engine
    pid = e.start("Truyện ma", "step")
    e.advance(pid)
    e.reject(pid)
    assert env.store.get_project(pid).status == "dropped"
    assert e.advance(pid) == "dropped"
    with pytest.raises(ValueError):
        e.approve(pid)


def test_stale_busy_flag_of_same_project_is_ignored_other_project_skips(env):
    from congty.store import WorkerState
    pid = env.engine.start("Truyện ma", "auto")
    # máy tắt giữa lúc chatgpt1 chạy cho dự án này; claude1 đang bận dự án khác
    env.store.save_worker_state(WorkerState("chatgpt1", [], None, pid))
    env.store.save_worker_state(WorkerState("gemini1", [], None, pid + 100))
    assert env.engine.advance(pid) == "done"
    assert env.runner.dept_workers("y_tuong") == ["chatgpt1"]
    assert env.runner.dept_workers("tao_noi_dung") == ["chatgpt1"]  # gemini1 bận dự án khác


def test_each_new_quota_stall_toasts_once(env):
    t = env.clock.t
    env.runner.overrides[("claude1", "leader:content")] = [
        RunResult(False, "usage limit", t + timedelta(hours=1), "hết hạn mức", 0.1)]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "waiting_quota"

    def stalls():
        return [ev for ev in env.store.events(500) if ev.message.startswith("Hết hạn mức")]

    assert len(stalls()) == 1 and len(env.toasts) == 1
    # vẫn bị chặn: kiểm tra lại hai lần không ghi thêm sự kiện, không toast thêm
    env.clock.t = t + timedelta(minutes=20)
    env.engine.resume_all()
    env.engine.resume_all()
    assert len(stalls()) == 1 and len(env.toasts) == 1
    # hết chặn: trưởng nhóm duyệt content, rồi cả hai thợ tạo nội dung hết hạn mức
    t2 = t + timedelta(hours=2)
    env.clock.t = t2
    for w in ("gemini1", "chatgpt1"):
        env.runner.overrides[(w, "tao_noi_dung")] = [
            RunResult(False, "usage limit", t2 + timedelta(hours=1), "hết hạn mức", 0.1)]
    env.engine.resume_all()
    assert env.store.get_project(pid).status == "waiting_quota"
    assert "Hết hạn mức: phòng Tạo nội dung đang chờ, mở lại lúc 13:00" in env.toasts
    assert len(stalls()) == 2 and len(env.toasts) == 2
    env.engine.resume_all()
    assert len(stalls()) == 2 and len(env.toasts) == 2
    env.clock.t = t2 + timedelta(hours=2)
    env.engine.resume_all()
    assert env.store.get_project(pid).status == "done"


def test_same_stall_text_after_progress_toasts_again(env):
    t = env.clock.t  # 10:00
    noon = t.replace(hour=12)
    env.runner.overrides[("claude1", "leader:content")] = [
        RunResult(False, "usage limit", noon, "hết hạn mức", 0.1)]
    env.runner.overrides[("claude1", "leader:tao_noi_dung")] = [
        RunResult(False, "usage limit", noon + timedelta(days=1), "hết hạn mức", 0.1)]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "waiting_quota"
    env.clock.t = noon + timedelta(minutes=30)
    env.engine.resume_all()  # content được duyệt, rồi trưởng nhóm lại hết hạn mức tới 12:00 mai
    assert env.store.get_project(pid).status == "waiting_quota"
    msg = "Hết hạn mức: trưởng nhóm đang chờ, mở lại lúc 12:00"
    assert env.toasts == [msg, msg]


def test_approve_missing_parts_escalation_is_refused(env):
    env.runner.outputs["tao_noi_dung"] = ["Không có phần nào cả.", "Vẫn không có phần nào."]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "awaiting_approval"
    with pytest.raises(ValueError) as exc:
        env.engine.approve(pid)
    assert str(exc.value) == ("kich_ban.md thiếu các phần ## Phần N — sửa tay rồi duyệt, "
                              "hoặc dùng --gop-y")
    assert env.store.get_project(pid).status == "awaiting_approval"
    assert env.store.step_status(pid, "tao_noi_dung") == "awaiting_approval"
    # sửa tay rồi duyệt được
    (folder(env, pid) / "kich_ban.md").write_text(SCRIPT, encoding="utf-8")
    env.engine.approve(pid)
    assert env.engine.advance(pid) == "done"


def test_owner_feedback_resets_return_count(env):
    accept = {"verdict": "accept", "feedback": "tốt", "next_instructions": "",
              "chosen_index": None, "title": "Ngôi nhà số 13"}
    env.runner.verdicts["content"] = [ret("dở 1"), accept, ret("dở 2")]
    e = env.engine
    pid = e.start("Truyện ma", "step")
    assert e.advance(pid) == "awaiting_approval"
    e.approve(pid, choice=1)
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "content") == "awaiting_approval"
    e.approve(pid, feedback="Cho kết bất ngờ hơn")
    assert e.advance(pid) == "awaiting_approval"
    assert env.store.step_status(pid, "content") == "awaiting_approval"
    assert len(env.runner.dept_prompts("content")) == 4
    assert not any("chưa đạt" in t for t in env.toasts)


def test_approve_choice_with_feedback_rejected(env):
    e = env.engine
    pid = e.start("Truyện ma", "step")
    assert e.advance(pid) == "awaiting_approval"
    with pytest.raises(ValueError) as exc:
        e.approve(pid, choice=2, feedback="thêm biển")
    assert "--chon" in str(exc.value) and "--gop-y" in str(exc.value)
    assert env.store.get_project(pid).status == "awaiting_approval"


def test_retry_resumes_error_project_skipping_accepted(env):
    bad = RunResult(False, "", None, "exit 1: hỏng", 0.1)
    env.runner.overrides[("chatgpt1", "content")] = [bad]
    env.runner.overrides[("gemini1", "content")] = [bad]
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "error"
    with pytest.raises(ValueError):
        env.engine.approve(pid)
    env.engine.retry(pid)
    p = env.store.get_project(pid)
    assert p.status == "running" and p.error is None
    assert any("Thử lại" in ev.message for ev in env.store.events(50))
    assert env.engine.advance(pid) == "done"
    assert len(env.runner.dept_prompts("y_tuong")) == 1  # bước đã xong không chạy lại
    assert len(env.runner.dept_prompts("content")) == 3


def test_retry_only_from_error(env):
    pid = env.engine.start("Truyện ma", "step")
    env.engine.advance(pid)
    with pytest.raises(ValueError) as exc:
        env.engine.retry(pid)
    assert "lỗi" in str(exc.value)


def test_plugin_prompt_notes_injected_into_department_prompt(env):
    env.video.notes = {"dao_dien": "Các loại clip có sẵn (chọn đúng một tên cho mood): toi, hang"}
    pid = env.engine.start("Truyện ma", "auto")
    assert env.engine.advance(pid) == "done"
    dd = env.runner.dept_prompts("dao_dien")[0]
    assert "Các loại clip có sẵn (chọn đúng một tên cho mood): toi, hang" in dd
    assert "Các loại clip có sẵn" not in env.runner.dept_prompts("content")[0]


def test_busy_label_set_during_call(env):
    seen: list[tuple[str, str | None, float | None]] = []
    inner = env.runner

    def spy(worker, prompt, workdir):
        ws = env.store.worker_state(worker.id)
        seen.append((inner._dept_of(prompt), ws.busy_label, ws.busy_since))
        return inner(worker, prompt, workdir)

    env.engine.runner = spy
    pid = env.engine.start("Truyện ma làng quê", "auto")
    env.engine.advance(pid)
    dept_labels = [lb for d, lb, _ in seen if not d.startswith("leader:")]
    assert dept_labels[0] == "Phòng Ý tưởng: Truyện ma làng quê"
    assert all(lb and since is not None for _, lb, since in seen)
    leader_labels = [lb for d, lb, _ in seen if d.startswith("leader:")]
    assert leader_labels[0] == "Duyệt Phòng Ý tưởng: Truyện ma làng quê"
    assert any(lb.startswith("Duyệt Phòng Tạo nội dung: Ngôi nhà số 13") for lb in leader_labels)
    for w in env.workers:
        ws = env.store.worker_state(w)
        assert ws.busy_label is None and ws.busy_since is None


def test_engine_passes_settings_to_tool_context(env):
    env.store.set_setting("music_enabled", "0")
    env.store.set_setting("music_volume_db", "-12")
    pid = env.engine.start("Truyện ma làng quê", "auto")
    assert env.engine.advance(pid) == "done"
    assert env.video.seen_settings["music_enabled"] == "0"
    assert env.video.seen_settings["music_volume_db"] == "-12"


def test_batch_folder_failure_keeps_existing_projects(env, monkeypatch):
    import congty.engine as engine
    original = env.engine.start("Có sẵn", "step")
    saved = engine.save_context

    def fail(folder, ctx):
        if folder.name.endswith("_loi"):
            raise OSError("Hết dung lượng")
        saved(folder, ctx)

    monkeypatch.setattr(engine, "save_context", fail)
    with pytest.raises(OSError):
        env.engine.start_many(["Có sẵn", "Lỗi"], "final")
    assert [p.id for p in env.store.list_projects()] == [original]
    assert list((env.company.dir / "du_an").iterdir()) == [folder(env, original)]
