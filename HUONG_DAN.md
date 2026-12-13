# Hướng dẫn cài đặt và sử dụng (Windows)

## 1. Chương trình này là gì?

Đây là một "công ty AI" làm video truyện tiếng Việt. Bạn giao một yêu cầu (ví dụ: "truyện ma về trường học ban đêm"), các "phòng ban" lần lượt làm việc: Ý tưởng, Content (viết truyện), Tạo nội dung (chia kịch bản, soạn tiêu đề và hashtag), Đạo diễn (chọn giọng đọc), rồi dựng video. Claude là bộ não: vừa làm trưởng nhóm (kiểm tra chất lượng, trả về làm lại nếu chưa đạt) vừa làm ba phòng viết (Ý tưởng, Content, Tạo nội dung). Gemini lo Phòng Đạo diễn, tức phần dựng video (chọn giọng đọc, tốc độ, loại gameplay, nhạc nền); khi Gemini hết hạn mức thì Claude làm thay.

Kết quả nằm trong thư mục `companies/video_ai/du_an/<ngày>_<tên-truyện>/`: truyện, kịch bản, nội dung đăng bài (`dang_bai.md`) và thư mục `video/` gồm một video dài (`ban_dai.mp4`) và nhiều video ngắn (`phan_01.mp4`, `phan_02.mp4`, ...).

## 2. Cài đặt (làm một lần)

1. **Python 3.11 trở lên**: tải ở https://www.python.org/downloads/ . Khi cài, nhớ **tick vào ô "Add Python to PATH"**.
2. **ffmpeg** (để dựng video): mở PowerShell và gõ
   `winget install Gyan.FFmpeg`
   Sau đó đóng và mở lại PowerShell. Kiểm tra bằng `ffmpeg -version`.
3. **Cài chương trình**: trong PowerShell, đi tới thư mục dự án (ví dụ `cd D:\cong_ty_ai`) rồi gõ
   `pip install -e . edge-tts`
   Kiểm tra bằng `congty --help` (hoặc `python -m congty --help`).

## 3. Cài và đăng nhập hai công cụ AI

Cần hai chương trình dòng lệnh. Làm theo hướng dẫn chính thức của từng hãng để cài, rồi đăng nhập tài khoản của bạn:

- **Claude Code** (lệnh `claude`)
- **Gemini CLI** (lệnh `gemini`)

Kiểm tra từng cái chạy được: mở PowerShell, gõ lệnh (ví dụ `claude`), nhập một câu ngắn như "xin chào" và xem nó có trả lời không. Nếu nó đòi đăng nhập thì đăng nhập xong rồi thử lại.

### Chỉnh `workers.yaml` nếu cần

File `workers.yaml` ở thư mục gốc khai báo cách gọi từng AI (dòng `command`). Các tham số dòng lệnh có thể khác tùy phiên bản bạn cài, nên **có thể phải sửa lại**. Cách thử một thợ: chạy đúng dòng `command` trong PowerShell, ví dụ

`echo "Viết một câu chào" | claude -p --output-format text`

Nếu nó in ra câu trả lời là đúng. Nếu báo lỗi tham số, xem `claude --help` (hoặc `gemini --help`) rồi sửa dòng `command` cho khớp. Chương trình gửi nội dung yêu cầu qua đầu vào chuẩn (stdin).

### Dùng tài khoản thứ hai (tùy chọn)

Thêm một thợ mới trong `workers.yaml`, chép khối của thợ cũ, đổi `id`, và thêm `env` để dùng thư mục đăng nhập khác, ví dụ:

```yaml
  - id: claude2
    kind: claude
    label: "Claude tài khoản 2"
    command: ["claude", "-p", "--output-format", "text"]
    env:
      CLAUDE_CONFIG_DIR: "C:\\Users\\Ban\\.claude2"
```

Đăng nhập tài khoản đó một lần với cùng biến môi trường, rồi thêm `claude2` vào danh sách `workers` của phòng ban trong `companies/video_ai/company.yaml` (ví dụ `workers: [claude1, claude2]` để khi tài khoản 1 hết hạn mức thì tài khoản 2 làm tiếp).

## 4. Thêm video gameplay

Bỏ các clip gameplay (.mp4, .mkv, .mov) vào `companies/video_ai/gameplay/`. Chương trình chọn ngẫu nhiên một clip làm nền cho mỗi video. Tùy chọn: chia clip vào các thư mục con theo không khí, ví dụ `toi`, `hang`, `ban-ngay`. Mỗi lần làm video, chương trình đưa danh sách tên các thư mục con này cho Phòng Đạo diễn, và Đạo diễn chọn đúng một tên hợp với truyện (ví dụ truyện rùng rợn chọn `toi`). Nếu không có thư mục con nào, hoặc thư mục được chọn không có clip, thì chọn clip bất kỳ.

Phải có ít nhất một clip thì lệnh `giao` và `phuc-vu` mới chạy (xem mục 5, "Kiểm tra trước khi chạy").

## 5. Dùng hằng ngày

**Kiểm tra trước khi chạy**

```powershell
congty --company companies/video_ai kiem-tra
```

Lệnh này chạy được cả khi thiếu clip, phần mềm dựng hoặc lệnh AI. Chương trình kiểm tra các lệnh trong cấu hình, FFmpeg, ffprobe, edge-tts, số tệp nền có dữ liệu, nhạc, dung lượng trống và số tài khoản kết nối. Mã thoát 2 báo thiếu thành phần bắt buộc hoặc lỗi cấu hình. Cảnh báo ổ đĩa dưới 5 GiB chỉ là gợi ý. Kiểm tra này không xác minh đăng nhập, hạn mức trực tuyến hay chất lượng clip. Khi bảng điều khiển đang chạy, có thể bấm **Kiểm tra** cạnh **Trung tâm sản xuất**.

Mọi lệnh có dạng `congty --company companies/video_ai <lệnh>`.

- Giao việc mới:
  `congty --company companies/video_ai giao "truyện ma về trường học ban đêm" --che-do step`
- Xem tình hình (thợ, dự án, hạn mức, nhật ký):
  `congty --company companies/video_ai trang-thai`
- Duyệt dự án đang chờ (số 1), chọn ý tưởng số 3:
  `congty --company companies/video_ai duyet 1 --chon 3`
- Không ưng, góp ý để làm lại bước này:
  `congty --company companies/video_ai duyet 1 --gop-y "Cho truyện đáng sợ hơn, kết bất ngờ"`
- Nếu đang chờ duyệt video, bạn có thể dựng lại riêng phần 2 với giọng Nam Minh, nhanh hơn 10% và bỏ nhạc nền.
  `congty --company companies/video_ai dung-lai 1 phan_02 --giong NamMinh --toc-do 10 --tat-nhac`
- Bỏ một dự án: `congty --company companies/video_ai bo 1`
- Mở thư mục dự án: `congty --company companies/video_ai mo 1`
- Chạy tiếp các dự án dang dở: `congty --company companies/video_ai chay`
- Chạy lại một dự án bị lỗi (số 1), sau khi đã sửa nguyên nhân:
  `congty --company companies/video_ai thu-lai 1`
