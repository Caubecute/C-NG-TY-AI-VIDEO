# Thiết kế: Nhạc nền, giao diện mượt, đăng mạng xã hội (Đợt 2b)

Ngày: 2026-12-03 · Xây trên Đợt 1 (lõi + video) và Đợt 2 (bảng điều khiển) đã có ở nhánh `main`.

## 1. Mục đích

Chủ dự án muốn công ty video AI (truyện ma / đọc truyện trên nền gameplay Minecraft) ra video **có nhạc nền**, **bảng điều khiển mượt mà hơn**, và **tự đăng video lên các tài khoản mạng xã hội** do chính chủ dự án kết nối (YouTube, TikTok, Facebook Page, Instagram — đã có tài khoản cả 4, tự làm phần kết nối).

## 2. Mục tiêu, không làm, thất bại

**Mục tiêu**
- Mọi video (bản dài + các phần ngắn) có nhạc nền hợp không khí, nhỏ hơn giọng đọc, tự nhỏ thêm khi có giọng đọc, tăng dần đầu / giảm dần cuối, lặp nếu bài ngắn hơn video.
- Bảng điều khiển không giật: chỉ vẽ lại phần thay đổi; chuyển trạng thái mềm; báo mất kết nối cả khi máy chủ treo.
- Trang **Tài khoản**: thêm / gỡ tài khoản 4 nền tảng qua đăng nhập trên trang của nền tảng (OAuth).
- Khung **Đăng** cho từng dự án xong: chọn tài khoản → đăng; theo dõi trạng thái từng bài; thử lại khi lỗi.
- Chạy theo lịch: tự đăng lên các tài khoản được đánh dấu "tự đăng", các phần ngắn cách nhau (mặc định 3 giờ).

**Không làm**
- Dịch vụ đăng bài trung gian trả phí (đã loại, chủ dự án chọn tự làm).
- Đăng lên trang cá nhân Facebook (nền tảng không cho; chỉ Trang).
- Tự soạn / tạo nhạc bằng AI; tải nhạc từ internet.
- Văn phòng 3D (vẫn là Đợt 3, sau).

**Thất bại dù vẫn chạy**
- Nhạc át giọng đọc, hoặc nhạc có bản quyền khiến video bị tắt tiếng / gỡ.
- Mã quyền (token) tài khoản lộ ra GitHub hoặc thư mục dự án.
- Một nền tảng lỗi làm cả dự án báo lỗi, hoặc đăng trùng một video hai lần.
- Hàng chờ đăng dồn hết một lúc (ví dụ sau khi máy tắt cả ngày).
- Đăng âm thầm thất bại mà chủ dự án không biết.

## 3. Ràng buộc đã biết (đã tra tài liệu nền tảng, 2026-12)

- **YouTube:** video tải lên qua `videos.insert` từ dự án Google Cloud **chưa được xác minh** (tạo sau 28/07/2020) bị giới hạn ở chế độ **riêng tư** cho tới khi dự án qua kiểm duyệt. Hạn mức tải lên theo tài liệu hiện tại: 100 lượt `videos.insert`/ngày (nhóm hạn mức "Video Uploads"; tài liệu cũ ghi 1.600 đơn vị/lượt trên 10.000 đơn vị/ngày) — cách nào cũng đủ cho vài truyện/ngày; khi hết hạn mức thì bài chờ sang ngày sau. OAuth cho ứng dụng máy tính dùng địa chỉ loopback (127.0.0.1).
- **TikTok (Content Posting API, Direct Post):** ứng dụng **chưa qua kiểm duyệt** chỉ đăng được ở chế độ `SELF_ONLY` (riêng tư), tối đa 5 người dùng đăng / 24 giờ, và tài khoản phải đang để riêng tư lúc đăng. Login Kit cho **Desktop** cho phép redirect `http://127.0.0.1:<port>/callback/` (bắt buộc có cổng; hỗ trợ cổng `*`) và **bắt buộc PKCE**.
- **Facebook:** Reels chỉ đăng lên **Trang** (`/{page-id}/video_reels`, cần Page access token, quyền `pages_manage_posts` v.v.), tối đa 30 bài / 24 giờ. Redirect `http://localhost` chỉ được phép khi ứng dụng Meta ở **chế độ phát triển** (chủ dự án tự dùng nên giữ chế độ này).
- **Instagram:** Reels qua Content Publishing API cho tài khoản **chuyên nghiệp** liên kết Trang Facebook; tải video bằng resumable upload (`rupload.facebook.com`), rồi `media_publish`.
- Chủ dự án phải tự tạo ứng dụng nhà phát triển trên Google Cloud, TikTok for Developers, Meta for Developers và nhập Client ID / Secret vào trang Tài khoản. Claude không thể làm bước này thay.
- Không cài thêm gói Python mới cho phần đăng (dùng thư viện chuẩn). Không CDN, không công cụ dựng trang.
- Chạy trên Windows; máy chủ chỉ nghe 127.0.0.1 (đã có kiểm tra Host/Origin).

