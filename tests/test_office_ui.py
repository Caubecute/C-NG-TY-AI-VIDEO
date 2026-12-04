"""Trang Văn phòng 3D chạy thật trong Chrome không giao diện (Playwright)."""
import os
import re
import urllib.request

from congty.store import WorkerState

from test_web_ui import ROOT, browser, sync_api, ui  # noqa: F401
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



def _wait_scene(page):
    expect(page.locator(".vp-nhan-phong")).not_to_have_count(0, timeout=8000)


def test_office_labels_and_rooms(ui):
    page = _open_office(ui)
    _wait_scene(page)
    snap = page.evaluate("fetch('/api/trang-thai').then(r => r.json())")
    ids = [r["id"] for r in snap["office"]["rooms"]]
    for rid in ids:
        expect(page.locator(f".vp-nhan-phong[data-room='{rid}']")).to_have_count(1)
    expect(page.locator(".vp-nhan-phong[data-room='ceo']")).to_contain_text("Phòng họp CEO")
    gem = page.locator(".vp-nhan-tho[data-worker='gemini1']")
    expect(gem).to_contain_text("đang làm")
    expect(gem).to_contain_text("<b>x</b>")
    assert gem.locator("b").count() == 0  # chữ AI viết không thành thẻ HTML
    expect(page.locator(".vp-nhan-tho[data-worker='chatgpt1']")).to_contain_text("hết hạn mức tới 18:06")
    expect(page.locator(".vp-nhan-tho[data-worker='claude1']")).to_have_attribute("data-room", "ceo")
    expect(page.locator(".vp-nhan-phong[data-room='y_tuong']")).to_contain_text("!")
    expect(page.locator(".vp-nhan-phong[data-room='content']")).not_to_contain_text("!")
    # gemini "đang làm" cho dự án không thuộc công ty này: đứng ở Góc nghỉ nhưng phòng không sáng đèn
    expect(page.locator(".vp-nhan-tho[data-worker='gemini1']")).to_have_attribute("data-room", "nghi")
    expect(page.locator(".vp-nhan-phong[data-room='nghi']")).not_to_have_class(re.compile("vp-sang"))
    assert not ui.errors, ui.errors


def test_office_worker_moves(ui):
    page = _open_office(ui)
    _wait_scene(page)
    gem = page.locator(".vp-nhan-tho[data-worker='gemini1']")
    ts = ui.clock().timestamp()
    ui.store.save_worker_state(WorkerState("gemini1", [], None, ui.pid, "Phòng Ý tưởng: a", ts))
    expect(gem).to_have_attribute("data-room", "y_tuong", timeout=6000)
    ui.store.save_worker_state(WorkerState("gemini1", [], None, None))
    expect(gem).to_have_attribute("data-room", "nghi", timeout=6000)
    expect(gem).to_contain_text("rảnh tay")


def test_office_worker_card(ui):
    page = _open_office(ui)
    _wait_scene(page)
    page.click(".vp-nhan-tho[data-worker='gemini1']")
    card = page.locator("#vp-the")
    expect(card).to_be_visible()
    expect(card).to_contain_text("<b>x</b>")
    expect(card).to_contain_text("5 giờ")
    expect(card).to_contain_text("ước tính")
    page.keyboard.press("Escape")
    expect(card).to_be_hidden()


def test_office_room_card_opens_detail(ui):
    page = _open_office(ui)
    _wait_scene(page)
    page.click(".vp-nhan-phong[data-room='y_tuong']")
    card = page.locator("#vp-the")
    expect(card).to_be_visible()
    title = ui.store.get_project(ui.pid).title or ui.store.get_project(ui.pid).request
    item = card.locator("button.vp-du-an")
    expect(item).to_have_count(1)
    expect(item).to_contain_text(title[:20])
    assert card.locator("script").count() == 0
    item.click()
    expect(page.locator("#chi-tiet")).to_be_visible(timeout=5000)
    page.click("#chi-tiet-dong")
    page.click(".vp-nhan-phong[data-room='nghi']")
    expect(card).to_contain_text("Chưa có dự án")
    page.mouse.click(5, 300)  # bấm ra ngoài thẻ
    expect(card).to_be_hidden()


