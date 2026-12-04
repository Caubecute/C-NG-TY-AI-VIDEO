# Đợt 3 — Văn phòng 3D

## 1. Mục đích

Chủ dự án muốn có văn phòng ảo 3D giống "hình 2" đã gửi lúc đầu. Đây là cách nhìn thứ hai của cùng công ty, bên cạnh sơ đồ 2D (hình 1).

Hình 2 gồm:
- văn phòng chia theo phòng ban;
- phòng họp của CEO;
- nhật ký chạy trực tiếp;
- ô giao việc nhanh cho CEO.

Thiết kế gốc (`2026-12-03-cong-ty-video-ai-design.md`) đã chốt: 3D dùng chung dữ liệu với 2D, làm ở đợt 3. Khi được hỏi văn phòng dùng để làm gì, chủ dự án trả lời "oke", tức là cứ làm theo hình 2. Vì vậy mọi chi tiết dưới đây là **quyết định của Claude**, chủ dự án sửa được.

## 2. Mục tiêu, không làm, thất bại

**Mục tiêu**
- Có trang **Văn phòng** (`#van-phong`) trong thanh chọn trang, ngay sau Tổng quan.
- Văn phòng 3D hiển thị **trạng thái thật**:
  - mỗi AI đứng đúng phòng đang làm, bong bóng ghi việc và thời gian;
  - AI rảnh ngồi Góc nghỉ;
  - AI hết hạn mức thì ngủ, ghi giờ mở lại;
  - phòng có việc sáng đèn;
  - phòng có dự án chờ duyệt hiện dấu "!".
- Phòng xếp tự động từ file cấu hình công ty, để công ty khác cũng dùng được.
- Khung bên cạnh có **nhật ký sống** và **ô giao việc nhanh**. Ô này dùng đúng đường giao việc hiện có.
- Mượt: chỉ vẽ khi trang Văn phòng đang mở và tab đang hiện. Thư viện 3D chỉ tải khi mở trang này.

**Không làm**
- Sửa lõi công ty (engine, store) hay luồng duyệt.
- Duyệt bài ngay trong cảnh 3D. Phần duyệt vẫn ở Tổng quan; văn phòng có lối tắt sang đó.
- Mô hình 3D tải từ ngoài, âm thanh, nhân vật tùy chỉnh.
- Dùng CDN hay bất cứ thứ gì cần internet.

**Thất bại dù vẫn chạy**
- Trang Tổng quan chậm đi vì phải tải thư viện 3D.
- Máy nóng, quạt kêu vì cảnh vẽ liên tục khi không ai xem.
- Nhân vật đứng sai phòng so với việc thật, hoặc giật/nhảy mỗi 2 giây khi dữ liệu cập nhật.
- Máy không hỗ trợ 3D mà trang trắng trơn, không báo gì.
- Chữ tiếng Việt mờ hay vỡ dấu trong cảnh.
- Nội dung do AI viết (tên truyện, việc đang làm) chèn được mã vào trang.

## 3. Ràng buộc

- Trang điều khiển chạy offline trên `127.0.0.1`. Không tải gì từ ngoài.
- three.js **r179** (giấy phép MIT) để sẵn trong `src/congty/web/static/`:
  - `three.module.min.js`, `three.core.min.js`, kèm `three-LICENSE.txt`;
  - `OrbitControls.js` lấy từ `examples/jsm/controls`, sửa dòng `from 'three'` thành `from './three.module.min.js'`.
- Máy chủ chỉ phục vụ tệp phẳng trong `static/` (không có thư mục con), nên các tệp đặt phẳng.
- Không thêm gói Python. Test vẫn chạy bằng pytest và Playwright với Chrome.
- Mọi chữ do người hoặc AI viết chỉ đưa vào trang qua `textContent`, không bao giờ qua `innerHTML`.

## 4. Các cách đã cân nhắc

| Cách | Đánh đổi | Kết quả |
|---|---|---|
| **three.js (WebGL) để sẵn trong code** | 3D thật: xoay, phóng to, có ánh sáng, giống hình 2 nhất. Thêm khoảng 720 KB tệp tĩnh, tải lười. | **Chọn** |
| CSS 3D transform, không thư viện | Không thêm tệp, chữ nét. Nhưng khó làm phòng, đồ đạc, nhân vật đi lại cho ra dáng 3D; xoay nhiều góc dễ lỗi xếp lớp. | Loại |
| Canvas 2D nhìn chéo (isometric giả 3D) | Nhẹ. Nhưng không xoay được, tự vẽ mọi thứ, trông kiểu game cũ. | Loại |

## 5. Thiết kế

### 5.1 Dữ liệu (máy chủ)

