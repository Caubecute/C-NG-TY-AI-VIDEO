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


def _polls(page):
    """Đếm số lần làm mới /api/trang-thai đã xong."""
    seen = []
    page.on("response", lambda r: seen.append(1) if r.url.endswith("/api/trang-thai") else None)
    return seen


def _wait_polls(page, seen, n, timeout=10.0):
    start = len(seen)
    end = time.time() + timeout
    while len(seen) < start + n and time.time() < end:
        page.wait_for_timeout(100)
    assert len(seen) >= start + n


def test_edges_not_rebuilt_between_polls(ui):
    """Dữ liệu không đổi thì giữ nguyên phần tử: không nháy, không dựng lại."""
    page = ui.page
    seen = _polls(page)
    page.goto(ui.url)
    path_sel = "svg#duong-noi path.lien-ket[data-to='gemini1']"
    sync_api.expect(page.locator(path_sel)).to_have_count(1, timeout=5000)
    page.evaluate("""() => {
        document.querySelector("svg#duong-noi path.lien-ket[data-to='gemini1']").__giu = 1;
        document.querySelector("svg#duong-noi path.dung[data-to='chatgpt1']").__giu = 1;
        document.querySelector("svg#duong-noi .nhan[data-to='gemini1']").__giu = 1;
        document.querySelector(".the-tho[data-id='gemini1']").__giu = 1;
        document.querySelector(".the-tho[data-id='gemini1'] .thanh-day").__giu = 1;
        document.querySelector("#truong-nhom .trang-thai").__giu = 1;
    }""")
    _wait_polls(page, seen, 2)
    kept = page.evaluate("""() => [
        document.querySelector("svg#duong-noi path.lien-ket[data-to='gemini1']").__giu,
        document.querySelector("svg#duong-noi path.dung[data-to='chatgpt1']").__giu,
        document.querySelector("svg#duong-noi .nhan[data-to='gemini1']").__giu,
        document.querySelector(".the-tho[data-id='gemini1']").__giu,
        document.querySelector(".the-tho[data-id='gemini1'] .thanh-day").__giu,
        document.querySelector("#truong-nhom .trang-thai").__giu]""")
    assert kept == [1, 1, 1, 1, 1, 1]
    assert page.locator(path_sel).count() == 1

    # thợ hết việc → đường giao biến mất, thẻ cũ được cập nhật tại chỗ
    ws = ui.store.worker_state("gemini1")
    ws.busy_project = None
    ws.busy_label = None
    ws.busy_since = None
    ui.store.save_worker_state(ws)
    sync_api.expect(page.locator(path_sel)).to_have_count(0, timeout=5000)
    sync_api.expect(page.locator(".the-tho[data-id='gemini1']")).to_contain_text("rảnh tay")
    assert page.evaluate("document.querySelector(\".the-tho[data-id='gemini1']\").__giu") == 1
    assert page.locator("svg#duong-noi .nhan").count() == 0
    assert ui.errors == []


def test_hung_server_shows_banner(ui, monkeypatch):
    """Máy chủ treo (không trả lời) → sau 5 s bỏ chờ và hiện băng đỏ, nằm ngay dưới thanh trên."""
    from congty.web import server as server_mod
    real = server_mod.snapshot
    release = threading.Event()
    hang = threading.Event()

    def slow(*a, **k):
        if hang.is_set():
            release.wait(8)
        return real(*a, **k)
    monkeypatch.setattr(server_mod, "snapshot", slow)
    page = ui.page
    page.set_viewport_size({"width": 1280, "height": 500})
    page.goto(ui.url)
    sync_api.expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm", timeout=5000)
    banner = page.locator("#mat-ket-noi")
    assert banner.is_hidden()
    with page.expect_request(lambda r: r.url.endswith("/api/trang-thai"), timeout=5000):
        hang.set()
    t0 = time.time()
    sync_api.expect(banner).to_be_visible(timeout=7000)
    assert 4.0 < time.time() - t0 < 7.0
    # cuộn xuống: băng đỏ không bị thanh trên che
    page.mouse.wheel(0, 600)
    page.wait_for_timeout(300)
    head = page.locator("header").bounding_box()
    box = banner.bounding_box()
    assert page.evaluate("window.scrollY") > 0
    assert box["y"] >= head["y"] + head["height"] - 1
    assert box["y"] <= head["y"] + head["height"] + 2
    # máy chủ hết treo → băng đỏ tự tắt
    release.set()
    hang.clear()
    sync_api.expect(banner).to_be_hidden(timeout=6000)


