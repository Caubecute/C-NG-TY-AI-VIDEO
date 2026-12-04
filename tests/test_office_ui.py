"""Trang Văn phòng 3D chạy thật trong Chrome không giao diện (Playwright)."""
import urllib.request

from test_web_ui import browser, sync_api, ui  # noqa: F401
from test_engine import env  # noqa: F401

expect = sync_api.expect
NO_WEBGL = """
(() => {
  const orig = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
    if (String(kind).startsWith("webgl")) return null;
    return orig.call(this, kind, ...rest);
  };
})();
"""


def _requests(page):
    seen = []
    page.on("request", lambda r: seen.append(r.url))
    return seen


def _open_office(ui):
    page = ui.page
    page.goto(ui.url)
    expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm", timeout=5000)
    page.click(".trang-nav a[data-trang=van-phong]")
    expect(page.locator("#trang-van-phong")).to_be_visible()
    return page


def test_office_page_loads_lazily(ui):
    seen = _requests(ui.page)
    page = ui.page
    page.goto(ui.url)
    expect(page.locator("#truong-nhom")).to_contain_text("Trưởng nhóm", timeout=5000)
    page.wait_for_timeout(300)
    assert not any(u.endswith("three.module.min.js") for u in seen)
    page.click(".trang-nav a[data-trang=van-phong]")
    expect(page.locator("#vp-canh canvas")).to_have_count(1, timeout=8000)
    assert any(u.endswith("three.module.min.js") for u in seen)
    assert page.url.endswith("#van-phong")
    assert not ui.errors, ui.errors


def test_office_quick_assign(ui):
    page = _open_office(ui)
    before = len(ui.store.list_projects())
    page.fill("#vp-yeu-cau", "Truyện ma cây gạo")
    page.click("#vp-giao button[type=submit]")
    expect(page.locator("#thong-bao")).to_contain_text("Đã giao việc", timeout=5000)
    assert len(ui.store.list_projects()) == before + 1
    assert page.input_value("#vp-yeu-cau") == ""
    expect(page.locator("#vp-nhat-ky")).to_contain_text("Truyện ma cây gạo", timeout=5000)


def test_office_approvals_shortcut(ui):
    page = _open_office(ui)
    link = page.locator("#vp-cho-duyet")
    expect(link).to_be_visible(timeout=5000)
    expect(link).to_contain_text("1 dự án chờ duyệt")
    link.click()
    expect(page.locator("#trang-tong-quan")).to_be_visible()


def test_office_fallback_without_webgl(ui):
    ui.page.add_init_script(NO_WEBGL)
    page = _open_office(ui)
    expect(page.locator("#vp-canh")).to_contain_text(
        "Máy/trình duyệt này không hiển thị được 3D", timeout=8000)
    expect(page.locator("#vp-canh a[href='#tong-quan']")).to_have_count(1)
    page.fill("#vp-yeu-cau", "Vẫn giao được")
    page.click("#vp-giao button[type=submit]")
    expect(page.locator("#thong-bao")).to_contain_text("Đã giao việc", timeout=5000)


def test_static_vendor_served(ui):
    with urllib.request.urlopen(ui.url + "static/OrbitControls.js", timeout=5) as r:
        assert r.status == 200
        assert r.headers["Content-Type"].startswith("text/javascript")
        body = r.read().decode("utf-8")
    assert "./three.module.min.js" in body
    assert "from 'three'" not in body and 'from "three"' not in body
    for name in ("three.module.min.js", "three.core.min.js", "three-LICENSE.txt"):
        with urllib.request.urlopen(ui.url + "static/" + name, timeout=5) as r:
            assert r.status == 200