LAYOUT_JS = """async () => {
  const m = await import('/static/office.js');
  const mk = (n) => [{id: 'ceo', name: 'C', kind: 'ceo'},
    ...Array.from({length: n}, (_, i) => ({id: 'p' + i, name: 'P' + i, kind: 'dept'})),
    {id: 'nghi', name: 'N', kind: 'lounge'}];
  const overlap = (a, b) => Math.abs(a.x - b.x) * 2 < a.w + b.w && Math.abs(a.z - b.z) * 2 < a.d + b.d;
  const res = {};
  for (const input of [[{id: 'x', name: 'X', kind: 'dept'}], mk(7), mk(2)]) {
    const a = m.layoutRooms(input), b = m.layoutRooms(input);
    let bad = false;
    for (let i = 0; i < a.length; i++) for (let j = i + 1; j < a.length; j++) if (overlap(a[i], a[j])) bad = true;
    res[input.length] = {n: a.length, same: JSON.stringify(a) === JSON.stringify(b), bad,
                         ids: a.map((r) => r.id).join(',') === input.map((r) => r.id).join(',')};
  }
  const r = m.layoutRooms(mk(4))[1];
  const seats = [0, 1, 2, 3, 4, 5].map((i) => m.seatFor(r, i));
  res.seatsInside = seats.every((s) => Math.abs(s.x - r.x) < r.w / 2 && Math.abs(s.z - r.z) < r.d / 2);
  res.seatsDistinct = new Set(seats.map((s) => s.x.toFixed(2) + ',' + s.z.toFixed(2))).size === 6;
  return res;
}"""


def test_office_layout_pure(ui):
    page = ui.page
    page.goto(ui.url)
    res = page.evaluate(LAYOUT_JS)
    for n in ("1", "9", "4"):
        assert res[n]["same"] and not res[n]["bad"] and res[n]["ids"], (n, res[n])
    assert res["seatsInside"] and res["seatsDistinct"]


def test_office_update_idempotent(ui):
    page = _open_office(ui)
    _wait_scene(page)
    page.wait_for_timeout(2000)  # để nhân vật đi xong
    res = page.evaluate("""async () => {
      const m = await import('/static/office.js');
      const snap = await (await fetch('/api/trang-thai')).json();
      const a = JSON.stringify(m.debugState());
      m.update(snap); m.update(snap);
      const b = JSON.stringify(m.debugState());
      return [a, b];
    }""")
    assert res[0] == res[1]
    assert '"gemini1"' in res[0]


def test_office_screenshot(ui):
    """Ảnh cho HUONG_DAN (chỉ chụp khi CONGTY_SCREENSHOT=1); luôn kiểm tra cảnh có vẽ."""
    page = _open_office(ui)
    _wait_scene(page)
    ts = ui.clock().timestamp()
    ui.store.save_worker_state(WorkerState("claude1", [], None, ui.pid, "Duyệt Phòng Ý tưởng: a", ts - 40))
    expect(page.locator(".vp-nhan-tho[data-worker='claude1']")).to_have_attribute(
        "data-room", "y_tuong", timeout=6000)
    page.wait_for_timeout(2200)
    lit = page.evaluate("""() => {
      const c = document.querySelector('#vp-canh canvas');
      const g = c.getContext('webgl2') || c.getContext('webgl');
      return !!g;
    }""")
    assert lit
    if os.environ.get("CONGTY_SCREENSHOT") == "1":
        out = ROOT / "docs" / "screenshots" / "van-phong.png"
        page.screenshot(path=str(out))


def test_office_card_keeps_focus_across_polls(ui):
    page = _open_office(ui)
    _wait_scene(page)
    page.click(".vp-nhan-phong[data-room='y_tuong']")
    page.locator("#vp-the button.vp-du-an").focus()
    page.wait_for_timeout(4500)  # hơn hai lần làm mới
    assert page.evaluate("document.activeElement.classList.contains('vp-du-an')")


def test_office_quick_assign_uses_default_mode_on_direct_load(ui):
    ui.store.set_setting("default_mode", "auto")
    page = ui.page
    page.goto(ui.url + "#van-phong")
    _wait_scene(page)
    expect(page.locator("#vp-che-do")).to_have_value("auto")


def test_office_seat_sticks_when_others_leave(ui):
    page = _open_office(ui)
    _wait_scene(page)
    state = "async () => (await import('/static/office.js')).debugState()"
    before = page.evaluate(state)["gemini1"]
    assert before["room"] == "nghi"
    ts = ui.clock().timestamp()
    ui.store.save_worker_state(WorkerState("chatgpt1", [], None, ui.pid, "Phòng Ý tưởng: a", ts))
    expect(page.locator(".vp-nhan-tho[data-worker='chatgpt1']")).to_have_attribute(
        "data-room", "y_tuong", timeout=6000)
    assert page.evaluate(state)["gemini1"] == before