def test_nav_tabs(ui):
    page = ui.page
    page.goto(ui.url)
    nav = page.locator("nav.trang-nav")
    names = [t.strip() for t in nav.locator("a").all_inner_texts()]
    assert names == ["Tổng quan", "Đăng bài", "Tài khoản", "Cài đặt"]
    sync_api.expect(page.locator("#trang-tong-quan")).to_be_visible(timeout=5000)
    sync_api.expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm")
    assert nav.locator("a[aria-current='page']").inner_text().strip() == "Tổng quan"
    for name, slug in (("Đăng bài", "dang-bai"), ("Tài khoản", "tai-khoan")):
        nav.get_by_role("link", name=name).click()
        page.wait_for_url(f"**#{slug}")
        pg = page.locator(f"#trang-{slug}")
        sync_api.expect(pg).to_be_visible()
        sync_api.expect(pg).to_contain_text("Sẽ có ở bước sau")
        sync_api.expect(page.locator("#trang-tong-quan")).to_be_hidden()
        assert nav.locator("a[aria-current='page']").inner_text().strip() == name
    nav.get_by_role("link", name="Cài đặt").click()
    sync_api.expect(page.locator("#trang-cai-dat")).to_be_visible()
    sync_api.expect(page.locator("#trang-dang-bai")).to_be_hidden()
    # quay lại Tổng quan: đường nối vẽ lại đúng chỗ
    nav.get_by_role("link", name="Tổng quan").click()
    path = page.locator("svg#duong-noi path.lien-ket[data-to='gemini1']")
    sync_api.expect(path).to_have_count(1)
    page.wait_for_function(
        "() => { const p = document.querySelector(\"svg#duong-noi path.lien-ket[data-to='gemini1']\");"
        " const c = document.querySelector(\".the-tho[data-id='gemini1']\");"
        " const a = document.querySelector('#so-do-than').getBoundingClientRect();"
        " const end = p.getAttribute('d').split(' ').pop().split(',').map(Number);"
        " return Math.abs(end[0] - (c.getBoundingClientRect().left - a.left)) < 2; }",
        timeout=5000)
    # mở thẳng bằng địa chỉ có #, và # lạ thì về Tổng quan
    page.goto(ui.url + "#cai-dat")
    sync_api.expect(page.locator("#trang-cai-dat")).to_be_visible(timeout=5000)
    page.goto(ui.url + "#khong-co")
    sync_api.expect(page.locator("#trang-tong-quan")).to_be_visible(timeout=5000)
    assert ui.errors == []


def test_settings_page_saves(ui):
    page = ui.page
    page.goto(ui.url + "#cai-dat")
    pg = page.locator("#trang-cai-dat")
    sync_api.expect(pg).to_be_visible(timeout=5000)
    vol = page.locator("#am-luong-nhac")
    sync_api.expect(vol).to_have_value("-18", timeout=5000)
    sync_api.expect(page.locator("#am-luong-nhac-so")).to_have_text("-18 dB")
    music = page.locator("#nhac-nen")
    sync_api.expect(music).to_be_checked()
    gap = page.locator("#khoang-cach-dang")
    sync_api.expect(gap).to_have_value("3")

    # kéo thanh âm lượng → lưu khi thả
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")) as resp:
        vol.evaluate("""e => { e.value = '-25';
            e.dispatchEvent(new Event('input', {bubbles: true}));
            e.dispatchEvent(new Event('change', {bubbles: true})); }""")
    assert resp.value.status == 200
    assert float(ui.store.get_setting("music_volume_db")) == -25.0
    sync_api.expect(page.locator("#am-luong-nhac-so")).to_have_text("-25 dB")
    with page.expect_response(lambda r: r.url.endswith("/api/trang-thai")) as st:
        pass
    assert st.value.json()["settings"]["music_volume_db"] == -25.0

    # công tắc nhạc nền
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")):
        pg.locator("label", has=music).click()
    assert ui.store.get_setting("music_enabled") == "0"
    sync_api.expect(music).not_to_be_checked()

    # khoảng cách đăng
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")):
        gap.fill("4.5")
        gap.press("Enter")
    assert float(ui.store.get_setting("khoang_cach_dang_gio")) == 4.5

    # giá trị sai → thông báo lỗi, ô trở về giá trị đã lưu
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")) as resp:
        gap.fill("99")
        gap.press("Enter")
    assert resp.value.status == 400
    sync_api.expect(page.locator("#thong-bao")).to_contain_text("0 đến 48")
    sync_api.expect(gap).to_have_value("4.5", timeout=5000)
    assert float(ui.store.get_setting("khoang_cach_dang_gio")) == 4.5
    assert [e for e in ui.errors if "status of 400" not in e] == []


