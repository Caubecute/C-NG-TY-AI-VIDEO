# Thiết kế: Công ty AI chia việc — Công ty Video AI (truyện ma / đọc truyện trên nền Minecraft)

Ngày: 2026-12-03

## 1. Mục đích và lý do

Chủ dự án muốn một "công ty AI" chạy trên máy Windows của mình: một AI trưởng nhóm nhận yêu cầu, chia việc cho các phòng ban (mỗi phòng do một AI như ChatGPT hay Gemini phụ trách), kiểm tra kết quả và trả lại thành phẩm. Mô hình lấy cảm hứng từ hai giao diện chủ dự án gửi:

- Hình 1: sơ đồ trực tiếp, trưởng nhóm Claude ở giữa nối với các "thợ" ChatGPT/Claude/Gemini. Mỗi thợ có trạng thái (đang làm / rảnh tay / hết hạn mức tới HH:MM) và thanh hạn mức 5 giờ và tuần. Bên dưới có nhật ký giao việc.
- Hình 2: văn phòng ảo 3D chia phòng ban, có phòng họp CEO, nhật ký sống và ô giao việc nhanh cho CEO.

Công ty đầu tiên là **Công ty Video AI**, làm video đăng mạng xã hội. Thể loại là **truyện ma và đọc truyện**, nền là **gameplay Minecraft** chủ dự án có sẵn, kèm giọng đọc và phụ đề.

Hệ thống phải làm được nhiều công ty: sau này chủ dự án sẽ mở thêm công ty khác theo cùng mô hình.

## 2. Mục tiêu, không làm, và thất bại

**Mục tiêu**
- Từ một truyện, xuất ra **1 video dài khung ngang (YouTube)** và **nhiều video ngắn khung dọc (TikTok / Reels / Shorts)**, chia thành Phần 1, Phần 2…, kèm tiêu đề, caption và hashtag cho từng nền tảng.
- Trưởng nhóm Claude chia việc cho 4 phòng, kiểm tra kết quả, trả lại phòng làm lại khi chưa đạt.
- Chủ dự án chọn chế độ mỗi ngày: duyệt từng bước, chỉ duyệt video cuối, hoặc tự chạy theo lịch.
- Có màn hình sơ đồ 2D kiểu hình 1 và văn phòng 3D kiểu hình 2, hiển thị trạng thái thật.
- Dùng **gói tháng** qua CLI, không tốn thêm tiền API.

**Không làm (ở bản này)**
- Tự động đăng bài lên các nền tảng. Chủ dự án tự bấm đăng.
- AI vẽ hay tạo cảnh video (Veo, Kling…). Hình nền luôn là gameplay có sẵn.
- Chạy trên máy chủ hay đám mây. Chỉ chạy trên máy Windows của chủ dự án.
- Nhiều người dùng, đăng nhập, phân quyền.

**Thất bại dù vẫn "chạy được" nếu**
- Video ra đều nhưng truyện nhạt, lặp ý, mở đầu không giữ được người xem.
- Hết hạn mức một AI là cả công ty đứng im mà không báo gì.
- Màn hình hiện trạng thái giả, không khớp việc đang chạy thật.
- Thêm công ty thứ hai phải viết lại hệ thống.
- Đăng nội dung chép từ truyện có bản quyền, khiến kênh bị gỡ video hoặc cảnh cáo.

## 3. Ràng buộc

