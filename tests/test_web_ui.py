"""Bảng điều khiển 2D chạy thật trong Chrome không giao diện (Playwright)."""
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from congty.store import WorkerState
from congty.web.server import make_server, start_in_thread
from test_engine import env  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
CHROME = "/usr/bin/google-chrome"
IDEAS_3 = """1. **Ngôi nhà bỏ hoang**
   - Tóm tắt: Một ngôi nhà không ai dám vào.
2. **Chiếc gương cổ**
   - Tóm tắt: Gương phản chiếu người đã chết.
3. **Cây đa đầu làng**
   - Tóm tắt: Tiếng khóc dưới gốc đa mỗi đêm rằm.
"""


@pytest.fixture
def browser():
    with sync_api.sync_playwright() as p:
        try:
            kw = {"executable_path": CHROME} if Path(CHROME).exists() else {}
            b = p.chromium.launch(**kw)
        except Exception as exc:  # không có Chrome → bỏ qua, không làm đỏ cả bộ test
            pytest.skip(f"Không mở được Chrome: {exc}")
        yield b
        b.close()


@pytest.fixture
def ui(env, browser):
    now = env.clock().timestamp()
    pid = env.engine.start("Truyện ma <script>alert(1)</script> & “làng quê”", "step")
    env.engine.advance(pid)
    p = env.store.get_project(pid)
    assert p.status == "awaiting_approval"
    (Path(p.folder) / "y_tuong.md").write_text(IDEAS_3, encoding="utf-8")
    env.pid = pid
    env.store.save_worker_state(WorkerState(
        "gemini1", [now - 300, now - 900], None, 7, "Phòng Content: <b>x</b>", now - 151))
    env.store.save_worker_state(WorkerState(
        "chatgpt1", [now - 100, now - 200], datetime(2026, 12, 3, 18, 6).timestamp(), None))

    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock)
    start_in_thread(server)
    env.server = server
    env.url = f"http://127.0.0.1:{server.server_address[1]}/"
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    env.errors = []
    page.on("console", lambda m: env.errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda exc: env.errors.append(f"pageerror: {exc}"))
    env.page = page
    env.stopped = False
    yield env
    page.close()
    if not env.stopped:
        server.shutdown()
        server.server_close()


def test_dashboard_renders_and_acts(ui):
    page = ui.page
    page.goto(ui.url)
    leader = page.locator("#truong-nhom")
    sync_api.expect(leader).to_contain_text("Trưởng nhóm", timeout=5000)
    sync_api.expect(page.locator(".the-tho", has_text="hết hạn mức tới 18:06")).to_have_count(1)
    sync_api.expect(page.locator(".the-tho", has_text="đang làm")).to_have_count(1)
    bars = page.locator(".thanh-han-muc")
    assert bars.count() >= 4
    assert "%" in bars.first.inner_text() and "5 giờ" in page.inner_text("#so-do")
    assert "ước tính" in page.inner_text("#so-do")
    # công ty và bộ đếm trên thanh trên
    assert "Công ty Video AI" in page.inner_text("header")

    # đường nối thợ đang làm + nhãn việc hiển thị nguyên văn (không thành thẻ HTML)
    path = page.locator("svg#duong-noi path.lien-ket[data-to='gemini1'][data-state='giao']")
    sync_api.expect(path).to_have_count(1)
    assert path.get_attribute("d").startswith("M")
    label = page.locator("svg#duong-noi .nhan[data-to='gemini1']")
    assert "<b>x</b>" in label.text_content()
    assert page.locator("svg#duong-noi b").count() == 0
    assert page.locator("b", has_text="x").count() == 0
    # tiêu đề có ký tự HTML hiện thành chữ
    assert "<script>alert(1)</script>" in page.inner_text("#du-an")
    assert page.locator("#du-an script").count() == 0

    # vẽ lại khi đổi cỡ cửa sổ
    d_before = path.get_attribute("d")
    page.set_viewport_size({"width": 1200, "height": 900})
    page.wait_for_function(
        "d => document.querySelector(\"svg#duong-noi path.lien-ket[data-to='gemini1']\")"
        ".getAttribute('d') !== d", arg=d_before, timeout=5000)
    page.set_viewport_size({"width": 1440, "height": 900})

    # chờ duyệt: 3 ý tưởng, mỗi ý một nút Chọn
    box = page.locator("#cho-duyet")
    sync_api.expect(box).to_be_visible()
    ideas = box.locator(".y-tuong")
    sync_api.expect(ideas).to_have_count(3)
    assert "Chiếc gương cổ" in ideas.nth(1).inner_text()

    if os.environ.get("CONGTY_SCREENSHOT") == "1":
        out = ROOT / "docs" / "screenshots" / "dashboard.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(300)
        page.screenshot(path=str(out))

    with page.expect_response(lambda r: r.url.endswith("/api/duyet")) as resp:
        ideas.nth(1).get_by_role("button", name="Chọn").click()
    assert resp.value.status == 200
    assert ui.store.get_project(ui.pid).status == "running"
    sync_api.expect(box).to_be_hidden(timeout=5000)
    assert ui.errors == []

    # mất kết nối → băng đỏ, vẫn thử lại
    ui.server.shutdown()
    ui.server.server_close()
    ui.stopped = True
    banner = page.locator("#mat-ket-noi")
    sync_api.expect(banner).to_be_visible(timeout=5000)
    sync_api.expect(banner).to_contain_text("Mất kết nối với phuc-vu")
    time.sleep(2.5)
    # trình duyệt tự ghi "Failed to load resource" khi máy chủ tắt; không được có lỗi JS
    assert [e for e in ui.errors if "Failed to load resource" not in e] == []