`snapshot()` thêm khóa `office`. Phần này tính ở Python để test được bằng pytest:

```json
"office": {
  "rooms": [
    {"id": "ceo",  "name": "Phòng họp CEO", "kind": "ceo"},
    {"id": "y_tuong", "name": "Phòng Ý tưởng", "kind": "dept"},
    "... các phòng ban theo thứ tự xuất hiện đầu tiên trong pipeline ...",
    {"id": "video", "name": "Xưởng video", "kind": "tool"},
    {"id": "nghi", "name": "Góc nghỉ", "kind": "lounge"}
  ],
  "worker_rooms": {"claude1": "ceo", "chatgpt1": "content", "gemini1": "nghi"},
  "projects": [{"id": 7, "title": "…", "room": "content", "waiting": false}]
}
```

**Phòng**
- Bước `ai` của pipeline: phòng của phòng ban đó, `id` = id phòng ban, `name` = tên phòng ban. Nhiều bước cùng phòng ban thì chung một phòng.
- Bước `tool`: `id` = id bước. Tên lấy từ bảng `TOOL_ROOM_NAMES = {"video": "Xưởng video"}` theo tên plugin; không có trong bảng thì lấy id bước.
- Phòng ban có trong cấu hình nhưng không có bước nào dùng thì vẫn có phòng, xếp sau các phòng của pipeline.
- `ceo` luôn đứng đầu, `nghi` luôn đứng cuối. Nếu id của phòng ban hoặc bước trùng `ceo` hay `nghi`, phòng đó được thêm hậu tố `_2` để không đè.

**Bước hiện tại của dự án:** là bước đầu tiên trong pipeline mà trạng thái mới nhất không thuộc `DONE_AI`, giống cách `_run_pipeline` duyệt. Hàm: `current_step(engine, pid) -> Step | None`.

**Phòng của từng thợ**
- `dang_lam` và `busy_project` là dự án của công ty này: thợ ở phòng của bước hiện tại của dự án đó. Trưởng nhóm đang chấm bài cũng đi sang phòng đó.
- Còn lại thì thợ ở phòng nhà:
  - trưởng nhóm ở `ceo`, kể cả khi rảnh hay hết hạn mức;
  - các thợ khác ở `nghi`.
- Các trường hợp tính vào "còn lại": rảnh; hết hạn mức; đang làm cho công ty khác; không xác định được phòng.

**Dự án:** chỉ lấy dự án ở trạng thái `running`, `awaiting_approval`, `waiting_quota` hoặc `error`, tối đa 50 dự án mới nhất.
- `room` = phòng của bước hiện tại. Không xác định được thì lấy `ceo`.
- `waiting` = trạng thái là `awaiting_approval`.

### 5.2 Trang Văn phòng (trình duyệt)

**Bố cục**
- Bên trái là khung cảnh 3D, chiếm phần lớn.
- Bên phải là cột rộng khoảng 340 px gồm:
  - **Giao việc nhanh**: ô nhập yêu cầu, chọn chế độ, nút Giao. Dùng chung API với hộp "+ Giao việc mới".
  - Lối tắt "N dự án chờ duyệt → Tổng quan", chỉ hiện khi N > 0.
  - **Nhật ký sống**: 50 sự kiện mới nhất, cùng dữ liệu nhật ký ở Tổng quan.
- Màn hẹp (dưới 900 px): cột phải xuống dưới khung cảnh.

**Cảnh**
- Kiểu low-poly, ánh sáng ấm, sàn văn phòng.
- Camera nhìn chéo từ trên xuống. OrbitControls cho xoay ngang, nghiêng trong giới hạn (không lật xuống dưới sàn) và phóng to/thu nhỏ trong giới hạn. Có nút "Về góc nhìn ban đầu".
- Phòng xếp theo lưới tự động, theo thứ tự `rooms`:
  - Phòng họp CEO to hơn, ở hàng đầu, giữa.
  - Các phòng ban và xưởng chia đều 2 hàng phía dưới.
  - Góc nghỉ ở cuối.
  - Bố cục phải xác định được: cùng danh sách phòng luôn ra cùng vị trí.
- Mỗi phòng có:
  - sàn màu riêng nhạt, tường thấp, cửa;
  - bàn làm việc;
  - phòng họp có bàn họp dài, Góc nghỉ có ghế sofa.
  - Phòng có thợ đang làm thì sáng đèn (sàn sáng hơn kèm đèn điểm). Phòng có dự án chờ duyệt có dấu "!" nổi.
- Mỗi thợ là một nhân vật low-poly (thân + đầu) màu theo loại:
  - Claude: cam đất;
  - ChatGPT/Codex: xanh lá;
  - Gemini: xanh dương.