- Chạy trên **Windows**, máy của chủ dự án. Các CLI đã/ sẽ được đăng nhập bằng tài khoản gói tháng của chủ dự án.
- AI dùng được: **Claude Code** (trưởng nhóm), **Codex CLI** (ChatGPT), **Gemini CLI** (Gemini). Mỗi CLI có giới hạn theo cửa sổ khoảng 5 giờ và theo tuần. Khi hết, phải chờ tới giờ mở lại.
- Các CLI **không báo chính xác % hạn mức còn lại**. Thanh hạn mức là **ước tính**: đếm lượt dùng, đọc số liệu nếu CLI có in ra, và bắt thông báo "hết hạn mức" để lấy giờ mở lại.
- Gameplay Minecraft có sẵn trên máy, dạng file video ngang.
- Ngôn ngữ nội dung: **tiếng Việt**.
- Giọng đọc không lấy từ gói tháng (CLI chủ yếu trả chữ). Dùng **Edge TTS** miễn phí (giọng vi-VN-HoaiMyNeural, vi-VN-NamMinhNeural).

## 4. Các cách đã cân nhắc

| Cách | Tóm tắt | Đánh đổi | Kết quả |
|---|---|---|---|
| **1. Tự làm "phần mềm công ty" chạy nền trên máy** | Một chương trình giữ hàng việc, gọi các CLI, theo dõi hạn mức, ghi nhật ký. Claude là trưởng nhóm ra quyết định. Màn hình 2D/3D là trang web local đọc trạng thái thật. | Làm lâu nhất, nhưng đáp ứng đủ: chế độ, lịch, chuyển việc khi hết hạn mức, nhiều công ty, sơ đồ trực tiếp. | **Được chọn**, làm theo 3 đợt. |
| 2. Lấy chính Claude Code làm cả công ty | Mở Claude Code, Claude tự gọi Codex/Gemini và lệnh ghép video. Màn hình đọc file nhật ký. | Nhanh nhất nhưng không có hàng việc thật. Lịch, chế độ, chuyển việc chắp vá. Lên cách 1 phải làm lại. | Loại. |
| 3. Lai: làm cách 2 trước rồi lên cách 1 | Có video sớm. | Tốn công làm lõi hai lần. | Loại. |
| (Khung có sẵn: CrewAI, n8n, LangGraph…) | | Chủ yếu chạy bằng API key trả tiền, không hợp gói tháng qua CLI. | Loại từ đầu. |

Chủ dự án chọn cách 1 theo đề xuất.

## 5. Phần chủ dự án đã quyết

- Trưởng nhóm: **Claude** (Claude Code).
- Các phòng dùng **ChatGPT qua Codex CLI** và **Gemini qua Gemini CLI**, bằng gói tháng.
- **4 phòng** và đầu ra của từng phòng:

| Phòng | Việc | AI ưu tiên | Đầu ra |
|---|---|---|---|
| 3. Tìm ý tưởng | Tìm đề tài truyện ma / truyện hút, chọn góc kể | ChatGPT | 5–10 ý tưởng, mỗi ý tưởng có tóm tắt và lý do hút |
| 1. Content | Viết truyện hoàn chỉnh từ ý tưởng đã chọn | ChatGPT | Truyện đầy đủ (bản dài) |
| 2. Tạo nội dung | Chia truyện thành các phần ngắn, viết câu mở đầu giật, đoạn kết treo cho phần sau, tiêu đề YouTube, caption, hashtag cho từng nền tảng | Gemini (hoặc ChatGPT) | Kịch bản từng phần + chữ để đăng |
| 4. Thiết kế video | Tạo giọng đọc, phụ đề, ghép gameplay, xuất video | Gemini điều phối; ghép video do phần mềm trên máy làm | File video ngang + dọc |

- Quy trình: Tìm ý tưởng → Content → Tạo nội dung → Thiết kế video. Trưởng nhóm đứng giữa giao việc, đọc kết quả, trả lại khi chưa đạt.
- **Đầu ra mỗi truyện:** 1 video dài ngang + nhiều video ngắn dọc + caption/hashtag. Không tự đăng.
- **Gameplay:** lấy từ kho clip có sẵn, cắt một đoạn và **lặp lại cho đủ dài** bằng giọng đọc.
- **3 chế độ**, chủ dự án chọn theo ngày:
  - *Duyệt từng bước:* chủ dự án chọn ý tưởng, duyệt truyện trước khi làm video.
  - *Chỉ duyệt video cuối:* Claude tự chọn và tự kiểm tra, chủ dự án chỉ xem thành phẩm.
  - *Tự chạy theo lịch:* công ty tự làm theo lịch, thành phẩm có sẵn trong thư mục.