- Chạy liên tục theo lịch: `congty --company companies/video_ai phuc-vu` (nhấn Ctrl+C để dừng)

Lưu ý: `--chon` và `--gop-y` không dùng chung trong một lệnh `duyet`: hoặc chọn ý tưởng, hoặc góp ý để làm lại.

`trang-thai` cho biết dự án đang chờ gì, ví dụ "chờ chọn ý tưởng (dùng --chon)", "chờ duyệt truyện", "chờ duyệt video".

### Kiểm tra trước khi chạy

Trước khi `giao`, `giao-lo`, `dung-lai`, `thu-lai` hoặc `phuc-vu`, chương trình kiểm tra: đã có ít nhất một clip gameplay, đã cài `ffmpeg` và `ffprobe`, đã cài `edge-tts`. Nếu thiếu, nó in từng vấn đề kèm cách sửa (ví dụ "Chưa có ffmpeg: chạy `winget install Gyan.FFmpeg` rồi mở lại cửa sổ dòng lệnh") và không bắt đầu việc gì. Sửa xong thì chạy lại lệnh.

### Khi `phuc-vu` đang chạy

Tại một thời điểm chỉ một tiến trình được làm tiếp dự án (chương trình dùng file khóa `companies/video_ai/congty.lock`). Nếu `phuc-vu` đang chạy nền:

- `giao` và `giao-lo` chỉ ghi nhận việc mới, `duyet` chỉ ghi nhận quyết định duyệt, `dung-lai` ghi nhận video cần thay, `thu-lai` chỉ đánh dấu chạy lại, rồi in "phuc-vu đang chạy, sẽ tự làm tiếp." — `phuc-vu` sẽ làm tiếp ở lần kiểm tra kế tiếp (mỗi phút một lần, hoặc ngay khi xong việc đang làm).
- `chay` không làm gì, chỉ in thông báo đó.
- Chạy thêm một `phuc-vu` thứ hai sẽ bị từ chối. Ngược lại, nếu đang có một lệnh `giao`/`duyet`/`dung-lai`/`chay`/`thu-lai` chạy dở thì `phuc-vu` cũng từ chối: đợi lệnh đó xong rồi bật lại.

`trang-thai`, `bo`, `mo` luôn dùng được.

### Ba chế độ (`--che-do`)

- `step`: bạn duyệt hai bước: chọn ý tưởng và duyệt truyện. Sau đó chương trình tự dựng video đến khi xong (không dừng chờ duyệt video).
- `final`: chạy tự động đến khi **dựng xong video và qua kiểm tra kỹ thuật**, rồi dừng để bạn xem video thật (thông báo "Video xong, chờ bạn duyệt: <tên truyện>"). Dùng `duyet <số>` để hoàn tất cả dự án hoặc `dung-lai <số> <tên bản>` để sửa một tệp.
- `auto`: hoàn toàn tự động, không hỏi gì (hợp để chạy ban đêm).

Khi dự án dừng ở trạng thái "chờ duyệt", hãy xem file trong thư mục dự án (`mo <số>`) rồi dùng lệnh `duyet`.

Sau khi dựng, chương trình tự kiểm tra kỹ thuật: có đủ `ban_dai.mp4` và một `phan_XX.mp4` cho mỗi phần kịch bản, file không rỗng, có thời lượng, đúng khổ 1920x1080 (video dài) và 1080x1920 (video ngắn). Không đạt thì dự án chuyển sang "lỗi" kèm lý do.

Nếu một dự án dừng vì bước chia kịch bản không có các phần `## Phần N`, lệnh `duyet` sẽ từ chối: hãy sửa tay file `kich_ban.md` trong thư mục dự án rồi `duyet` lại, hoặc dùng `duyet <số> --gop-y "..."` để làm lại.

### Tiếp tục khi gián đoạn và sửa một video

Trong lúc FFmpeg dựng một video, xưởng chuẩn bị giọng đọc và phụ đề cho phần tiếp theo. Mỗi lần chỉ chạy một FFmpeg và một lượt tạo giọng. Xưởng duyệt kho nhạc và clip một lần cho cả loạt.

- **Mất điện hoặc tắt chương trình**. Bật lại `phuc-vu` hoặc chạy `chay`. Nếu dự án đã báo lỗi, sửa nguyên nhân rồi bấm **Thử lại** hoặc chạy `thu-lai <số>`.
- **Dùng lại phần đã xong**. Xưởng lưu tiến độ trong `video/_tien_do.json`. Các bản có lời đọc, thiết lập và tệp đầu ra còn khớp sẽ được giữ lại. Thay đổi kho clip hoặc nhạc phù hợp có thể khiến cả loạt cần dựng lại. Xưởng kiểm tra lại hình, tiếng và thời lượng trước khi chuyển sang bước duyệt hoặc đăng.
- **Dựng lại một bản**. Ở bước chờ duyệt video, chọn `ban_dai` hoặc tên phần như `phan_02` (không kèm `.mp4`). Có thể chọn `--giong HoaiMy` hoặc `--giong NamMinh`, dùng `--toc-do` với một trong các mức `-10`, `-5`, `0`, `5`, `10`, `15`, `20` phần trăm và thêm `--tat-nhac` nếu cần. Nếu bỏ qua các tùy chọn, xưởng dùng chỉ dẫn của đạo diễn và cài đặt nhạc hiện tại.
- **Giọng đọc** được lưu trong `video/_giong/` của mỗi dự án, tối đa một bản cho mỗi kịch bản. Nếu lời, giọng và tốc độ vẫn khớp, xưởng có thể dùng lại âm thanh và mốc từ sau lỗi dựng hoặc khi đổi nhạc, clip. Bản lưu hỏng sẽ được tạo lại. Có thể xóa riêng thư mục này để giải phóng dung lượng khi dự án đã dừng.
- **Phụ đề** được xuất thành tệp SRT UTF-8 cạnh mỗi MP4 mới dựng. Phụ đề in trên hình vẫn được giữ. Bản cũ chưa có SRT cần được dựng lại nếu bạn muốn có tệp rời.
- **Bản thay thế** có thể dùng đoạn nền hoặc nhạc khác. Xưởng chỉ thay tệp đã chọn khi bản mới đạt kiểm tra kỹ thuật. Các tệp khác giữ nguyên và các phòng AI đã duyệt không chạy lại. Dự án trở về trạng thái chờ duyệt, kể cả khi bạn bật tự đăng.

## 6. Lịch chạy và giờ yên tĩnh

**Đặt lịch ngay trên web**