## 4. Các cách đã cân nhắc (đăng bài)

| Cách | Đánh đổi | Kết quả |
|---|---|---|
| **1. Tự gọi thẳng API từng nền tảng bằng thư viện chuẩn + hàng chờ đăng riêng do vòng phục vụ xử lý** | Nhẹ, không phụ thuộc, lỗi nền tảng này không kéo nền tảng khác, hẹn giờ được. Phải tự viết 4 bộ tải lên. | **Chọn** |
| 2. Dùng thư viện chính thức của từng hãng | Chỉ có cho YouTube; vẫn tự viết 3/4; cài thêm nhiều gói. | Loại |
| 3. Đăng là bước cuối của quy trình làm video | Không hẹn giờ được; một nền tảng lỗi làm dự án lỗi. | Loại |
| (Dịch vụ trung gian đã kiểm duyệt: Blotato, Postiz…) | Công khai ngay nhưng tốn phí tháng. | Chủ dự án không chọn |

Nhạc nền: một cách hợp lý — trộn bằng ffmpeg (đã có) với nén theo giọng (sidechain) + fade. Giao diện: giữ trang tĩnh hiện có, cập nhật theo phần thay đổi; không chuyển sang framework (cần CDN hoặc công cụ dựng, trái ràng buộc).

## 5. Thiết kế

### 5.1 Nhạc nền
- Thư mục `companies/video_ai/nhac/` (thư mục con tùy chọn theo không khí, ví dụ `rung-ron`, `hoi-hop`, `buon`, `nhe-nhang`). File `.mp3`, `.m4a`, `.wav`, `.ogg`.
- Phòng Đạo diễn thêm khóa `music` vào JSON (chọn đúng một tên thư mục con có sẵn, hoặc `"bất kỳ"`, hoặc `"không"` để tắt nhạc cho truyện đó); danh sách thư mục con được chèn vào lời dặn giống cách gameplay đang làm.
- Trộn: nhạc lặp đủ dài, âm lượng gốc theo cài đặt `music_volume` (mặc định −18 dB so với giọng), **sidechain compress** dùng giọng đọc làm tín hiệu điều khiển (nhạc nhỏ thêm khi có giọng), fade in 2 s, fade out 3 s. Mỗi video chọn một bài (bản dài và các phần ngắn có thể khác bài).
- Không có thư mục / không có file → video như cũ, ghi một dòng nhật ký (không lỗi).
- Kiểm tra kỹ thuật video vẫn như cũ, thêm: luồng âm thanh tồn tại.
- Cài đặt `music_volume` và bật/tắt nhạc chỉnh được trên bảng điều khiển (lưu trong settings).

### 5.2 Giao diện mượt
- Sơ đồ, thẻ AI, đường nối: cập nhật theo khóa (id) — chỉ thay nội dung/thuộc tính đã đổi; không dựng lại SVG mỗi lần poll (giữ animation, tooltip).
- Chuyển trạng thái thẻ và độ dài thanh hạn mức có transition CSS (≤ 300 ms); tôn trọng `prefers-reduced-motion`.
- Fetch có timeout 5 s → hiện dải "Mất kết nối…" cả khi máy chủ treo.
- Sửa các lỗi nhỏ đã ghi: chọn chế độ lỗi thì trả về giá trị server; nút Bỏ giữ trạng thái chờ khi danh sách cập nhật; nút duyệt giữ khóa cho tới khi thẻ biến mất; panel Chi tiết không bị phản hồi cũ ghi đè; vị trí dải báo không bị che khi thanh trên xuống dòng.
- Điều hướng trong trang: **Tổng quan** (như hiện tại) · **Đăng bài** · **Tài khoản** · **Cài đặt** (nhạc, khoảng cách đăng).