- Có **sơ đồ 2D** (kiểu hình 1) và **văn phòng 3D** (kiểu hình 2).
- Làm theo **3 đợt**: (1) lõi công ty + ra video, (2) sơ đồ 2D, (3) văn phòng 3D.

## 6. Phần mình đề xuất và chủ dự án đã đồng ý

- Chạy trên máy Windows của chủ dự án.
- Giọng đọc và phụ đề tiếng Việt, dùng Edge TTS.
- Khi một AI hết hạn mức: trưởng nhóm chuyển việc sang AI khác làm được việc đó. Không còn AI nào thì việc xếp hàng chờ, màn hình hiện giờ mở lại.
- Mỗi truyện có một thư mục riêng chứa mọi thứ.
- Công ty và phòng ban khai báo bằng **file cấu hình**, để thêm công ty mới không phải sửa mã.
- Mọi lần giao việc, báo cáo, trả lại, chuyển việc, hết hạn mức đều ghi nhật ký và hiện trên màn hình.
- Sơ đồ 2D làm trước. 3D dùng chung dữ liệu, là một "cách nhìn" khác của cùng công ty.

### Mình tự quyết sau vòng kiểm tra (chủ dự án chưa nói rõ, có thể sửa)

- **Nhiều công ty — lõi kiểu "cắm thêm khâu":** chủ dự án chưa nói công ty thứ hai làm gì, nên lõi được làm theo hướng an toàn nhất. Một quy trình gồm các bước. Mỗi bước hoặc là **phòng AI** (khai báo hoàn toàn bằng cấu hình), hoặc là **khâu công cụ** (không phải AI, ví dụ Xưởng video) đăng ký qua một giao diện plugin chung. Thêm công ty chỉ có phòng AI thì chỉ cần cấu hình. Công ty cần khâu mới thì viết thêm một plugin, không sửa lõi. Xưởng video là plugin đầu tiên.
- **Tài khoản có thể dùng chung với chủ dự án:** chưa rõ tài khoản có được chủ dự án dùng tay hay không, nên thiết kế coi như **có thể dùng chung**:
  - Thanh hạn mức hiệu chỉnh chủ yếu theo thông báo hết hạn mức và số liệu CLI in ra, không chỉ đếm lượt của hệ thống. Màn hình ghi rõ đây là "ước tính".
  - Mỗi thợ có mức **chừa lại** (mặc định 20%): khi ước tính còn dưới mức này thì không giao việc mới theo lịch.
  - Có khung giờ **không chạy lịch** (chủ dự án đặt được).
  - Hỗ trợ **nhiều tài khoản cho mỗi CLI** trong cấu hình thợ (mỗi tài khoản một thư mục đăng nhập riêng), nhưng đợt 1 chạy được với một tài khoản mỗi loại.
- **Hết số lần trả lại** (chủ dự án đồng ý): sau N lần (mặc định 2) vẫn chưa đạt thì dự án dừng ở "chờ duyệt" kèm bản tốt nhất và lý do; không làm video từ bản chưa đạt. Ở chế độ lịch: bỏ ý tưởng đó, thử ý tưởng tiếp theo (tối đa 2 ý tưởng thay thế mỗi lượt lịch). Mỗi lần như vậy, và mỗi khi công ty đứng vì hết hạn mức, có **thông báo góc màn hình Windows**.
- **Nguồn đọc cho từng video** (chủ dự án đồng ý): bản dài đọc `truyen.md`; mỗi bản ngắn đọc `kich_ban/phan_XX.md` riêng (có câu mở đầu và câu kết treo). Các phần ngắn cộng lại phủ toàn bộ truyện, nên một truyện ra khoảng 5–20 video ngắn. Bản dài không ghép từ các phần ngắn.
- **Vai Gemini ở phòng Thiết kế video** (chủ dự án đồng ý): Gemini làm "đạo diễn". Nó xuất một bản hướng dẫn dựng có cấu trúc: giọng đọc, tốc độ đọc, chỗ ngắt, không khí để chọn loại clip gameplay. Xưởng video làm phần ghép file. Claude kiểm tra kỹ thuật thành phẩm. Kho gameplay có thể gắn nhãn không khí (tối, hang, ban ngày…) để chọn clip; nếu chưa gắn nhãn thì chọn ngẫu nhiên.