def test_new_task_modal_and_detail_panel(ui):
    page = ui.page
    page.goto(ui.url)
    sync_api.expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm", timeout=5000)
    page.get_by_role("button", name="+ Giao việc mới").click()
    dlg = page.locator("#hop-giao")
    sync_api.expect(dlg).to_be_visible()
    assert dlg.locator("select").input_value() == "step"
    dlg.locator("textarea").fill("Truyện cười <i>ngắn</i>")
    dlg.locator("select").select_option("auto")
    with page.expect_response(lambda r: r.url.endswith("/api/giao")) as resp:
        dlg.get_by_role("button", name="Giao", exact=True).click()
    assert resp.value.status == 200
    sync_api.expect(dlg).to_be_hidden()
    new = [p for p in ui.store.list_projects() if p.request == "Truyện cười <i>ngắn</i>"]
    assert len(new) == 1 and new[0].mode == "auto"
    sync_api.expect(page.locator("#du-an")).to_contain_text("Truyện cười <i>ngắn</i>",
                                                            timeout=5000)

    # lỗi từ máy chủ hiện thành thông báo
    page.get_by_role("button", name="+ Giao việc mới").click()
    dlg.locator("textarea").fill("   ")
    dlg.get_by_role("button", name="Giao", exact=True).click()
    sync_api.expect(page.locator("#thong-bao")).to_contain_text("không được để trống")
    dlg.get_by_role("button", name="Hủy").click()

    # chi tiết dự án: danh sách tệp có liên kết /tep/
    row = page.locator(".du-an-dong", has_text=f"#{ui.pid}")
    row.get_by_role("button", name="Chi tiết").click()
    panel = page.locator("#chi-tiet")
    sync_api.expect(panel).to_be_visible()
    link = panel.locator("a", has_text="y_tuong.md")
    sync_api.expect(link).to_have_count(1)
    assert link.get_attribute("href") == f"/tep/{ui.pid}/y_tuong.md"

    # đổi chế độ mặc định từ thanh trên
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")):
        page.locator("#che-do-mac-dinh").select_option("final")
    assert ui.store.get_setting("default_mode") == "final"
    # chỉ chấp nhận dòng 400 do yêu cầu trống ở trên (trình duyệt tự ghi), không lỗi JS
    assert [e for e in ui.errors if "status of 400" not in e] == []


def test_error_project_can_be_dropped_with_second_click(ui):
    """Dự án lỗi có nút Bỏ; không dùng hộp thoại trình duyệt: bấm lần hai trong 3 s mới bỏ."""
    page = ui.page
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    bad = ui.engine.start("Truyện lỗi", "auto")
    ui.store.set_project(bad, status="error", error="hỏng")
    page.goto(ui.url)
    row = page.locator(".du-an-dong", has_text=f"#{bad}")
    btn = row.get_by_role("button", name="Bỏ", exact=True)
    sync_api.expect(btn).to_have_count(1, timeout=5000)
    # dự án không lỗi (đang chờ duyệt) không có nút Bỏ trên dòng dự án
    other = page.locator(".du-an-dong", has_text=f"#{ui.pid}")
    assert other.get_by_role("button", name="Bỏ", exact=True).count() == 0

    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.url.endswith("/api/bo") else None)
    btn.click()
    armed = row.get_by_role("button", name="Bấm lần nữa để bỏ")
    sync_api.expect(armed).to_have_count(1)
    page.wait_for_timeout(300)
    assert posts == [] and ui.store.get_project(bad).status == "error"
    # quá 3 s thì trở lại như cũ
    sync_api.expect(row.get_by_role("button", name="Bỏ", exact=True)).to_have_count(1,
                                                                                  timeout=4500)
    assert posts == []
    row.get_by_role("button", name="Bỏ", exact=True).click()
    with page.expect_response(lambda r: r.url.endswith("/api/bo")) as resp:
        row.get_by_role("button", name="Bấm lần nữa để bỏ").click()
    assert resp.value.status == 200
    assert ui.store.get_project(bad).status == "dropped"
    sync_api.expect(page.locator(".du-an-dong", has_text=f"#{bad}")
                    .locator(".tt-dropped")).to_have_count(1, timeout=5000)

    # thẻ chờ duyệt: Bỏ cũng theo kiểu bấm hai lần, không hộp thoại
    card = page.locator("#cho-duyet")
    sync_api.expect(card).to_be_visible()
    card.get_by_role("button", name="Bỏ", exact=True).click()
    sync_api.expect(card.get_by_role("button", name="Bấm lần nữa để bỏ")).to_have_count(1)
    assert ui.store.get_project(ui.pid).status == "awaiting_approval"
    with page.expect_response(lambda r: r.url.endswith("/api/bo")):
        card.get_by_role("button", name="Bấm lần nữa để bỏ").click()
    assert ui.store.get_project(ui.pid).status == "dropped"
    assert dialogs == []
    assert ui.errors == []
    assert "confirm(" not in (ROOT / "src/congty/web/static/app.js").read_text(encoding="utf-8")