def test_failed_mode_change_restores_server_value(ui, monkeypatch):
    from congty import actions

    def refuse(self, *a, **k):
        raise actions.ActionError("Không lưu được", 409)
    page = ui.page
    page.goto(ui.url)
    mode = page.locator("#che-do-mac-dinh")
    sync_api.expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm", timeout=5000)
    assert mode.input_value() == "step"
    monkeypatch.setattr(actions.Actions, "cai_dat", refuse)
    # máy chủ chậm trả trạng thái: ô chọn phải tự trở về giá trị đã lưu, không chờ lần làm mới
    from congty.web import server as server_mod
    real = server_mod.snapshot
    release = threading.Event()
    monkeypatch.setattr(server_mod, "snapshot",
                        lambda *a, **k: (release.wait(4), real(*a, **k))[1])
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")):
        mode.select_option("auto")
    sync_api.expect(page.locator("#thong-bao")).to_contain_text("Không lưu được")
    sync_api.expect(mode).to_have_value("step", timeout=1500)
    sched = page.locator("#lich")
    assert not sched.is_checked()
    with page.expect_response(lambda r: r.url.endswith("/api/cai-dat")):
        page.locator("label.cong-tac", has=sched).click()
    sync_api.expect(sched).not_to_be_checked(timeout=1500)
    sync_api.expect(page.locator("#lich-chu")).to_have_text("tắt")
    release.set()


def test_armed_drop_survives_rerender(ui):
    """Bấm Bỏ lần một rồi danh sách dự án đổi (dự án khác) → nút vẫn đang chờ bấm lần hai."""
    page = ui.page
    bad = ui.engine.start("Truyện lỗi", "auto")
    ui.store.set_project(bad, status="error", error="hỏng")
    page.goto(ui.url)
    row = page.locator(".du-an-dong", has_text=f"#{bad}")
    sync_api.expect(row.get_by_role("button", name="Bỏ", exact=True)).to_have_count(1,
                                                                                  timeout=5000)
    page.wait_for_timeout(200)
    row.get_by_role("button", name="Bỏ", exact=True).click()
    other = ui.engine.start("Dự án chen ngang", "auto")
    sync_api.expect(page.locator(".du-an-dong", has_text=f"#{other}")).to_have_count(1,
                                                                                    timeout=2500)
    armed = row.get_by_role("button", name="Bấm lần nữa để bỏ")
    sync_api.expect(armed).to_have_count(1, timeout=100)
    with page.expect_response(lambda r: r.url.endswith("/api/bo")):
        armed.click()
    assert ui.store.get_project(bad).status == "dropped"


def test_approval_buttons_stay_disabled_until_card_gone(ui, monkeypatch):
    from congty import actions
    page = ui.page
    page.goto(ui.url)
    card = page.locator(f".duyet-the[data-pid='{ui.pid}']")
    sync_api.expect(card.locator(".y-tuong")).to_have_count(3, timeout=5000)
    # thành công nhưng thẻ chưa biến mất (vòng phục vụ chưa chạy) → nút vẫn khóa
    monkeypatch.setattr(actions.Actions, "duyet", lambda self, *a, **k: {"ok": True})
    with page.expect_response(lambda r: r.url.endswith("/api/duyet")):
        card.get_by_role("button", name="Chọn").first.click()
    page.wait_for_timeout(2500)
    assert card.count() == 1
    assert all(b.is_disabled() for b in card.get_by_role("button").all())
    # lỗi → mở khóa để bấm lại
    page.reload()
    sync_api.expect(card.locator(".y-tuong")).to_have_count(3, timeout=5000)

    def fail(self, *a, **k):
        raise actions.ActionError("Dự án đang bận", 409)
    monkeypatch.setattr(actions.Actions, "duyet", fail)
    with page.expect_response(lambda r: r.url.endswith("/api/duyet")):
        card.get_by_role("button", name="Chọn").first.click()
    sync_api.expect(card.get_by_role("button", name="Chọn").first).to_be_enabled(timeout=3000)


def test_detail_panel_ignores_stale_response(ui):
    page = ui.page
    second = ui.engine.start("Dự án thứ hai", "auto")
    page.goto(ui.url)
    sync_api.expect(page.locator(".du-an-dong", has_text=f"#{second}")).to_have_count(1,
                                                                                     timeout=5000)
    # chi tiết dự án đầu trả lời chậm
    page.evaluate("""pid => { const f = window.fetch;
        window.fetch = (u, o) => String(u).endsWith('/api/du-an/' + pid)
            ? new Promise(r => setTimeout(r, 1200)).then(() => f(u, o)) : f(u, o); }""", ui.pid)
    page.locator(".du-an-dong", has_text=f"#{ui.pid}").get_by_role("button", name="Chi tiết").click()
    page.locator(".du-an-dong", has_text=f"#{second}").get_by_role("button", name="Chi tiết").click()
    title = page.locator("#chi-tiet-tieu-de")
    sync_api.expect(title).to_contain_text("Dự án thứ hai", timeout=3000)
    page.wait_for_timeout(1800)
    sync_api.expect(title).to_contain_text("Dự án thứ hai")