### 5.3 Tài khoản và đăng bài
- **Ứng dụng nhà phát triển (app credentials):** trang Tài khoản có mục cho từng nền tảng để nhập Client ID / Client Secret (hoặc App ID / App Secret), kèm hướng dẫn và đúng địa chỉ redirect phải đăng ký: `http://127.0.0.1:<cổng>/oauth/<nen-tang>/callback`.
- **Thêm tài khoản:** nút mở trang đăng nhập của nền tảng (OAuth Authorization Code; PKCE cho TikTok và Google; `state` chống CSRF); nền tảng chuyển về `/oauth/<nen-tang>/callback` trên máy chủ local; đổi mã lấy token; lưu.
  - Facebook: sau đăng nhập, liệt kê các Trang người dùng quản trị để chọn; lưu Page access token.
  - Instagram: liệt kê tài khoản Instagram chuyên nghiệp liên kết với các Trang để chọn.
  - YouTube: lưu kênh của tài khoản.
- **Lưu bí mật:** file `secrets.json` trong thư mục dữ liệu người dùng (Windows: `%APPDATA%\congty\`; nơi khác: `~/.config/congty/`), không bao giờ trong thư mục repo/dự án. Trên Windows mã hóa bằng DPAPI (CryptProtectData qua ctypes); nơi khác quyền file 600. Token tự làm mới (refresh) trước khi hết hạn; refresh thất bại → tài khoản hiện "cần đăng nhập lại" + thông báo.
- **Nơi đăng:** `ban_dai.mp4` → YouTube (video thường). Mỗi `phan_XX.mp4` → YouTube Shorts, TikTok, Facebook Reels (Trang), Instagram Reels. Tiêu đề / mô tả / hashtag lấy từ `dang_bai.md` (phần cho từng nền tảng), cắt theo giới hạn độ dài của nền tảng.
- **Hàng chờ đăng (outbox):** bảng `posts(id, project_id, account_id, platform, file, title, caption, scheduled_at, status, attempts, remote_id, url, error)`. Trạng thái: `cho` → `dang_tai` → `da_dang` | `loi`. Vòng phục vụ xử lý bài đến hạn, mỗi lần tối đa 1 bài / tài khoản. Lỗi tạm thời thử lại với giãn cách (5 phút, 30 phút, 2 giờ, tối đa 3 lần); lỗi vĩnh viễn (hết quyền, video sai quy cách) dừng ngay. Mỗi bài chỉ đăng một lần (khóa duy nhất project+account+file).
- **Hẹn giờ:** khi đưa một dự án vào hàng chờ, bản dài đăng ngay; các phần ngắn xếp cách nhau `khoang_cach_dang` (mặc định 3 giờ) theo thứ tự Phần 1, 2, …; khi máy tắt và mở lại, bài trễ không dồn: bài đầu tiên quá hạn đăng ngay, các bài sau dời lại giữ khoảng cách.
- **Chế độ riêng tư:** YouTube / TikTok gửi riêng tư (bắt buộc khi chưa kiểm duyệt); trang Tài khoản có công tắc "Ứng dụng đã qua kiểm duyệt" để gửi công khai sau này. Facebook / Instagram đăng công khai.
- **Tự đăng:** mỗi tài khoản có công tắc "tự đăng". Dự án xong (tự chạy hoặc theo lịch, hoặc sau khi chủ dự án bấm Đạt) → tự đưa vào hàng chờ cho các tài khoản tự đăng. Còn lại: khung **Đăng** trong Chi tiết dự án để chọn tài khoản và bấm Đăng.
- **Trang Đăng bài:** danh sách bài theo trạng thái (chờ, đang tải, đã đăng có link, lỗi có lý do + Thử lại / Hủy).
- **Thông báo:** lỗi đăng vĩnh viễn và tài khoản cần đăng nhập lại → thông báo góc màn hình + nhật ký.

### 5.4 Hướng dẫn
- `HUONG_DAN.md` thêm: nhạc nền (bỏ nhạc không bản quyền vào đâu, cảnh báo bản quyền); tạo ứng dụng nhà phát triển cho từng nền tảng, từng bước, với đúng địa chỉ redirect; thêm tài khoản; tự đăng và khoảng cách; vì sao video YouTube/TikTok đang riêng tư và cách xin kiểm duyệt.

### 5.5 Mình tự quyết sau vòng kiểm tra (chủ dự án có thể sửa)
- **Độ dài phần ngắn vs giới hạn nền tảng:** phần ngắn hiện dài 1–3 phút, khung 1080×1920. YouTube Shorts và TikTok nhận độ dài này. Facebook Reels giới hạn ngắn hơn (khoảng 90 giây — kiểm tra lại tài liệu khi xây): phần dài hơn giới hạn Reels thì đăng lên Trang dưới dạng **video thường** (`/{page-id}/videos`) thay vì Reels; Instagram tương tự theo giới hạn hiện hành của nó (vượt giới hạn → bài `loi` vĩnh viễn kèm lý do rõ). Không tự cắt / mã hóa lại.
- **Máy chạy liên tục?** `phuc-vu` chạy nền (Task Scheduler, như Đợt 1). Bài **trễ hạn** = `scheduled_at < bây giờ` khi vòng phục vụ thấy nó: bài trễ đầu tiên của mỗi tài khoản đăng ngay, các bài trễ còn lại của tài khoản đó dời lại để giữ đúng khoảng cách tính từ bây giờ.
- **Không cần địa chỉ công khai:** TikTok dùng `FILE_UPLOAD` (tải từng khúc), Instagram dùng resumable upload, YouTube resumable upload, Facebook resumable upload. Không dùng kiểu "nền tảng tự kéo từ URL".
- **Token Meta:** chủ dự án là quản trị viên của ứng dụng Meta và của Trang. Đổi sang token người dùng dài hạn (~60 ngày) rồi lấy Page token (không hết hạn khi lấy từ token dài hạn). Instagram dùng token dài hạn ~60 ngày: 7 ngày trước khi hết hạn hiện cảnh báo "cần đăng nhập lại" trên trang Tài khoản + thông báo.
- **Không bao giờ đăng trùng:** khi khởi động lại mà còn bài ở `dang_tai`, **không** tự tải lại; chuyển bài đó sang `loi` với lý do "Không rõ đã đăng xong chưa — kiểm tra trên nền tảng rồi bấm Thử lại hoặc Đánh dấu đã đăng". Thử lại dùng lại chính dòng đó (không tạo dòng mới), nên khóa duy nhất project+account+file vẫn giữ.
- **Nhạc:** chủ dự án tự bỏ nhạc vào; Phòng Đạo diễn chọn theo tên thư mục con; bản dài và từng phần ngắn chọn độc lập (cùng loại không khí, có thể khác bài). Ngoài cảnh báo trong hướng dẫn, không kiểm tra bản quyền.
- **Làm lại video sau khi đã đăng:** hiện chưa có chức năng làm lại video; nếu sau này có, bài đã `da_dang` không bị đăng lại (khóa duy nhất).
- **Nhiều tài khoản mỗi nền tảng:** cho phép (ví dụ 2 kênh YouTube). Mọi tài khoản bật "tự đăng" nhận cùng video; đăng tay thì tích chọn từng tài khoản.

## 6. Thứ tự làm
1. Nhạc nền. 2. Giao diện mượt (gồm khung trang Đăng bài / Tài khoản / Cài đặt rỗng). 3. Tài khoản + lưu bí mật + OAuth. 4. Hàng chờ đăng + 4 bộ tải lên + tự đăng. 5. Hướng dẫn + chạy thử trọn vòng (giả lập nền tảng).

## 7. Để lại cho người xây
- Chi tiết bộ lọc ffmpeg (tham số sidechaincompress), cách trộn cụ thể.
- Cấu trúc mã các bộ tải lên, chi tiết gọi API (chunk size, polling trạng thái xử lý video của Instagram/TikTok).
- Giả lập nền tảng trong kiểm thử (máy chủ HTTP giả).
- Bố cục chi tiết các trang mới, miễn giữ phong cách hiện tại.