- Hành vi nhân vật:
  - Đổi phòng thì **đi bộ** tới vị trí mới trong khoảng 1,5 giây. Dữ liệu cập nhật mà phòng không đổi thì đứng yên, không nhảy.
  - Đang làm thì nhún nhẹ ở bàn.
  - Hết hạn mức thì nằm/ngả và mờ đi.
  - Nhiều thợ cùng phòng thì mỗi người một chỗ khác nhau, không đứng chồng lên nhau.

**Nhãn chữ**
- Nhãn là phần tử HTML đặt chồng lên cảnh, vị trí chiếu từ 3D ra màn hình, nên chữ tiếng Việt luôn nét.
- Nhãn phòng: tên phòng; số dự án đang ở phòng nếu > 0; dấu "!" chờ duyệt.
- Nhãn nhân vật: tên thợ, trạng thái (đang làm / rảnh tay / hết hạn mức tới HH:MM), việc đang làm (cắt 40 ký tự) và thời gian chạy.
- Nhãn là `<button>`, dùng được bằng bàn phím. Nhãn bị che ra sau camera thì ẩn.

**Bấm vào nhãn**
- Nhãn nhân vật: mở thẻ nổi ghi trạng thái, việc đang làm, thanh hạn mức 5 giờ và tuần (ước tính), các phòng ban thợ đó thuộc về.
- Nhãn phòng: thẻ nổi liệt kê dự án đang ở phòng. Bấm một dự án thì mở ngăn chi tiết dự án có sẵn (`openDetail`).
- Esc hoặc bấm ra ngoài thì đóng thẻ.

**Mượt và tiết kiệm**
- `office.js` là ES module, chỉ được `import()` lần đầu mở trang Văn phòng.
- Vòng vẽ chỉ chạy khi trang Văn phòng đang hiện và `document.visibilityState === "visible"`. Rời trang thì dừng hẳn.
- Tỉ lệ điểm ảnh tối đa 2. Kích thước theo `ResizeObserver`.
- `prefers-reduced-motion`: không đi bộ (đặt thẳng vào chỗ), không nhún.

**Không có 3D:** không tạo được WebGL hoặc tải module lỗi thì khung cảnh hiện thông báo "Máy/trình duyệt này không hiển thị được 3D" kèm liên kết về Tổng quan. Cột phải (giao việc, nhật ký) vẫn chạy bình thường.

### 5.3 Ghép với app.js

`app.js` vẫn là script thường. Trang `van-phong` được thêm vào `PAGES`.

Lần đầu vào trang, app.js gọi `import("/static/office.js")`. Module xuất:
- `mount(container, hooks)`, với `hooks = {openDetail, gotoApprovals}`;
- `update(snap)`, gọi mỗi lần thăm dò khi đã mount, kể cả khi đang ẩn, để lúc mở lại đúng ngay;
- `setActive(bool)`.

Logic thuần (bố cục phòng, chỗ đứng trong phòng) xuất thêm `layoutRooms(rooms)` và `seatFor(roomRect, index)`, để test gọi trực tiếp trong trình duyệt.

## 6. Kiểm thử

- pytest `tests/test_snapshot_office.py`:
  - thứ tự phòng, gồm phòng ban không dùng và trường hợp id trùng `ceo`/`nghi`;
  - phòng của thợ: đang làm, rảnh, hết hạn mức, trưởng nhóm chấm bài, đang làm cho công ty khác;
  - phòng của dự án, cờ `waiting`, bỏ qua dự án đã xong hoặc đã bỏ.
- Playwright `tests/test_office_ui.py`:
  - trang tải không lỗi console;
  - nhãn phòng và nhãn nhân vật hiện đúng chữ (kể cả chữ có `<script>` hiện ra dạng chữ);
  - đổi trạng thái thợ thì nhãn đổi phòng;
  - bấm nhãn phòng → bấm dự án → mở ngăn chi tiết;
  - giao việc nhanh tạo dự án;
  - chặn WebGL thì hiện thông báo dự phòng, cột phải vẫn chạy;
  - Tổng quan không tải `three.module.min.js`;
  - `layoutRooms` xác định được và không có hai phòng đè nhau.
- Chụp ảnh `docs/screenshots/van-phong.png` cho hướng dẫn, thêm mục "Văn phòng" vào HUONG_DAN.md.

## 7. Để lại cho người làm

Màu sắc cụ thể, kích thước phòng, hình dáng đồ đạc, đường đi của nhân vật (đi thẳng là được), kiểu chữ nhãn: miễn hợp với giao diện hiện có và các ràng buộc trên.