## 7. Thiết kế

### 7.1 Các khối chính

```
             Màn hình (trang web local)
        Sơ đồ 2D  |  Văn phòng 3D  |  Duyệt / Giao việc
                        ▲  (cập nhật trực tiếp)
                        │
        ┌───────────────┴────────────────┐
        │      Lõi công ty (chạy nền)     │
        │  - Cấu hình công ty / phòng     │
        │  - Hàng việc + lịch + chế độ    │
        │  - Quản lý thợ AI + hạn mức     │
        │  - Nhật ký                      │
        └──┬──────────┬──────────┬────────┘
           │          │          │
     Claude Code   Codex CLI  Gemini CLI      Xưởng video
     (trưởng nhóm) (ChatGPT)  (Gemini)        (Edge TTS + ffmpeg)
```

- **Lõi công ty:** chương trình chạy nền, là nơi duy nhất nắm trạng thái thật. Lưu trạng thái vào cơ sở dữ liệu cục bộ để tắt máy mở lại vẫn tiếp tục được.
- **Thợ AI (worker):** một thợ = một CLI + một tài khoản + một model. Ví dụ "ChatGPT 1 (Codex, gpt-…)", "Gemini 1". Có thể có nhiều thợ cùng loại nếu chủ dự án có nhiều tài khoản. Lõi gọi CLI ở chế độ không tương tác, đưa yêu cầu và thư mục làm việc, nhận kết quả dạng file.
- **Trưởng nhóm Claude:** lõi gọi Claude ở các thời điểm cần quyết định (bắt đầu dự án, có kết quả mới, có lỗi, hết hạn mức). Claude nhận bối cảnh (yêu cầu, trạng thái, kết quả phòng vừa làm, tiêu chí chất lượng) và trả về **quyết định có cấu trúc**: giao việc cho phòng nào kèm yêu cầu gì, chấp nhận / trả lại kèm lý do, xin chủ dự án duyệt, hoặc kết thúc. Lõi thực hiện quyết định. Trưởng nhóm cũng tốn hạn mức Claude và được theo dõi như một thợ.
- **Xưởng video:** khâu kỹ thuật không cần AI. Nhận kịch bản, tạo giọng đọc, phụ đề, ghép gameplay, xuất file.
- **Màn hình:** trang web mở trên máy, nhận cập nhật trực tiếp từ lõi.

### 7.2 Cấu hình công ty

Mỗi công ty là một file cấu hình khai báo:
- Tên công ty, trưởng nhóm.
- Danh sách phòng: tên, mô tả vai trò (lời dặn cho AI), loại đầu ra, tiêu chí chất lượng, danh sách thợ ưu tiên theo thứ tự.
- Quy trình: thứ tự các bước, bước nào có điểm duyệt của chủ dự án.
- Đầu ra: cấu trúc thư mục, các định dạng video.

Danh sách thợ (tài khoản AI) khai báo riêng và dùng chung cho mọi công ty.

### 7.3 Một dự án truyện chạy thế nào

