# Hướng dẫn cài đặt và sử dụng (Windows)

## 1. Chương trình này là gì?

Đây là một "công ty AI" làm video truyện tiếng Việt. Bạn giao một yêu cầu (ví dụ: "truyện ma về trường học ban đêm"), các "phòng ban" lần lượt làm việc: Ý tưởng, Content (viết truyện), Tạo nội dung (chia kịch bản, soạn tiêu đề và hashtag), Đạo diễn (chọn giọng đọc), rồi dựng video. Mỗi phòng do một AI (Claude, ChatGPT hoặc Gemini) làm; Claude đóng vai trưởng nhóm, kiểm tra chất lượng và trả về làm lại nếu chưa đạt.

Kết quả nằm trong thư mục `companies/video_ai/du_an/<ngày>_<tên-truyện>/`: truyện, kịch bản, nội dung đăng bài (`dang_bai.md`) và thư mục `video/` gồm một video dài (`ban_dai.mp4`) và nhiều video ngắn (`phan_01.mp4`, `phan_02.mp4`, ...).

## 2. Cài đặt (làm một lần)

1. **Python 3.11 trở lên**: tải ở https://www.python.org/downloads/ . Khi cài, nhớ **tick vào ô "Add Python to PATH"**.
2. **ffmpeg** (để dựng video): mở PowerShell và gõ
   `winget install Gyan.FFmpeg`
   Sau đó đóng và mở lại PowerShell. Kiểm tra bằng `ffmpeg -version`.
3. **Cài chương trình**: trong PowerShell, đi tới thư mục dự án (ví dụ `cd D:\cong_ty_ai`) rồi gõ
   `pip install -e . edge-tts`
   Kiểm tra bằng `congty --help` (hoặc `python -m congty --help`).

## 3. Cài và đăng nhập ba công cụ AI

Cần ba chương trình dòng lệnh. Làm theo hướng dẫn chính thức của từng hãng để cài, rồi đăng nhập tài khoản của bạn:

- **Claude Code** (lệnh `claude`)
- **Codex CLI** của ChatGPT (lệnh `codex`)
- **Gemini CLI** (lệnh `gemini`)

Kiểm tra từng cái chạy được: mở PowerShell, gõ lệnh (ví dụ `claude`), nhập một câu ngắn như "xin chào" và xem nó có trả lời không. Nếu nó đòi đăng nhập thì đăng nhập xong rồi thử lại.

### Chỉnh `workers.yaml` nếu cần

File `workers.yaml` ở thư mục gốc khai báo cách gọi từng AI (dòng `command`). Các tham số dòng lệnh có thể khác tùy phiên bản bạn cài, nên **có thể phải sửa lại**. Cách thử một thợ: chạy đúng dòng `command` trong PowerShell, ví dụ

`echo "Viết một câu chào" | claude -p --output-format text`

Nếu nó in ra câu trả lời là đúng. Nếu báo lỗi tham số, xem `claude --help` (hoặc `codex exec --help`, `gemini --help`) rồi sửa dòng `command` cho khớp. Chương trình gửi nội dung yêu cầu qua đầu vào chuẩn (stdin).

### Dùng tài khoản thứ hai (tùy chọn)

Thêm một thợ mới trong `workers.yaml`, chép khối của thợ cũ, đổi `id`, và thêm `env` để dùng thư mục đăng nhập khác, ví dụ:

```yaml
  - id: chatgpt2
    kind: codex
    label: "ChatGPT tài khoản 2"
    command: ["codex", "exec", "--skip-git-repo-check", "-"]
    env:
      CODEX_HOME: "C:\\Users\\Ban\\.codex2"
```

Đăng nhập tài khoản đó một lần với cùng biến môi trường, rồi thêm `chatgpt2` vào danh sách `workers` của phòng ban trong `companies/video_ai/company.yaml`.

## 4. Thêm video gameplay

Bỏ các clip gameplay (.mp4, .mkv, .mov) vào `companies/video_ai/gameplay/`. Chương trình chọn ngẫu nhiên một clip làm nền cho mỗi video. Tùy chọn: tạo thư mục con `toi`, `hang`, `ban-ngay` để khớp không khí truyện (ví dụ truyện rùng rợn sẽ ưu tiên clip trong `toi`); nếu không khớp thì chọn clip bất kỳ.

