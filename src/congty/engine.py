"""Máy trạng thái dự án: chạy các bước, trưởng nhóm duyệt, đổi thợ khi hết hạn mức, tiếp tục sau khi tắt máy."""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable
from uuid import uuid4

from . import notify
from .config import Company, Department, Step, Worker
from .engine_parts import (MISSING_PARTS, compose_prompt, idea_text, load_context, parse_ideas,
                           read_parts, reset_context, save_context, split_script,
                           title_from_story, write_script)
from .leader import LeaderError, Verdict, build_review_prompt, review
from .plugins import ToolContext, get_plugin
from .quota import WINDOW_5H, WINDOW_WEEK, is_available
from .runner import Runner, RunResult, run_worker
from .store import Project, Store, WorkerState
from .util import slugify

MODES = ("step", "final", "auto")
MAX_REPLACEMENTS = 2
DONE_AI = ("accepted", "approved")
TOOL_FEEDBACK_UNSUPPORTED = "Để sửa một video, dùng `dung-lai` hoặc chọn Dựng lại bản này trên bảng điều khiển."
MISSING_PARTS_APPROVE = ("kich_ban.md thiếu các phần ## Phần N — sửa tay rồi duyệt, "
                         "hoặc dùng --gop-y")


class _Stop(Exception):
    """Dừng vòng chạy dự án với trạng thái mới."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


class Engine:
    def __init__(self, company: Company, workers: dict[str, Worker], store: Store,
                 runner: Runner = run_worker, clock: Callable[[], datetime] = datetime.now):
        self.company = company
        self.workers = workers
        self.store = store
        self.runner = runner
        self.clock = clock
        # gọi khi một dự án vừa xong (vd. xếp hàng tự đăng); vòng phục vụ gắn vào
        self.on_project_done: Callable[[int], None] | None = None

    # ------------------------------------------------------------ public API
    def start(self, request: str, mode: str, scheduled: bool = False) -> int:
        return self.start_many([request], mode, scheduled)[0]

    def start_many(self, requests: list[str], mode: str, scheduled: bool = False) -> list[int]:
        if mode not in MODES:
            raise ValueError(f"Chế độ không hợp lệ: {mode} (chọn step, final hoặc auto)")
        base = Path(self.company.dir) / "du_an"
        entries = []
        try:
            for request in requests:
                path = base / f"{self.clock():%Y-%m-%d}_{slugify(request)}"
                while True:
                    folder = _unique_dir(path)
                    try:
                        folder.mkdir(parents=True)
                        break
                    except FileExistsError:  # một tiến trình khác vừa nhận việc trùng tên
                        continue
                entries.append((request, folder))
                save_context(folder, load_context(folder))
            ids = self.store.enqueue_projects(self.company.id, entries, mode, scheduled)
        except Exception:
            for _, folder in entries:
                shutil.rmtree(folder, ignore_errors=True)
            raise
        for pid, request in zip(ids, requests):
            self._log(pid, "engine", f"Bắt đầu dự án #{pid} ({mode}): {request}")
        return ids

    def advance(self, pid: int) -> str:
        p = self.store.get_project(pid)
        if p.status not in ("running", "waiting_quota"):
            return p.status
        try:
            while self._run_pipeline(pid):
                pass
        except _Stop as stop:
            return stop.status
        p = self.store.get_project(pid)
        title = p.title or p.request
        self.store.set_project(pid, status="done")
        self._log(pid, "done", f"Xong: {title}", toast=True)
        if self.on_project_done is not None:
            try:
                self.on_project_done(pid)
            except Exception as e:  # noqa: BLE001 - lỗi xếp hàng đăng không làm hỏng dự án
                self._log(pid, "error", f"Không xếp được bài đăng tự động: {e}", toast=True)
        return "done"

    def approve(self, pid: int, choice: int | None = None, feedback: str | None = None) -> None:
        p = self.store.get_project(pid)
        if p.status != "awaiting_approval":
            raise ValueError(f"Dự án #{pid} không chờ duyệt (trạng thái: {p.status})")
        if choice is not None and feedback:
            raise ValueError("Không dùng --chon cùng --gop-y: hoặc chọn ý tưởng, "
                             "hoặc góp ý để làm lại.")
        folder = Path(p.folder)
        ctx = load_context(folder)
        step, kind = self._pending(pid, ctx)
        if feedback:
            if step.type != "ai":
                raise ValueError(TOOL_FEEDBACK_UNSUPPORTED)
            ctx["history"].setdefault(step.id, []).append(feedback)
            ctx["returns"][step.id] = 0  # góp ý của chủ dự án: đếm lại số lần trả về
            self.store.record_step(pid, step.id, "returned", self._attempt(ctx, step), None,
                                   None, feedback)
            self._log(pid, "approval", f"Chủ dự án yêu cầu sửa {step.id}: {feedback}")
        else:
            dept = self._dept(step) if step.type == "ai" else None
            if choice is not None:
                if dept is None or dept.id != "y_tuong":
                    raise ValueError("Chỉ chọn ý tưởng được ở bước y_tuong")
                ideas = parse_ideas(_read(folder / dept.output_file))
                if choice < 1 or (ideas and choice > len(ideas)):
                    raise ValueError(f"Ý tưởng số {choice} không có trong danh sách")
                ctx["chosen_index"] = choice
            if kind == "escalation" and dept is not None:
                problem = self._after_accept(pid, dept, ctx, None)
                if problem == MISSING_PARTS:
                    raise ValueError(MISSING_PARTS_APPROVE)
                if problem:
                    raise ValueError(f"Không duyệt được bước {step.id}: {problem}")
                p = self.store.get_project(pid)
                folder = Path(p.folder)
            self.store.record_step(pid, step.id, "approved", self._attempt(ctx, step), None,
                                   None, None)
            self._log(pid, "approval", f"Chủ dự án duyệt bước {step.id}")
        ctx["pending"] = None
        save_context(folder, ctx)
        self.store.set_project(pid, status="running")

    def rerender(self, pid: int, name: str, voice: str | None, rate: str | None,
                 mute_music: bool) -> None:
        """Đưa đúng một video trở lại xưởng. Các bước AI vẫn đã duyệt."""
        p = self.store.get_project(pid)
        if p.company_id != self.company.id or p.status != "awaiting_approval" or not p.folder:
            raise ValueError("Dự án không chờ duyệt video")
        folder = Path(p.folder)
        ctx = load_context(folder)
        step, kind = self._pending(pid, ctx)
        if step.type != "tool" or step.plugin != "video" or kind != "review":
            raise ValueError("Chỉ dựng lại được ở bước duyệt video")
        if len(name) > 64 or not re.fullmatch(r"ban_dai|phan_[0-9]+", name):
            raise ValueError("Tên video không hợp lệ")
        source = folder / "truyen.md" if name == "ban_dai" else folder / "kich_ban" / f"{name}.md"
        if not source.is_file() or not (folder / "video" / f"{name}.mp4").is_file():
            raise ValueError("Không tìm thấy video hoặc kịch bản tương ứng")
        if voice not in (None, "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"):
            raise ValueError("Giọng đọc không hợp lệ")
        if rate not in (None, "-10%", "-5%", "+0%", "+5%", "+10%", "+15%", "+20%"):
            raise ValueError("Tốc độ đọc không hợp lệ")
        ctx["video_edit"] = {"name": name, "voice": voice, "rate": rate,
                             "mute_music": mute_music, "revision": uuid4().hex}
        ctx["pending"] = None
        save_context(folder, ctx)
        self.store.record_step(pid, step.id, "returned", self._attempt(ctx, step), None,
                               None, f"Dựng lại {name}.mp4")
        self.store.set_project(pid, status="running")
        self._log(pid, "approval", f"Đã xếp lịch dựng lại {name}.mp4 cho dự án #{pid}")

    def reject(self, pid: int) -> None:
        p = self.store.get_project(pid)
        self.store.set_project(pid, status="dropped")
        if p.folder:
            ctx = load_context(Path(p.folder))
            ctx["pending"] = None
            save_context(Path(p.folder), ctx)
        self._log(pid, "approval", f"Chủ dự án hủy dự án #{pid}")

    def pending_step(self, pid: int) -> tuple[str, str] | None:
        """(bước, loại) đang chờ chủ dự án duyệt; loại là gate, review hoặc escalation."""
        p = self.store.get_project(pid)
        if p.status != "awaiting_approval" or not p.folder:
            return None
        try:
            step, kind = self._pending(pid, load_context(Path(p.folder)))
        except ValueError:
            return None
        return step.id, kind

    def retry(self, pid: int) -> None:
        """Cho dự án đang lỗi chạy lại (từ bước chưa xong). Người gọi tự `advance` sau đó."""
        p = self.store.get_project(pid)
        if p.status != "error":
            raise ValueError(f"Dự án #{pid} không bị lỗi (trạng thái: {p.status}); "
                             "chỉ thử lại được dự án lỗi")
        self.store.set_project(pid, status="running", error=None)
        self._log(pid, "engine", f"Thử lại dự án #{pid} (lỗi trước: {p.error})")

    def resume_all(self) -> None:
        for p in self.store.company_projects(self.company.id, ("running", "waiting_quota")):
            self.advance(p.id)

    # ------------------------------------------------------------ pipeline
    def _run_pipeline(self, pid: int) -> bool:
        """Chạy các bước chưa xong. True nếu cần chạy lại từ đầu quy trình."""
        for step in self.company.pipeline:
            status = self.store.step_status(pid, step.id)
            finished = DONE_AI  # công cụ: accepted (không cần duyệt) hoặc approved (đã duyệt)
            if status in finished:
                continue
            p = self.store.get_project(pid)
            if p.status != "running":
                self.store.set_project(pid, status="running")
                p.status = "running"
            if step.type == "ai":
                if self._run_ai_step(p, step, status):
                    return True
            else:
                self._run_tool_step(p, step, status)
        return False

    def _gate(self, p: Project, step: Step) -> bool:
        if p.mode in step.approval_in_modes:
            return True
        return ("final" in step.approval_in_modes and p.scheduled
                and self.company.schedule.final_review)

    def _await(self, p: Project, step: Step, ctx: dict, kind: str, message: str,
               reason: str | None = None) -> None:
        self.store.record_step(p.id, step.id, "awaiting_approval", self._attempt(ctx, step),
                               None, None, reason)
        ctx["pending"] = {"step": step.id, "kind": kind}
        save_context(Path(p.folder), ctx)
        self.store.set_project(p.id, status="awaiting_approval")
        self._log(p.id, "approval", message, toast=True)
        raise _Stop("awaiting_approval")

    def _run_tool_step(self, p: Project, step: Step, status: str | None) -> None:
        folder = Path(p.folder)
        ctx = load_context(folder)
        if status == "awaiting_approval":  # đã làm xong, đang chờ chủ dự án duyệt thành phẩm
            self.store.set_project(p.id, status="awaiting_approval")
            raise _Stop("awaiting_approval")
        try:
            plugin = get_plugin(step.plugin or "")
            result = plugin.run(ToolContext(
                self.company, folder,
                log=lambda msg: notify.log(self.store, step.id, msg, p.id, project_folder=folder),
                settings=self.store.all_settings(), video_edit=ctx["video_edit"]))
        except Exception as e:  # plugin lỗi bất ngờ: không để lọt traceback
            self._fail(p.id, f"Bước {step.id} lỗi: {e}")
        if not result.ok:
            self._fail(p.id, f"Bước {step.id} lỗi: {result.error}")
        ctx["last_stall"] = None  # đã tiến thêm một bước
        save_context(folder, ctx)
        if self._gate(p, step) or ctx["video_edit"]:
            ctx["video_edit"] = {}
            # Chủ dự án duyệt thành phẩm (đã dựng xong), không duyệt trước khi dựng.
            done = getattr(plugin, "done_message", None) or f"Bước {step.id} xong"
            self._await(p, step, ctx, "review",
                        f"{done}, chờ bạn duyệt: {p.title or p.request}")
        self.store.record_step(p.id, step.id, "accepted", 1, None, None, None)
        self._log(p.id, "engine", f"Bước {step.id} xong")

    def _run_ai_step(self, p: Project, step: Step, status: str | None) -> bool:
        dept = self._dept(step)
        folder = Path(p.folder)
        ctx = load_context(folder)
        out_path = folder / dept.output_file
        if status == "awaiting_approval":  # phòng hờ: vẫn đang chờ duyệt
            self.store.set_project(p.id, status="awaiting_approval")
            raise _Stop("awaiting_approval")
        if status == "reviewing" and out_path.is_file():
            output = _read(out_path)  # thợ đã làm xong, chỉ cần trưởng nhóm duyệt lại
        else:
            output, wid = self._run_department(p, step, dept, ctx, status)
            ctx["last_stall"] = None  # thợ đã nộp bài: lần chờ sau là lần chờ mới
            out_path.write_text(output, encoding="utf-8")
            self.store.record_step(p.id, step.id, "reviewing", self._attempt(ctx, step), wid,
                                   str(out_path), None)
            self._log(p.id, "engine", f"{dept.name} nộp bài ({wid})", worker_id=wid)

        verdict = self._review(p, dept, ctx, output)
        ctx["last_stall"] = None  # trưởng nhóm đã duyệt: lần chờ sau là lần chờ mới
        if verdict.verdict == "accept":
            problem = self._after_accept(p.id, dept, ctx, verdict)
            if problem:
                verdict = Verdict("return", problem, "", None, None)
        if verdict.verdict == "return":
            feedback = verdict.feedback
            if verdict.next_instructions and verdict.next_instructions not in feedback:
                feedback = f"{feedback}\n{verdict.next_instructions}".strip()
            return self._handle_return(p, step, ctx, feedback)

        p = self.store.get_project(p.id)  # thư mục có thể đã đổi tên
        ctx["next_instructions"][step.id] = verdict.next_instructions
        save_context(Path(p.folder), ctx)
        if self._gate(p, step):
            self._await(p, step, ctx, "gate",
                        f"Cần bạn duyệt: bước {step.id} của \"{p.title or p.request}\"")
        self.store.record_step(p.id, step.id, "accepted", self._attempt(ctx, step), None,
                               str(Path(p.folder) / dept.output_file), None)
        return False

    def _run_department(self, p: Project, step: Step, dept: Department, ctx: dict,
                        status: str | None) -> tuple[str, str]:
        prompt = self._dept_prompt(p, step, dept, ctx, status)
        folder = Path(p.folder)
        tried: set[str] = set()
        failed: set[str] = set()
        while True:
            cand = [w for w in dept.workers if w not in tried and self._available(w, p)]
            if not cand:
                if all(w in failed for w in dept.workers):
                    self._fail(p.id, f"{dept.name}: tất cả thợ đều lỗi")
                self._wait_quota(p, ctx, "phòng " + _short_name(dept.name), dept.workers)
            wid = cand[0]
            tried.add(wid)
            worker = self.workers[wid]
            r = self._call(p.id, worker, prompt, folder, dept.name)
            if r.ok and r.output.strip():
                return r.output, wid
            if r.limit_until is not None:
                self._log(p.id, "quota", f"{worker.label} hết hạn mức tới {r.limit_until:%H:%M},"
                          f" chuyển thợ khác cho {dept.name}", worker_id=wid)
            else:
                failed.add(wid)
                self._log(p.id, "worker", f"{worker.label} lỗi ở {dept.name}: "
                          f"{r.error or 'không có nội dung'}", worker_id=wid)

    def _review(self, p: Project, dept: Department, ctx: dict, output: str) -> Verdict:
        leader = self.workers[self.company.leader]
        if not self._available(leader.id, p):
            self._wait_quota(p, ctx, "trưởng nhóm", [leader.id])
        history = list(ctx["history"].get(dept.id, []))
        prompt = build_review_prompt(self.company, dept, p.request, output,
                                     len(history) + 1, history)
        try:
            res = review(lambda w, pr, wd: self._call(p.id, w, pr, wd, "Duyệt " + dept.name),
                         leader, prompt, Path(p.folder))
        except LeaderError as e:
            self._fail(p.id, f"Trưởng nhóm không trả về JSON hợp lệ. Nội dung nhận được:\n{e.raw}")
        if isinstance(res, RunResult):
            if res.limit_until is not None:
                self._log(p.id, "quota", f"Trưởng nhóm hết hạn mức tới {res.limit_until:%H:%M}",
                          worker_id=leader.id)
                self._wait_quota(p, ctx, "trưởng nhóm", [leader.id])
            self._fail(p.id, f"Trưởng nhóm lỗi: {res.error}")
        word = "duyệt" if res.verdict == "accept" else "trả về"
        self._log(p.id, "leader", f"Trưởng nhóm {word} {dept.name}: {res.feedback}",
                  worker_id=leader.id)
        return res

    def _after_accept(self, pid: int, dept: Department, ctx: dict,
                      verdict: Verdict | None) -> str | None:
        """Xử lý sau khi bài được duyệt. Trả về lý do nếu phải coi như bị trả về."""
        p = self.store.get_project(pid)
        folder = Path(p.folder)
        if dept.id == "y_tuong":
            if verdict is not None and verdict.chosen_index:
                ctx["chosen_index"] = verdict.chosen_index
            elif not ctx.get("chosen_index"):
                ctx["chosen_index"] = 1
        elif dept.id == "content":
            title = (verdict.title if verdict is not None else None) \
                or title_from_story(_read(folder / dept.output_file)) or p.request
            ctx["title"] = title
            folder = self._rename_folder(pid, folder, title)
            self.store.set_project(pid, title=title, folder=str(folder))
        elif dept.id == "tao_noi_dung":
            script = split_script(_read(folder / dept.output_file))
            if not script.parts:
                return MISSING_PARTS
            write_script(folder, script)
        save_context(folder, ctx)
        return None

    def _handle_return(self, p: Project, step: Step, ctx: dict, feedback: str) -> bool:
        ctx["history"].setdefault(step.id, []).append(feedback)
        count = ctx["returns"].get(step.id, 0) + 1
        ctx["returns"][step.id] = count
        self.store.record_step(p.id, step.id, "returned", self._attempt(ctx, step), None, None,
                               feedback)
        save_context(Path(p.folder), ctx)
        if count < self.company.max_returns:
            return True
        n = self.company.max_returns
        p = self.store.get_project(p.id)
        if p.scheduled and p.replacements_used < MAX_REPLACEMENTS:
            self._replace_idea(p, step, ctx)
            return True
        self._await(p, step, ctx, "escalation", f"Cần bạn duyệt: {step.id} chưa đạt sau {n} lần",
                    reason=f"Chưa đạt sau {n} lần: {feedback}")
        return False  # pragma: no cover (_await luôn dừng)

    def _replace_idea(self, p: Project, step: Step, ctx: dict) -> None:
        folder = Path(p.folder)
        y_dept = next((d for d in self.company.departments if d.id == "y_tuong"), None)
        if y_dept is not None:
            ideas_md = _read(folder / y_dept.output_file)
            idea = idea_text(ideas_md, ctx.get("chosen_index"))
            if idea is None and ctx.get("chosen_index"):
                idea = f"Ý tưởng số {ctx['chosen_index']} trong danh sách trước"
            if idea:
                ctx["excluded"].append(idea)
        reset_context(ctx)
        for s in self.company.pipeline:
            if self.store.step_status(p.id, s.id) not in (None, "dropped"):
                self.store.record_step(p.id, s.id, "dropped", 0, None, None,
                                       "Đổi ý tưởng")
        used = p.replacements_used + 1
        self.store.set_project(p.id, replacements_used=used, title=None)
        save_context(folder, ctx)
        self._log(p.id, "engine", f"Đổi ý tưởng ({used}/{MAX_REPLACEMENTS}): bước {step.id} "
                  f"chưa đạt sau {self.company.max_returns} lần", toast=True)

    # ------------------------------------------------------------ prompt
    def _dept_prompt(self, p: Project, step: Step, dept: Department, ctx: dict,
                     status: str | None) -> str:
        folder = Path(p.folder)
        base = _read(Path(self.company.dir) / "prompts" / dept.prompt_file)
        notes = self._plugin_notes(dept.id)
        if notes:
            base = base.rstrip() + "\n\n" + "\n".join(notes)
        past, excluded = None, None
        if dept.id == "y_tuong":
            past = [q.title for q in self.store.list_projects("done")
                    if q.company_id == self.company.id and q.title and q.id != p.id]
            excluded = ctx.get("excluded") or None
        earlier: list[tuple[str, str]] = []
        prev_step: Step | None = None
        for s in self.company.pipeline:
            if s.id == step.id:
                break
            if s.type != "ai":
                continue
            prev_step = s
            earlier.extend(self._earlier_output(folder, self._dept(s), ctx))
        instructions = ctx["next_instructions"].get(prev_step.id) if prev_step else None
        feedback = None
        if status == "returned":
            hist = ctx["history"].get(step.id) or []
            feedback = hist[-1] if hist else None
        return compose_prompt(base, p.request, past_titles=past, excluded=excluded,
                              earlier=earlier, next_instructions=instructions, feedback=feedback)

    def _plugin_notes(self, dept_id: str) -> list[str]:
        """Ghi chú lúc chạy mà plugin công cụ muốn thêm vào prompt của một phòng."""
        notes: list[str] = []
        for s in self.company.pipeline:
            if s.type != "tool" or not s.plugin:
                continue
            try:
                hook = getattr(get_plugin(s.plugin), "prompt_notes", None)
                note = hook(self.company, dept_id) if hook else None
            except Exception:  # noqa: BLE001 - ghi chú chỉ là phụ, không làm hỏng bước
                note = None
            if note:
                notes.append(note)
        return notes

    def _earlier_output(self, folder: Path, dept: Department, ctx: dict) -> list[tuple[str, str]]:
        text = _read(folder / dept.output_file)
        if dept.id == "y_tuong":
            n = ctx.get("chosen_index") or 1
            chosen = idea_text(text, n)
            body = f"Ý tưởng được chọn: số {n}\n" + (f"{chosen}\n" if chosen else "")
            return [("Ý tưởng", body + "\n### Danh sách ý tưởng\n" + text)]
        if dept.id == "content":
            return [("Truyện", text)]
        if dept.id == "tao_noi_dung":
            parts = read_parts(folder)
            if parts:
                return [("Kịch bản các phần",
                         "\n\n".join(f"### Phần {i}\n{b}" for i, b in enumerate(parts, 1)))]
        return [(f"Kết quả {dept.name}", text)] if text else []

    # ------------------------------------------------------------ thợ & hạn mức
    def _available(self, wid: str, p: Project) -> bool:
        worker = self.workers.get(wid)
        if worker is None:
            return False
        ws = self.store.worker_state(wid)
        if ws.busy_project == p.id:
            # Cờ bận còn sót của chính dự án này (máy tắt giữa chừng): coi như rảnh.
            ws = WorkerState(ws.worker_id, ws.runs, ws.blocked_until, None)
        return is_available(worker, ws, self.clock().timestamp(),
                            self.company.reserve_percent, p.scheduled)

    def _call(self, pid: int, worker: Worker, prompt: str, workdir: Path,
              activity: str = "") -> RunResult:
        now_ts = self.clock().timestamp()
        proj = self.store.get_project(pid)
        label = f"{activity}: {proj.title or proj.request}" if activity else (proj.title or proj.request)
        ws = self.store.worker_state(worker.id)
        ws.runs = [t for t in ws.runs if t > now_ts - WINDOW_WEEK] + [now_ts]
        ws.busy_project = pid
        ws.busy_label, ws.busy_since = label, now_ts
        self.store.save_worker_state(ws)
        try:
            result = self.runner(worker, prompt, workdir)
        except Exception as e:  # thợ giả/thật ném lỗi: coi như thất bại
            result = RunResult(False, "", None, f"lỗi chạy thợ: {e}", 0.0)
        finally:
            ws = self.store.worker_state(worker.id)
            ws.busy_project = None
            ws.busy_label = ws.busy_since = None
            self.store.save_worker_state(ws)
        if result.limit_until is not None:
            ws.blocked_until = result.limit_until.timestamp()
            self.store.save_worker_state(ws)
        return result

    def _wait_quota(self, p: Project, ctx: dict, label: str, wids: list[str]) -> None:
        """Dừng ở waiting_quota. Mỗi lần chờ mới (khác phòng/giờ mở) chỉ ghi nhật ký và toast một lần."""
        now_ts = self.clock().timestamp()
        candidates = []
        for wid in wids:
            ws = self.store.worker_state(wid)
            if ws.blocked_until is not None and ws.blocked_until > now_ts:
                candidates.append(ws.blocked_until)
            else:
                recent = [t for t in ws.runs if t > now_ts - WINDOW_5H]
                if recent:
                    candidates.append(min(recent) + WINDOW_5H)
        reopen = datetime.fromtimestamp(min(candidates)) if candidates else self.clock()
        self.store.set_project(p.id, status="waiting_quota")
        message = f"Hết hạn mức: {label} đang chờ, mở lại lúc {reopen:%H:%M}"
        if ctx.get("last_stall") != message:
            ctx["last_stall"] = message
            save_context(Path(p.folder), ctx)
            self._log(p.id, "quota", message, toast=True)
        raise _Stop("waiting_quota")

    # ------------------------------------------------------------ tiện ích
    def _fail(self, pid: int, message: str) -> None:
        self.store.set_project(pid, status="error", error=message)
        self._log(pid, "error", message, toast=True)
        raise _Stop("error")

    def _log(self, pid: int, kind: str, message: str, worker_id: str | None = None,
             toast: bool = False) -> None:
        p = self.store.get_project(pid)
        notify.log(self.store, kind, message, pid=pid, worker_id=worker_id, toast=toast,
                   project_folder=Path(p.folder) if p.folder else None)

    def _dept(self, step: Step) -> Department:
        for d in self.company.departments:
            if d.id == step.department:
                return d
        raise ValueError(f"Bước '{step.id}' trỏ tới phòng không tồn tại: '{step.department}'")

    def _pending(self, pid: int, ctx: dict) -> tuple[Step, str]:
        pend = ctx.get("pending") or {}
        steps = {s.id: s for s in self.company.pipeline}
        if pend.get("step") in steps:
            return steps[pend["step"]], pend.get("kind", "gate")
        for s in self.company.pipeline:
            if self.store.step_status(pid, s.id) == "awaiting_approval":
                return s, "gate"
        raise ValueError(f"Dự án #{pid} không có bước nào đang chờ duyệt")

    @staticmethod
    def _attempt(ctx: dict, step: Step) -> int:
        return len(ctx["history"].get(step.id, [])) + 1

    def _rename_folder(self, pid: int, folder: Path, title: str) -> Path:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})_", folder.name)
        date = m.group(1) if m else f"{self.clock():%Y-%m-%d}"
        name = f"{date}_{slugify(title)}"
        if folder.name == name:
            return folder
        target = _unique_dir(folder.parent / name)
        try:
            folder.rename(target)
        except OSError as e:
            self._log(pid, "engine", f"Không đổi tên được thư mục dự án: {e}")
            return folder
        return target


def _unique_dir(path: Path) -> Path:
    if not (path.exists() or path.is_symlink()):
        return path
    i = 2
    while True:
        candidate = path.parent / f"{path.name}-{i}"
        if not (candidate.exists() or candidate.is_symlink()):
            return candidate
        i += 1


def _short_name(name: str) -> str:
    return name[6:] if name.lower().startswith("phòng ") else name


def _read(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""