1. Bắt đầu: chủ dự án giao việc (có thể kèm gợi ý đề tài), hoặc lịch tự kích hoạt.
2. Phòng Tìm ý tưởng → 5–10 ý tưởng.
   - *Duyệt từng bước:* dừng chờ chủ dự án chọn.
   - *Chế độ khác:* Claude chọn.
3. Phòng Content viết truyện. Claude kiểm tra theo tiêu chí. Chưa đạt thì trả lại kèm góp ý, tối đa N lần (mặc định 2).
   - *Duyệt từng bước:* dừng chờ chủ dự án duyệt truyện. Chủ dự án có thể sửa tay hoặc ghi góp ý để trả lại.
4. Phòng Tạo nội dung chia phần và viết chữ đăng bài. Claude kiểm tra.
5. Phòng Thiết kế video gọi Xưởng video xuất file. Claude kiểm tra kỹ thuật (đủ file, thời lượng hợp lệ, không lỗi).
6. Hoàn tất: báo trên màn hình.
   - *Chỉ duyệt video cuối:* đánh dấu "chờ duyệt", chủ dự án xem rồi chọn Đạt / Bỏ / Làm lại phần nào.

Dự án có các trạng thái: đang chạy, chờ duyệt, chờ hạn mức, lỗi, xong, bỏ. Dừng giữa chừng hay tắt máy thì mở lại tiếp tục từ bước dở.

### 7.4 Hạn mức và chuyển việc

- Mỗi thợ có 2 thanh: **cửa sổ 5 giờ** và **tuần**. Giá trị ước tính từ lượt dùng (và số liệu CLI in ra nếu có), hiệu chỉnh khi bắt được thông báo hết hạn mức.
- Khi thợ báo hết hạn mức: đánh dấu "hết hạn mức tới HH:MM", ghi nhật ký. Lõi giao lại việc đó cho thợ tiếp theo trong danh sách ưu tiên của phòng. Không còn ai thì việc chuyển sang "chờ hạn mức" và tự chạy lại khi có thợ mở lại.
- Nếu chính trưởng nhóm hết hạn mức: dự án tạm dừng ở trạng thái "chờ hạn mức trưởng nhóm".

### 7.5 Chế độ và lịch

- Chế độ chọn trên màn hình, áp dụng cho các dự án bắt đầu sau khi đổi.
- Lịch: chủ dự án đặt số truyện mỗi ngày và giờ chạy. Chạy theo lịch luôn dùng chế độ "tự chạy", thành phẩm để ở trạng thái "xong" (hoặc "chờ duyệt" nếu chủ dự án bật duyệt cuối cho lịch).

### 7.6 Xưởng video

- **Giọng đọc:** Edge TTS tiếng Việt, mặc định một giọng (chọn được trong cấu hình). Lấy mốc thời gian từng chữ để làm phụ đề.
- **Gameplay:** chọn ngẫu nhiên một clip và một điểm bắt đầu trong kho, lặp cho đủ dài bằng giọng đọc. Tắt âm thanh gốc của game.
- **Bản dài (YouTube):** 1920×1080, đọc trọn truyện (khoảng 10–30 phút), phụ đề ở dưới.
- **Bản ngắn (TikTok / Reels / Shorts):** 1080×1920, cắt phần giữa khung gameplay. Phụ đề chữ to ở giữa màn hình, 2–4 chữ mỗi lần hiện. Mỗi phần dài khoảng 1–3 phút, có câu mở đầu giật và câu kết treo. Có ghi "Phần X" trên video.
- Dùng ffmpeg để ghép và xuất.

### 7.7 Thư mục đầu ra mỗi truyện

```
<Thư mục công ty>/du_an/<ngày>_<ten-truyen>/
  y_tuong.md            danh sách ý tưởng + ý tưởng được chọn
  truyen.md             truyện đầy đủ
  kich_ban/phan_01.md…  kịch bản từng phần ngắn
  dang_bai.md           tiêu đề, caption, hashtag cho YouTube / TikTok / Facebook Reels
  video/ban_dai.mp4
  video/phan_01.mp4, phan_02.mp4…
  nhat_ky.txt           nhật ký riêng của dự án
```