1. Vào **Cài đặt → Lịch sản xuất**. Điền các mốc giờ trên máy chạy công ty, ví dụ `08:00, 14:30, 20:00`. Mỗi giờ tạo một dự án. Chương trình bỏ giờ trùng và nhận tối đa 24 mốc mỗi ngày.
2. Nếu cần, nhập khoảng nghỉ như `22:00-06:00, 12:00-13:00`. Việc đang chạy vẫn tiếp tục. Hệ thống xét lại các mốc còn trong ngày sau giờ nghỉ.
3. Nhập chủ đề dùng chung cho từng lượt hoặc để AI tự chọn. Chọn **Duyệt video trước khi đăng** để kiểm tra từng dự án. Nếu `final_review` trong YAML là `true`, lịch luôn yêu cầu duyệt.
4. Bấm **Lưu lịch**. Lịch được lưu trong cơ sở dữ liệu, giữ nguyên trạng thái công tắc **Lịch** ở **Tổng quan**. Nếu công tắc đang tắt, bật khi bạn sẵn sàng và giữ `phuc-vu` chạy. Thao tác lưu hoặc bật lịch sẽ bỏ qua các giờ đã qua.
5. **Dùng lịch trong YAML** xóa phần tùy chỉnh lịch trên web và lấy lại các mốc đã nạp lúc khởi động. Công tắc bật tắt trên web vẫn có hiệu lực.