## 5. Dùng hằng ngày

Mọi lệnh có dạng `congty --company companies/video_ai <lệnh>`.

- Giao việc mới:
  `congty --company companies/video_ai giao "truyện ma về trường học ban đêm" --che-do step`
- Xem tình hình (thợ, dự án, hạn mức, nhật ký):
  `congty --company companies/video_ai trang-thai`
- Duyệt dự án đang chờ (số 1), chọn ý tưởng số 3:
  `congty --company companies/video_ai duyet 1 --chon 3`
- Không ưng, góp ý để làm lại bước này:
  `congty --company companies/video_ai duyet 1 --gop-y "Cho truyện đáng sợ hơn, kết bất ngờ"`
- Bỏ một dự án: `congty --company companies/video_ai bo 1`
- Mở thư mục dự án: `congty --company companies/video_ai mo 1`
- Chạy tiếp các dự án dang dở: `congty --company companies/video_ai chay`
- Chạy liên tục theo lịch: `congty --company companies/video_ai phuc-vu` (nhấn Ctrl+C để dừng)

### Ba chế độ (`--che-do`)

- `step`: bạn duyệt hai bước: chọn ý tưởng và duyệt truyện. Sau đó chương trình tự dựng video đến khi xong (không dừng chờ duyệt video).
- `final`: chạy tự động, chỉ dừng để bạn duyệt video cuối.
- `auto`: hoàn toàn tự động, không hỏi gì (hợp để chạy ban đêm).

Khi dự án dừng ở trạng thái "chờ duyệt", hãy xem file trong thư mục dự án rồi dùng lệnh `duyet`.

## 6. Lịch chạy và giờ yên tĩnh

Trong `companies/video_ai/company.yaml`, mục `schedule`:

```yaml
schedule:
  enabled: true
  times: ["02:00", "14:00"]
  quiet_hours: ["23:00-06:00"]
  final_review: false
```

- `enabled`: bật/tắt chạy theo lịch (dùng với lệnh `phuc-vu`).
- `times`: các giờ trong ngày tự chạy tiếp việc.
- `final_review`: đặt `true` nếu muốn luôn dừng chờ bạn duyệt video cuối cho các việc chạy theo lịch.
- `quiet_hours`: khoảng giờ yên tĩnh, trong đó lịch tự động không khởi chạy việc mới (để máy yên khi bạn đang dùng).

(Xem file `company.yaml` hiện có để biết định dạng chính xác.)

## 7. Tự khởi động `phuc-vu` cùng Windows (Task Scheduler)

1. Mở **Task Scheduler** (Trình lập lịch tác vụ) và chọn **Create Task**.
2. Tab **Triggers**: New, chọn **At log on** (khi đăng nhập).
3. Tab **Actions**: New, **Program/script**: đường dẫn `congty.exe` (tìm bằng `where congty`), **Arguments**: `--company companies/video_ai phuc-vu`, **Start in**: thư mục dự án, ví dụ `D:\cong_ty_ai`.
4. Lưu lại. Từ lần đăng nhập sau chương trình tự chạy nền.

**Nhớ** đặt `schedule.enabled: true` trong `companies/video_ai/company.yaml` (mục 6). Nếu để `false`, `phuc-vu` chỉ chạy tiếp các dự án dang dở chứ không bao giờ tự bắt đầu việc theo lịch.

## 8. Lưu ý

- Các thanh hạn mức (5 giờ, tuần) trong `trang-thai` chỉ là **ước tính** dựa trên số lần chương trình đã gọi mỗi thợ, không phải số liệu thật từ hãng. Chỉnh `runs_per_5h`, `runs_per_week` trong `workers.yaml` cho sát gói của bạn. Khi một thợ báo hết hạn mức, chương trình tự chuyển sang thợ khác hoặc chờ.
- **Nội dung**: chỉ làm truyện gốc hoặc phóng tác truyện dân gian không còn bản quyền. Không yêu cầu chép truyện của người khác. Trưởng nhóm sẽ trả về những bản có dấu hiệu chép.
- Nếu gặp lỗi, chạy `trang-thai` để xem nhật ký, sửa nguyên nhân rồi chạy `chay`.