### 7.8 Màn hình sơ đồ 2D (đợt 2)

Theo tinh thần hình 1:
- Trưởng nhóm ở bên trái, các thợ AI ở bên phải, đường nối thể hiện việc đang giao (có nhãn tên việc). Màu cho đang làm / rảnh / hết hạn mức.
- Mỗi thợ: tên, model, trạng thái, việc đang làm, thời gian chạy, 2 thanh hạn mức (5 giờ, tuần), giờ mở lại nếu hết hạn mức.
- Thanh trên cùng: số thợ đang làm / rảnh / hết hạn mức, chọn chế độ, nút "Giao việc mới", bật/tắt lịch.
- Danh sách dự án và trạng thái. Bấm vào xem chi tiết, mở thư mục, xem video.
- Khung **Chờ duyệt**: chọn ý tưởng, duyệt truyện, duyệt video cuối.
- Dòng nhật ký trực tiếp bên dưới.
- Chọn công ty nếu có nhiều công ty.

### 7.9 Văn phòng 3D (đợt 3)

Theo tinh thần hình 2:
- Mỗi phòng ban là một phòng trong văn phòng, có biển tên. Phòng họp giữa là chỗ của trưởng nhóm.
- Nhân vật ngồi bàn tương ứng với thợ AI đang làm việc cho phòng đó. Hoạt ảnh theo trạng thái thật (đang làm / ngồi chờ / hết hạn mức).
- Xoay, phóng to; bấm vào phòng hay nhân vật để xem việc đang làm.
- Nhật ký sống bên cạnh và ô giao việc nhanh cho trưởng nhóm.
- Dùng chung dữ liệu với sơ đồ 2D.

### 7.10 Nội dung

- Phòng Content **viết truyện gốc** hoặc phóng tác từ truyện dân gian / truyền thuyết không có bản quyền. Không chép truyện có bản quyền.
- Tiêu chí chất lượng mà trưởng nhóm dùng để kiểm tra (đặt trong cấu hình, chủ dự án sửa được): câu mở đầu giữ người xem trong 3 giây, không lặp ý với truyện đã làm trước đó, độ dài đúng khung, văn nói tự nhiên khi đọc to.
- Công ty nhớ danh sách truyện đã làm để tránh trùng đề tài.

## 8. Ba đợt làm

1. **Đợt 1: Lõi công ty + ra video.** Cấu hình công ty, thợ AI, trưởng nhóm, hàng việc, 3 chế độ, lịch, hạn mức và chuyển việc, nhật ký, xưởng video, thư mục đầu ra. Điều khiển tạm bằng dòng lệnh (giao việc, xem trạng thái, duyệt). Kết thúc đợt: ra được video dài + video ngắn thật từ một truyện.
2. **Đợt 2: Sơ đồ 2D**, như mục 7.8, thay thế điều khiển bằng dòng lệnh.
3. **Đợt 3: Văn phòng 3D**, như mục 7.9.

## 9. Để lại cho người xây

- Ngôn ngữ lập trình, thư viện, cơ sở dữ liệu, cách lõi đẩy cập nhật lên màn hình.
- Cách gọi chính xác từng CLI ở chế độ không tương tác và cách đọc kết quả, thông báo hết hạn mức.
- Định dạng quyết định có cấu trúc của trưởng nhóm.
- Lời dặn (prompt) chi tiết cho từng phòng, theo vai trò và tiêu chí ở trên.
- Kiểu chữ, màu, vị trí phụ đề chi tiết. Phong cách hình ảnh của sơ đồ 2D và văn phòng 3D, miễn giữ tinh thần hình 1 và 2.
- Cách khởi động lõi (tự chạy khi bật máy hay bấm tay).