Lịch sản xuất tạo dự án mới. Để giãn cách các video đăng trên từng kênh, xem [mục 11](#11-đăng-bài).

**Đặt lịch qua tệp cấu hình**

Bạn cũng có thể chỉnh mục `schedule` trong `companies/video_ai/company.yaml` rồi khởi động lại.

```yaml
schedule:
  enabled: true
  times: ["02:00", "14:00"]
  quiet_hours: ["23:00-06:00"]
  final_review: false
```

- `enabled`: bật/tắt chạy theo lịch (dùng với lệnh `phuc-vu`).
- `times`: các giờ trong ngày tự chạy tiếp việc.
- `final_review`: đặt `true` nếu muốn các việc chạy theo lịch dừng chờ bạn duyệt video đã dựng xong (như chế độ `final`).
- `quiet_hours`: khoảng giờ yên tĩnh, trong đó lịch tự động không khởi chạy việc mới (để máy yên khi bạn đang dùng).

(Xem file `company.yaml` hiện có để biết định dạng chính xác.)

## 7. Tự khởi động `phuc-vu` cùng Windows (Task Scheduler)

1. Mở **Task Scheduler** (Trình lập lịch tác vụ) và chọn **Create Task**.
2. Tab **Triggers**: New, chọn **At log on** (khi đăng nhập).
3. Tab **Actions**: New, **Program/script**: đường dẫn `congty.exe` (tìm bằng `where congty`), **Arguments**: `--company companies/video_ai phuc-vu`, **Start in**: thư mục dự án, ví dụ `D:\cong_ty_ai`.
4. Lưu lại. Từ lần đăng nhập sau chương trình tự chạy nền.

**Nhớ** đặt `schedule.enabled: true` trong `companies/video_ai/company.yaml` (mục 6). Nếu để `false`, `phuc-vu` chỉ chạy tiếp các dự án dang dở chứ không bao giờ tự bắt đầu việc theo lịch.

## 8. Bảng điều khiển

Bảng điều khiển là một trang web chạy ngay trên máy bạn, để xem và điều khiển công ty bằng chuột thay vì gõ lệnh.

![Trung tâm sản xuất với dữ liệu minh họa](docs/screenshots/dashboard.png)

**Cách mở**

- Chạy `congty --company companies/video_ai bang-dieu-khien`: chương trình tự mở trang trên trình duyệt.
- Nếu `phuc-vu` đang chạy sẵn (ví dụ đã cài tự khởi động ở mục 7), cứ chạy `bang-dieu-khien` như trên: lệnh chỉ mở trang của `phuc-vu` đang chạy rồi thoát, báo "phuc-vu đang chạy, đã mở bảng điều khiển". Hoặc tự mở trình duyệt và vào http://127.0.0.1:8765 . (`phuc-vu` cũng in địa chỉ này khi khởi động.)
- Nếu báo "Cổng 8765 đang bận" (một chương trình khác, không phải `phuc-vu`, đang dùng cổng này), thêm `--cong 8766` (hoặc số khác từ 1 đến 65535) vào lệnh. Không muốn bật trang thì thêm `--khong-web`.

**Giao việc mới**

Bấm **+ Giao việc mới**, nhập yêu cầu hoặc chọn một mẫu như **Bí ẩn**, **Hài hước**, **Cổ tích**. Chọn chế độ rồi bấm **Giao**. Chọn `final` nếu bạn muốn xem và chỉnh từng video trước khi đăng. Trên trang **Tổng quan**, bạn có thể đặt chế độ mặc định và bật hoặc tắt **Lịch**.

### Giao theo lô

![Nhập danh sách đề tài và kiểm tra dòng trùng](docs/screenshots/giao-lo.png)

1. Trong **+ Giao việc mới**, bấm **Giao theo lô**. Mỗi dòng là một dự án riêng, tối đa 4.000 ký tự mỗi dòng. Chọn **Thêm từ tệp TXT** để nối thêm dữ liệu từ [tệp mẫu](docs/de-tai.txt) hoặc tệp UTF-8 trên máy (tối đa 512 KiB).
2. Kiểm tra số dự án trước khi giao. Chương trình bỏ dòng trống, bỏ dòng trùng trong cùng lần gửi và giữ thứ tự ban đầu. Chữ hoa, chữ thường và khoảng trắng thừa được coi như nhau. Mỗi lô tối đa 30 dự án khác nhau. Gửi lại cả lô lần nữa sẽ tạo dự án mới.
3. Chọn chế độ chung. Mặc định của lô là `final`, mỗi dự án dừng ở bước duyệt video. Với `auto`, kênh đã bật tự đăng có thể đăng ngay khi dự án hoàn tất. Các dự án được xếp hàng theo thứ tự và có thể duyệt hoặc thử lại độc lập.

Có thể giao cùng tệp bằng dòng lệnh. Nếu chưa có `phuc-vu`, lệnh sẽ xử lý lần lượt đến lúc mỗi dự án xong, chờ duyệt, chờ hạn mức hoặc gặp lỗi.

```powershell
congty --company companies/video_ai giao-lo docs/de-tai.txt --che-do final
```

### Theo dõi sản xuất

- Bấm một bước trong **Luồng công việc** để tìm dự án đang ở bước đó. Bấm lại để bỏ lọc. Khi đang dựng, dòng dự án hiển thị số video xong, tệp đang xử lý và số bản đã dùng lại.
- Ô tìm kiếm nhận tên, mã dự án hoặc nội dung yêu cầu, kể cả khi bạn gõ không dấu. Bảng hiển thị 50 dự án mới nhất cùng tối đa 50 dự án chưa kết thúc gần đây, gộp những dòng trùng. Số lượng và bộ lọc áp dụng cho danh sách này.
- **Cần xử lý** gom các dự án chờ hạn mức, dự án lỗi và dự án có bài đăng lỗi. Xem lý do trong **Chi tiết**. Sau khi khắc phục, dùng **Thử lại** cho dự án lỗi. Để xử lý bài đăng lỗi, mở **Đăng bài** rồi chọn **Lỗi**.
- Bấm **Xem duyệt** để đến đúng thẻ cần duyệt. Biểu tượng thư mục mở thư mục dự án trên máy Windows. Khi dự án xong, dòng dự án cho biết số bài chờ, đã đăng hoặc lỗi. Bấm **Chi tiết** để xem tệp và chọn tài khoản đăng.
- **Nhật ký hoạt động** hiển thị sự kiện mới nhất ở trên. **Đội ngũ AI** cho biết ai đang làm, ai rảnh và khi nào hạn mức mở lại. Các thanh hạn mức 5 giờ và tuần là số ước tính.

**Duyệt ngay trên trang** (mục "Chờ duyệt"):

- Bước **ý tưởng**: mỗi ý tưởng có một nút **Chọn**. Bấm **Chọn** là duyệt luôn ý tưởng đó, không cần bấm gì thêm.
- Bước **truyện**: đọc truyện rồi bấm **Duyệt**.
- Ở bước **video**, chọn bản dài hoặc phần cần xem từ **Video đang xem** rồi bấm phát. Muốn đổi giọng, tốc độ hoặc tắt nhạc riêng cho bản này, chỉnh các ô bên cạnh và bấm **Dựng lại bản này**. Xưởng sẽ dừng để bạn xem lại kết quả.
- Bấm **Tải MP4** hoặc **Tải phụ đề SRT** dưới trình phát để lấy đúng bản đang chọn. Trong **Chi tiết**, bấm **Sao chép nội dung** để lấy phần bài đăng nếu đã có.
- Bấm **Đạt** khi đã ưng **toàn bộ dự án**. Lúc này các tài khoản bật tự đăng có thể bắt đầu đăng theo lịch.
- Muốn làm lại bước ý tưởng hoặc truyện: viết góp ý vào ô bên cạnh rồi bấm **Trả lại**.
- Muốn bỏ dự án: bấm **Bỏ**, nút đổi thành "Bấm lần nữa để bỏ"; bấm thêm lần nữa trong 3 giây thì dự án mới bị bỏ (quá 3 giây nút tự trở lại như cũ). Cách này cũng dùng cho nút **Bỏ** của dự án lỗi.

Bấm nhầm hai lần cũng không sao, trang sẽ báo dự án không còn chờ duyệt. Việc làm tiếp do `phuc-vu` đảm nhiệm, nên có thể mất vài giây mới thấy dự án chạy.

### Văn phòng 3D (trang **Văn phòng**)

Bấm **Văn phòng** trên thanh chọn trang. Trang này cho thấy cùng công ty dưới dạng một văn phòng 3D, cập nhật mỗi 2 giây như trang Tổng quan.

![Văn phòng 3D](docs/screenshots/van-phong.png)

**Phòng**
- Mỗi phòng ban là một phòng: Ý tưởng, Content, Tạo nội dung, Đạo diễn.
- Có thêm **Xưởng video**, **Phòng họp CEO** và **Góc nghỉ**.
- Phòng lấy theo file cấu hình công ty, nên công ty khác có phòng của công ty đó.

**Nhân vật:** mỗi AI là một nhân vật. Màu cam đất là Claude, xanh dương là Gemini.
- **Đang làm:** đứng ở bàn trong phòng đang làm, nhún nhẹ. Nhãn trên đầu ghi việc đang làm và thời gian đã chạy.
- **Rảnh tay:** ngồi ở Góc nghỉ. Riêng Claude (CEO) ngồi ở Phòng họp CEO, khi chấm bài của phòng nào thì đi sang phòng đó.
- **Hết hạn mức:** nằm ngủ, mờ đi, nhãn ghi giờ mở lại.
- Đổi việc thì nhân vật đi bộ sang phòng mới.
- AI đang làm cho công ty khác thì vẫn ở chỗ quen (Góc nghỉ hoặc Phòng họp CEO), nhãn ghi việc đang làm.

**Dấu hiệu trên phòng**
- Phòng có người đang làm thì **sáng đèn**: sàn sáng hơn, màn hình bật, nhãn tên phòng chuyển màu cam.
- Nhãn tên phòng ghi số dự án đang ở phòng đó.
- Phòng có dự án **chờ duyệt** có dấu **!** màu cam.

**Cách dùng**
- Kéo chuột trái để xoay, lăn chuột để phóng to/thu nhỏ, kéo chuột phải để dời khung. Bấm **Về góc nhìn ban đầu** để nhìn lại toàn cảnh.
- Bấm **nhãn tên một AI**: hiện thẻ ghi trạng thái, việc đang làm, thanh hạn mức 5 giờ và tuần (ước tính), các phòng ban AI đó thuộc về.
- Bấm **nhãn tên một phòng**: hiện danh sách dự án đang ở phòng đó. Bấm một dự án để mở ngăn chi tiết.
  - Có dự án chờ duyệt thì có nút **Duyệt ở Tổng quan**. Việc duyệt vẫn làm ở mục "Chờ duyệt" của trang Tổng quan.
  - Bấm **Đóng**, phím Esc hoặc bấm ra ngoài để đóng thẻ.

**Cột bên phải**
- **Giao việc nhanh cho CEO:** gõ yêu cầu, chọn chế độ, bấm **Giao**. Kết quả giống nút **+ Giao việc mới**.
- Khi có dự án chờ duyệt, dòng "N dự án chờ duyệt" đưa bạn về Tổng quan.
- **Nhật ký sống:** giống mục Nhật ký ở Tổng quan.

**Cần biết về Văn phòng**
- Thư viện 3D (three.js) nằm sẵn trong chương trình, **không cần internet**. Nó chỉ tải khi mở trang Văn phòng, nên trang Tổng quan vẫn nhanh.
- Cảnh chỉ vẽ khi trang Văn phòng đang mở và cửa sổ đang hiện. Chuyển sang trang khác hoặc thu nhỏ trình duyệt thì cảnh dừng, đỡ tốn máy.
- Máy hoặc trình duyệt không hỗ trợ 3D (WebGL) thì trang báo "Máy/trình duyệt này không hiển thị được 3D". Phần giao việc và nhật ký vẫn dùng bình thường. Thường cập nhật trình duyệt (Chrome, Edge) và driver card màn hình là chạy được.
- Windows đang bật "giảm hiệu ứng chuyển động" thì nhân vật đổi chỗ ngay, không đi bộ.

**Cần biết**

- Trang chỉ hoạt động **khi `phuc-vu` hoặc `bang-dieu-khien` đang chạy**. Nếu chương trình dừng, trang hiện dải đỏ "Mất kết nối với phuc-vu" và tự thử lại.
- Trang chỉ mở được **trên chính máy này**, máy khác trong mạng không vào được.
- Nếu đã cài tự khởi động bằng Task Scheduler (mục 7), thì mỗi lần đăng nhập Windows bạn cũng có sẵn bảng điều khiển ở http://127.0.0.1:8765 .

## 9. Nhạc nền

Chương trình có thể trộn một bản nhạc nhẹ dưới giọng kể. Nhạc tự nhỏ đi khi có tiếng đọc, mở đầu nhỏ dần vào trong 2 giây, kết thúc nhỏ dần trong 3 giây, và tự lặp lại nếu bài ngắn hơn video.

**Bỏ nhạc vào đâu**: thư mục `companies/video_ai/nhac/`. Nhận các file `.mp3`, `.m4a`, `.wav`, `.ogg`. Tùy chọn: chia vào các thư mục con theo không khí, ví dụ `rung-ron`, `buon`, `hoi-hop`. Giống như clip gameplay (mục 4), Phòng Đạo diễn nhận danh sách tên thư mục con và chọn một cái hợp với truyện; nếu Đạo diễn chọn `không` thì video đó **không có nhạc**; không có thư mục con hợp thì lấy bài bất kỳ. Chưa có file nhạc nào thì video làm bình thường, không nhạc. File nhạc hỏng cũng không làm hỏng dự án: video vẫn dựng xong, chỉ không có nhạc (nhật ký ghi một dòng).

**Chỉ dùng nhạc miễn phí bản quyền (royalty-free)**. Nhạc có bản quyền (bài hát trên radio, nhạc phim, nhạc tải từ nơi không rõ nguồn) có thể khiến YouTube gỡ video, chặn video ở một số nước, hoặc chuyển tiền quảng cáo cho chủ bài nhạc; TikTok và Facebook cũng xử lý tương tự. Nơi lấy nhạc an toàn, ví dụ:

- **YouTube Audio Library** (Thư viện âm thanh trong YouTube Studio): nhạc miễn phí, nhớ đọc điều kiện từng bài (một số bài cần ghi nguồn).
- Các kho nhạc miễn phí bản quyền khác (Pixabay Music, Free Music Archive, bài đăng ký giấy phép Creative Commons...): luôn đọc giấy phép, chỉ dùng bài cho phép dùng thương mại và đăng lại trên video.

Hãy giữ lại giấy phép hoặc đường dẫn của bài nhạc phòng khi bị khiếu nại.

**Chỉnh trong bảng điều khiển**: mở trang **Cài đặt** (thanh trên cùng, cạnh Tổng quan, Đăng bài, Tài khoản). Các ô tự lưu khi đổi:

- **Nhạc nền**: công tắc bật/tắt cho mọi video. Tắt thì không có nhạc.
- **Âm lượng nhạc (dB)**: thanh trượt so với giọng kể, từ -40 (gần như không nghe) đến 0 (to bằng giọng). Mặc định -18. Nghe thấy nhạc át giọng thì kéo về phía -40.

Cài đặt chỉ áp dụng cho video làm **từ lúc đổi trở đi**; video đã dựng xong không bị làm lại.

## 10. Chuẩn bị đăng bài tự động (làm một lần cho mỗi nền tảng)

Chương trình có thể tự đăng video lên YouTube, TikTok, Facebook (Trang) và Instagram. Để làm việc đó, **mỗi nền tảng cần một "ứng dụng" của chính bạn** (do bạn tạo trên trang nhà phát triển của nền tảng, miễn phí). Chương trình không dùng ứng dụng của ai khác, và mã bí mật của bạn chỉ nằm trên máy này (Windows mã hóa file `%APPDATA%\congty\secrets.json`), không nằm trong thư mục dự án và không bao giờ hiện lại trên trang.

Mở trang **Tài khoản** của bảng điều khiển trước:

![Trang Tài khoản](docs/screenshots/tai-khoan.png)

Mỗi nền tảng có một khung. Trong khung có: ô **Client ID** và **Client Secret** (mục "1. Ứng dụng của bạn"), nút **Lưu**, và ô **Địa chỉ chuyển hướng (Redirect URI)** kèm nút **Chép**. Địa chỉ đó có dạng:

- YouTube: `http://127.0.0.1:8765/oauth/youtube/callback`
- TikTok: `http://127.0.0.1:8765/oauth/tiktok/callback`
- Facebook: `http://localhost:8765/oauth/facebook/callback`
- Instagram: `http://localhost:8765/oauth/instagram/callback`

Chú ý: hai địa chỉ của Meta (Facebook, Instagram) dùng `localhost`, còn YouTube và TikTok dùng `127.0.0.1`. Đây là cố ý: Meta chỉ cho phép địa chỉ `http://` khi nó là `localhost` (và ứng dụng ở chế độ Development). Cứ chép đúng từng ký tự như trang Tài khoản hiện.

Số `8765` là cổng mặc định. **Hãy dùng đúng địa chỉ trang Tài khoản đang hiện** (nếu bạn chạy với `--cong` khác thì số khác), bấm **Chép** rồi dán, đừng gõ tay. Nếu sau này đổi cổng thì phải cập nhật lại địa chỉ ở trang nhà phát triển (trừ ứng dụng Google kiểu Desktop, xem dưới).

Cách làm chung: tạo ứng dụng trên trang nhà phát triển → khai địa chỉ chuyển hướng → chép **Client ID** (TikTok gọi là Client key, Meta gọi là App ID) và **Client Secret** → dán vào khung tương ứng trên trang Tài khoản → bấm **Lưu** → bấm nút thêm tài khoản (ví dụ **Thêm tài khoản**) → trình duyệt mở trang đăng nhập của nền tảng → đồng ý → trang báo "Đã kết nối". Chỉ làm bằng trình duyệt trên chính máy này.

Giao diện các trang nhà phát triển hay đổi tên mục; nếu chỗ nào khác mô tả dưới đây thì tìm mục có nghĩa gần nhất.

### 10.1. YouTube (Google Cloud)

1. Vào https://console.cloud.google.com/ , đăng nhập bằng tài khoản Google **chủ kênh YouTube**, tạo một **Project** mới (tên tùy ý, ví dụ "Cong ty AI").
2. **APIs & Services → Library**, tìm **YouTube Data API v3**, bấm **Enable**.
3. **APIs & Services → OAuth consent screen** (màn hình đồng ý): chọn User type **External**, điền tên ứng dụng và email của bạn. Ở bước **Test users**, **thêm chính email Google của bạn**. Chương trình xin hai quyền: tải video lên (`youtube.upload`) và xem thông tin kênh (`youtube.readonly`).
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**, **Application type = Desktop app**, đặt tên rồi tạo. Chép **Client ID** và **Client secret** dán vào khung YouTube trên trang Tài khoản, bấm **Lưu**.
5. Bấm **Thêm tài khoản**, chọn đúng kênh và đồng ý. Google có thể cảnh báo "Google hasn't verified this app" (vì app của bạn): bấm **Advanced → Go to ... (unsafe)**; đây là ứng dụng của chính bạn nên an toàn.

Về địa chỉ chuyển hướng: với kiểu **Desktop app**, Google tự chấp nhận địa chỉ `http://127.0.0.1:<cổng bất kỳ>/...` nên **không cần khai gì thêm**. Nếu lỡ tạo kiểu **Web application** thì bắt buộc thêm đúng nguyên văn địa chỉ ở trang Tài khoản vào **Authorized redirect URIs**, nếu không Google báo lỗi `redirect_uri_mismatch`. Cách dễ nhất là dùng Desktop app.

**Quan trọng, đăng nhập lại mỗi 7 ngày:** khi ứng dụng Google còn ở trạng thái **Testing**, Google tự hủy quyền truy cập sau **7 ngày**, bạn sẽ phải bấm **Đăng nhập lại** mỗi tuần. Để hết phiền: vào **OAuth consent screen → Publishing status → Publish app** (chuyển sang **In production**). Dùng riêng một mình vẫn được, **không cần nộp Google duyệt** và bạn vẫn là người dùng duy nhất; chỉ có màn hình cảnh báo "chưa xác minh" như trên mỗi lần đăng nhập. Làm bước này **trước** khi bấm **Thêm tài khoản** thì khỏi phải đăng nhập lại.

**Vì sao video YouTube chỉ mình bạn xem được, và cách mở công khai**: các dự án Google Cloud tạo từ 28/07/2020 mà **chưa qua kiểm tra của YouTube** thì mọi video tải lên bằng API đều bị khóa ở chế độ **Riêng tư (private)**, kể cả khi ứng dụng đã Publish. Muốn đăng công khai, nộp **YouTube API Services - Audit and Quota Extension Form** (tìm bằng từ khóa đó trên trang YouTube Data API, mục "Compliance Audits"): khai dự án Google Cloud của bạn, mô tả cách dùng (đăng video truyện của chính bạn lên kênh của chính bạn), rồi chờ YouTube trả lời (vài ngày đến vài tuần; có thể bị hỏi thêm). **Chỉ khi Google xác nhận đã duyệt** mới vào trang **Tài khoản**, khung YouTube, bật công tắc **Ứng dụng đã qua kiểm duyệt**; từ lúc đó video mới được đăng công khai. Bật sớm thì YouTube vẫn khóa video ở chế độ riêng tư, chỉ thêm rối. Trong lúc chờ, bạn vẫn có thể vào YouTube Studio đổi từng video sang Công khai bằng tay.

### 10.2. TikTok (TikTok for Developers)

1. Vào https://developers.tiktok.com/ , đăng nhập bằng tài khoản TikTok, bấm **Manage apps → Connect an app** (tạo app), điền tên, mô tả, danh mục, đường dẫn Điều khoản/Quyền riêng tư (có thể dùng trang giới thiệu của bạn).
2. Trong app, **Add products**: thêm **Login Kit** và **Content Posting API**.
3. **Login Kit**: cấu hình nền tảng **Desktop**, ở **Redirect URI** dán địa chỉ TikTok từ trang Tài khoản (`http://127.0.0.1:8765/oauth/tiktok/callback`).
4. **Content Posting API**: bật **Direct Post**. Hai quyền (scope) cần: `user.info.basic` và `video.publish`.
5. Chép **Client key** và **Client secret** dán vào khung TikTok trên trang Tài khoản, bấm **Lưu**, rồi **Thêm tài khoản**.

**Vì sao video TikTok chỉ mình bạn xem được**: app chưa qua **kiểm duyệt (audit)** của TikTok chỉ được đăng ở chế độ riêng tư (`SELF_ONLY`), và tài khoản TikTok của bạn cũng phải để ở chế độ **riêng tư** trong lúc đăng. Muốn đăng công khai: sau khi chạy thử ổn, trong trang app của bạn trên TikTok for Developers nộp yêu cầu **audit** cho Content Posting API (mô tả cách dùng, quay video demo; TikTok trả lời sau vài ngày đến vài tuần). Khi TikTok báo đã duyệt, bật công tắc **Ứng dụng đã qua kiểm duyệt** trong khung TikTok trên trang Tài khoản; từ lúc đó video mới đăng công khai. Đừng bật công tắc này khi chưa được duyệt, vì TikTok sẽ từ chối bài đăng.

### 10.3. Facebook và Instagram (Meta for Developers)

Hai nền tảng dùng **chung một ứng dụng Meta** và chung một khung trên trang Tài khoản.

1. Vào https://developers.facebook.com/ , đăng nhập bằng tài khoản Facebook **quản trị Trang** cần đăng, đăng ký làm nhà phát triển, rồi **Create app**. Chọn loại **Business** (hoặc mục tiêu tương đương "Other / Business") và thêm sản phẩm **Facebook Login**.
2. **Facebook Login → Settings → Valid OAuth Redirect URIs**: dán **cả hai** địa chỉ (Facebook và Instagram) từ trang Tài khoản:
   `http://localhost:8765/oauth/facebook/callback` và `http://localhost:8765/oauth/instagram/callback`
3. **Giữ ứng dụng ở chế độ Development** (công tắc chế độ ở thanh trên cùng của trang app; **đừng** chuyển sang Live). Ở chế độ này địa chỉ `http://` trên máy bạn dùng được và bạn (quản trị viên của app) dùng đủ quyền mà **không cần Meta duyệt (App Review)**. Chuyển Live sẽ đòi duyệt app và địa chỉ `https://`. Nếu Meta vẫn báo địa chỉ chuyển hướng không hợp lệ ("URL blocked" / "redirect_uri isn't an allowed URL"): kiểm tra ứng dụng đang ở **Development**, tài khoản bạn đang đăng nhập là quản trị viên/nhà phát triển của app, và địa chỉ trong **Valid OAuth Redirect URIs** khớp **từng ký tự** với trang Tài khoản (đúng `localhost`, đúng cổng, không có dấu `/` thừa).
4. **App settings → Basic**: chép **App ID** và **App Secret** dán vào khung "Ứng dụng Meta" trên trang Tài khoản, bấm **Lưu**.
5. Bấm **Thêm Trang Facebook**, đăng nhập, cho phép các quyền được hỏi (chương trình xin: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`; thêm `instagram_basic`, `instagram_content_publish` cho Instagram). Chọn đúng Trang ở trang "Chọn Trang Facebook" rồi bấm **Lưu**.
6. Instagram: tài khoản Instagram phải là loại **Chuyên nghiệp (Professional: Creator hoặc Business)** và đã **liên kết với Trang Facebook** ở bước 5 (trên Instagram: Cài đặt → Loại tài khoản; trên Trang Facebook: Cài đặt → Tài khoản được liên kết). Sau đó bấm **Thêm tài khoản Instagram**.

Điều cần biết về Meta:

- Facebook: video **ngắn** (phần) đăng thành **Reels** của Trang, nhưng Reels chỉ cho **Trang**, không cho trang cá nhân, và tối đa **90 giây**. Phần dài hơn 90 giây đăng thành **video thường trên Trang** (hiện ở bảng điều khiển là "Video trên Trang").
- Instagram: Reels tối đa 15 phút; video dài hơn thì bị đánh dấu lỗi vĩnh viễn kèm lý do.
- **Trang Facebook** không phải đăng nhập lại định kỳ: chương trình dùng mã của Trang, loại mã này không hết hạn (chỉ mất khi bạn đổi mật khẩu Facebook, gỡ quyền của app hoặc thôi làm quản trị Trang; khi đó tài khoản hiện **Cần đăng nhập lại**).
- **Instagram**: quyền truy cập chỉ sống khoảng **60 ngày**. Khi còn nhiều hơn 7 ngày tài khoản hiện "Đang hoạt động · còn N ngày"; còn 7 ngày trở xuống thì hiện **Còn N ngày** (hoặc **Hết hạn trong hôm nay**) kèm thông báo, hết hạn thì **Cần đăng nhập lại** (xem mục 12).

## 11. Đăng bài

Mở **Đăng bài** trên thanh điều hướng để theo dõi các kênh.

### Thêm tài khoản, tự đăng, giãn cách

![Trang Đăng bài](docs/screenshots/dang-bai.png)

- Mỗi tài khoản đã thêm hiện ở trang **Tài khoản** kèm trạng thái ("Đang hoạt động", "Đang hoạt động · còn N ngày" cho tài khoản có hạn như Instagram, "Còn N ngày" hoặc "Hết hạn trong hôm nay" khi sắp hết hạn, "Cần đăng nhập lại"), công tắc **Tự đăng** và nút **Gỡ** (bấm lần nữa để xác nhận gỡ).
- Bật **Tự đăng** cho tài khoản nào thì **mỗi dự án vừa xong** sẽ tự xếp bài lên tài khoản đó. Tài khoản đang "Cần đăng nhập lại" vẫn được xếp bài: bài giữ ở **Chờ** và đăng sau khi bạn đăng nhập lại (xem mục 12). `phuc-vu` (hoặc bảng điều khiển đang chạy) phải đang bật thì bài mới được đăng. Hàng đăng có một luồng riêng, kiểm tra định kỳ khi AI hoặc FFmpeg đang bận. Giữa các lượt, luồng chờ tối đa 15 giây. Việc tải lên còn phụ thuộc mạng, thời gian xử lý của nền tảng và khoảng cách đăng. Khi dừng dịch vụ, chương trình chờ lượt tải đang chạy kết thúc trước khi nhả khóa.
- Muốn đăng thủ công một dự án: bấm **Chi tiết** ở dòng dự án, cuối ngăn chi tiết có mục **ĐĂNG**: tick các tài khoản rồi bấm **Đăng**. Bài của dự án hiện ngay bên dưới.
- Bài nào lên đâu: `ban_dai.mp4` đăng lên **YouTube** (video dài); mỗi `phan_XX.mp4` đăng lên **YouTube Shorts**, **TikTok**, **Facebook Reels** (Trang) và **Instagram Reels**, theo các tài khoản bạn đã thêm.
- **Khoảng cách đăng**: video dài đăng ngay, các phần đăng lần lượt Phần 1, Phần 2, ... cách nhau một khoảng. Chỉnh ở trang **Cài đặt → Khoảng cách đăng (giờ)**, từ 0 đến 48, mặc định 3. Mỗi tài khoản có hàng riêng, ví dụ YouTube: video dài ngay, Phần 1 sau 3 giờ, Phần 2 sau 6 giờ. Bài trễ giờ (ví dụ lúc máy tắt) thì bài đầu của tài khoản đăng ngay, các bài còn lại tính giãn cách lại từ lúc đó. Khoảng cách luôn tính từ lúc bài trước **thật sự lên** (hoặc lúc bạn bấm **Đánh dấu đã đăng**), nên một bài lên trễ thì bài sau cũng lùi theo, không bao giờ hai bài sát nhau.

### Theo dõi bài đăng

Trang **Đăng bài** có năm nút lọc: **Chờ**, **Đang tải**, **Đã đăng**, **Lỗi** (hiện số bài lỗi nếu có), **Đã hủy**. Bài đã đăng có liên kết **Xem bài đăng ↗**. Trạng thái bài: Chờ đăng → Đang tải lên → Đã đăng, hoặc Lỗi; bài bạn bấm **Hủy** thành **Đã hủy** (vẫn giữ lại, nên bấm Đăng lần nữa cho dự án đó hay tự đăng cũng không tạo lại bài này; muốn đăng thì lọc **Đã hủy**, bấm **Đăng lại**). Lỗi tạm thời (mạng rớt, nền tảng bận) tự thử lại sau 5 phút, 30 phút, 2 giờ (tối đa 3 lần); lỗi vĩnh viễn (video bị từ chối, quyền sai...) dừng ngay, kèm lý do ở dòng bài.

Video TikTok đăng ở chế độ riêng tư thường **không có liên kết** "Xem bài đăng" (chưa có địa chỉ công khai); vào app TikTok để xem.

## 12. Khi gặp sự cố đăng bài

**"Cần đăng nhập lại"** (chấm đỏ ở trang Tài khoản, kèm thông báo): quyền truy cập đã hết hạn hoặc bị thu hồi. Bấm **Đăng nhập lại** cạnh tài khoản (hoặc nút thêm tài khoản của nền tảng đó), đăng nhập và đồng ý. Bài của tài khoản này vẫn **giữ ở trạng thái Chờ** và sẽ đăng sau khi đăng nhập lại, không mất gì.

**"Còn N ngày"** hoặc **"Hết hạn trong hôm nay"** (màu cam): thường gặp ở Instagram (quyền Meta sống khoảng 60 ngày; Trang Facebook thì không hết hạn), cho biết quyền truy cập sắp hết hạn trong N ngày. Bấm **Đăng nhập lại** cho sớm, không cần đợi hết hạn. Với YouTube, nếu mỗi tuần đều phải đăng nhập lại thì ứng dụng Google còn ở chế độ Testing, xem 10.1.

**"Không rõ đã đăng xong chưa — kiểm tra trên nền tảng rồi bấm Thử lại hoặc Đánh dấu đã đăng"**: chương trình bị tắt hoặc lỗi giữa lúc đang tải một video, nên không biết bài đã lên chưa (và chương trình **không tự đăng lại** để tránh đăng trùng). Làm như sau:

1. Mở kênh/Trang/tài khoản đó trên YouTube, TikTok, Facebook hoặc Instagram, xem video đã có chưa.
2. **Đã có**: ở trang **Đăng bài**, lọc **Lỗi**, bấm **Đánh dấu đã đăng** (bấm lần nữa để xác nhận).
3. **Chưa có**: bấm **Thử lại**; bài quay về Chờ và đăng ở lượt tới.
4. Không muốn đăng bài này nữa: bấm **Hủy** (bấm lần nữa để xác nhận). Bài chuyển sang **Đã hủy** và không bao giờ tự đăng lại.

**"Đã đạt giới hạn đăng trong ngày — sẽ thử lại sau"**: nền tảng giới hạn số video mỗi ngày (YouTube có hạn mức API hằng ngày; TikTok/Instagram cũng giới hạn). Không cần làm gì, bài tự thử lại sau nửa đêm.

**Lỗi khi bấm Thêm tài khoản** (trang báo "Chưa kết nối được"): thường do sai Client ID/Secret, sai địa chỉ chuyển hướng (không giống từng ký tự với trang Tài khoản), chưa thêm email của bạn vào Test users (YouTube) hoặc app Meta không ở Development. Sửa ở trang nhà phát triển rồi thử lại; chưa có gì được lưu.

## 13. Lưu ý

- Các thanh hạn mức (5 giờ, tuần) trong `trang-thai` chỉ là **ước tính** dựa trên số lần chương trình đã gọi mỗi thợ, không phải số liệu thật từ hãng. Chỉnh `runs_per_5h`, `runs_per_week` trong `workers.yaml` cho sát gói của bạn. Khi một thợ báo hết hạn mức, chương trình tự chuyển sang thợ khác hoặc chờ.
- **Nội dung**: chỉ làm truyện gốc hoặc phóng tác truyện dân gian không còn bản quyền. Không yêu cầu chép truyện của người khác. Trưởng nhóm sẽ trả về những bản có dấu hiệu chép.
- Nếu gặp lỗi (dự án ở trạng thái "lỗi"), chạy `trang-thai` để xem nhật ký, sửa nguyên nhân rồi chạy `thu-lai <số>`. Các bước đã xong được giữ nguyên, chỉ làm tiếp từ bước bị lỗi. (`chay` chỉ chạy tiếp các dự án đang chạy dở hoặc chờ hạn mức, không động tới dự án lỗi.)
- Chương trình dùng thông báo Windows (góc phải màn hình) đứng tên Windows PowerShell, tiêu đề "Công ty AI".

## 14. Mở bảng điều khiển từ xa (điện thoại, máy khác) qua Cloudflare Tunnel

Chương trình vẫn chạy trên máy Windows của bạn. Cloudflare Tunnel mở một đường vào riêng từ tên miền của bạn (ví dụ `https://congty.tenmien.com`) tới bảng điều khiển ở `127.0.0.1:8765`, không cần mở cổng modem. **Máy phải đang bật và đang chạy `phuc-vu`** thì mới vào được.

Bảng điều khiển **không có mật khẩu** (ai vào được là giao việc, đăng bài lên kênh của bạn được). Vì vậy bắt buộc phải có **Cloudflare Access** (trang đăng nhập của Cloudflare, gửi mã về email của bạn). Để chắc chắn, chương trình từ chối mọi yêu cầu đi qua tên miền mà không có dấu của Access và báo "Chưa bật Cloudflare Access".

**Không dùng Cloudflare Workers/Pages cho chương trình này.** Nếu trước đó bạn đã nối repo GitHub với một dự án Workers (ví dụ `congtyaivideo`), hãy xóa dự án đó (Workers & Pages → chọn dự án → Settings → Delete) hoặc ngắt kết nối Git, để nó thôi báo "build failed" mỗi lần có code mới.

### Cần có

- Tài khoản Cloudflare và **một tên miền đã thêm vào Cloudflare** (Tunnel cần tên miền riêng; địa chỉ `*.workers.dev` không dùng được).
- Lần đầu vào **Zero Trust** Cloudflare sẽ hỏi tên nhóm (team name) và gói: chọn gói **Free**.

### Bước 1. Bật đăng nhập bằng mã email (làm trước, một lần)

Zero Trust → **Integrations → Identity providers** (tên menu có thể khác chút theo thời điểm) → **Add new** → **One-time PIN**. Không có bước này thì Access không gửi mã đăng nhập.

### Bước 2. Tạo ứng dụng Access (khóa cửa trước khi mở đường)

Zero Trust → **Access → Applications** → **Add an application** → **Self-hosted**:

- **Domain**: tên miền con bạn sẽ dùng, ví dụ `congty` + `tenmien.com`.
- **Policy**: Action **Allow**, Include **Emails**: email của bạn (thêm email người khác nếu muốn cho họ vào).
- **Session duration**: tùy bạn, ví dụ 24 giờ hoặc 1 tuần.
- Lưu lại.

### Bước 3. Tạo Tunnel và cài vào máy Windows

1. Cloudflare → **Networking → Tunnels** (hoặc Zero Trust → Networks → Tunnels) → **Create a tunnel** → loại **Cloudflared** → đặt tên, ví dụ `may-congty`.
2. Màn hình cài đặt chọn **Windows**, tải `cloudflared`, rồi mở **PowerShell bằng quyền Administrator** và dán đúng lệnh Cloudflare hiện ra, dạng:
   `cloudflared.exe service install <MÃ-TUNNEL-DÀI>`
   Lệnh này cài Tunnel thành dịch vụ Windows, tự chạy khi bật máy. **Mã tunnel là bí mật**, đừng gửi cho ai.
3. Thêm **Published application** (route) cho tunnel:
   - **Subdomain / Domain**: đúng tên miền ở bước 2 (ví dụ `congty.tenmien.com`).
   - **Service**: Type **HTTP**, URL `127.0.0.1:8765`.
   - Lưu.

### Bước 4. Cho chương trình nhận tên miền đó

Chạy `phuc-vu` (hoặc `bang-dieu-khien`) kèm `--ten-mien`:

`congty --company companies/video_ai phuc-vu --ten-mien congty.tenmien.com`

Nếu dùng Task Scheduler (mục 7), thêm `--ten-mien congty.tenmien.com` vào cuối ô **Arguments**. Nếu đổi `--cong`, nhớ đổi URL của Tunnel cho khớp.

### Bước 5. Thử

Trên điện thoại (tắt Wi-Fi nhà để chắc là đi qua mạng ngoài), mở `https://congty.tenmien.com`. Cloudflare hiện trang đăng nhập → nhập email → nhập mã gửi về mail → thấy bảng điều khiển.

- Báo **"Chưa bật Cloudflare Access"**: ứng dụng Access ở bước 2 chưa đúng tên miền. Sửa lại cho khớp từng chữ.
- Báo **"Host không hợp lệ"**: quên `--ten-mien` hoặc gõ sai tên miền ở bước 4.
- Lỗi 502 / 1033 của Cloudflare: máy đang tắt, `phuc-vu` chưa chạy, hoặc dịch vụ cloudflared chưa chạy (mở **Services** của Windows, tìm *Cloudflared agent*, bấm Start).

### Làm được và chưa làm được khi ở xa

- Được: xem sơ đồ, văn phòng 3D, nhật ký; giao việc; duyệt / trả lại / bỏ dự án; xem video; đăng bài; chỉnh cài đặt.
- Chưa: **kết nối tài khoản mạng xã hội mới** (YouTube, TikTok, Facebook, Instagram), vì các hãng chỉ trả kết quả đăng nhập về `127.0.0.1` trên chính máy chạy chương trình. Việc này làm một lần ngay trên máy.
- Nút **Mở thư mục** mở thư mục trên máy Windows, không mở trên điện thoại.
