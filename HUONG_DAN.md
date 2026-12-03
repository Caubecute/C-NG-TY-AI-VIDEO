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

Bỏ các clip gameplay (.mp4, .mkv, .mov) vào `companies/video_ai/gameplay/`. Chương trình chọn ngẫu nhiên một clip làm nền cho mỗi video. Tùy chọn: chia clip vào các thư mục con theo không khí, ví dụ `toi`, `hang`, `ban-ngay`. Mỗi lần làm video, chương trình đưa danh sách tên các thư mục con này cho Phòng Đạo diễn, và Đạo diễn chọn đúng một tên hợp với truyện (ví dụ truyện rùng rợn chọn `toi`). Nếu không có thư mục con nào, hoặc thư mục được chọn không có clip, thì chọn clip bất kỳ.

Phải có ít nhất một clip thì lệnh `giao` và `phuc-vu` mới chạy (xem mục 5, "Kiểm tra trước khi chạy").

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
- Chạy lại một dự án bị lỗi (số 1), sau khi đã sửa nguyên nhân:
  `congty --company companies/video_ai thu-lai 1`
- Chạy liên tục theo lịch: `congty --company companies/video_ai phuc-vu` (nhấn Ctrl+C để dừng)

Lưu ý: `--chon` và `--gop-y` không dùng chung trong một lệnh `duyet`: hoặc chọn ý tưởng, hoặc góp ý để làm lại.

`trang-thai` cho biết dự án đang chờ gì, ví dụ "chờ chọn ý tưởng (dùng --chon)", "chờ duyệt truyện", "chờ duyệt video".

### Kiểm tra trước khi chạy

Trước khi `giao`, `thu-lai` hoặc `phuc-vu`, chương trình kiểm tra: đã có ít nhất một clip gameplay, đã cài `ffmpeg` và `ffprobe`, đã cài `edge-tts`. Nếu thiếu, nó in từng vấn đề kèm cách sửa (ví dụ "Chưa có ffmpeg: chạy `winget install Gyan.FFmpeg` rồi mở lại cửa sổ dòng lệnh") và không bắt đầu việc gì. Sửa xong thì chạy lại lệnh.

### Khi `phuc-vu` đang chạy

Tại một thời điểm chỉ một tiến trình được làm tiếp dự án (chương trình dùng file khóa `companies/video_ai/congty.lock`). Nếu `phuc-vu` đang chạy nền:

- `giao` chỉ ghi nhận việc mới, `duyet` chỉ ghi nhận quyết định duyệt, `thu-lai` chỉ đánh dấu chạy lại, rồi in "phuc-vu đang chạy, sẽ tự làm tiếp." — `phuc-vu` sẽ làm tiếp ở lần kiểm tra kế tiếp (mỗi phút một lần, hoặc ngay khi xong việc đang làm).
- `chay` không làm gì, chỉ in thông báo đó.
- Chạy thêm một `phuc-vu` thứ hai sẽ bị từ chối. Ngược lại, nếu đang có một lệnh `giao`/`duyet`/`chay`/`thu-lai` chạy dở thì `phuc-vu` cũng từ chối: đợi lệnh đó xong rồi bật lại.

`trang-thai`, `bo`, `mo` luôn dùng được.

### Ba chế độ (`--che-do`)

- `step`: bạn duyệt hai bước: chọn ý tưởng và duyệt truyện. Sau đó chương trình tự dựng video đến khi xong (không dừng chờ duyệt video).
- `final`: chạy tự động đến khi **dựng xong video và qua kiểm tra kỹ thuật**, rồi dừng để bạn xem video thật (thông báo "Video xong, chờ bạn duyệt: <tên truyện>"). Ưng thì `duyet <số>` để hoàn tất; không ưng thì `bo <số>` rồi giao lại (chưa hỗ trợ `--gop-y` để làm lại video).
- `auto`: hoàn toàn tự động, không hỏi gì (hợp để chạy ban đêm).

Khi dự án dừng ở trạng thái "chờ duyệt", hãy xem file trong thư mục dự án (`mo <số>`) rồi dùng lệnh `duyet`.

Sau khi dựng, chương trình tự kiểm tra kỹ thuật: có đủ `ban_dai.mp4` và một `phan_XX.mp4` cho mỗi phần kịch bản, file không rỗng, có thời lượng, đúng khổ 1920x1080 (video dài) và 1080x1920 (video ngắn). Không đạt thì dự án chuyển sang "lỗi" kèm lý do.

Nếu một dự án dừng vì bước chia kịch bản không có các phần `## Phần N`, lệnh `duyet` sẽ từ chối: hãy sửa tay file `kich_ban.md` trong thư mục dự án rồi `duyet` lại, hoặc dùng `duyet <số> --gop-y "..."` để làm lại.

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

![Bảng điều khiển](docs/screenshots/dashboard.png)

**Cách mở**

- Chạy `congty --company companies/video_ai bang-dieu-khien`: chương trình tự mở trang trên trình duyệt.
- Nếu `phuc-vu` đang chạy sẵn (ví dụ đã cài tự khởi động ở mục 7), cứ chạy `bang-dieu-khien` như trên: lệnh chỉ mở trang của `phuc-vu` đang chạy rồi thoát, báo "phuc-vu đang chạy, đã mở bảng điều khiển". Hoặc tự mở trình duyệt và vào http://127.0.0.1:8765 . (`phuc-vu` cũng in địa chỉ này khi khởi động.)
- Nếu báo "Cổng 8765 đang bận" (một chương trình khác, không phải `phuc-vu`, đang dùng cổng này), thêm `--cong 8766` (hoặc số khác từ 1 đến 65535) vào lệnh. Không muốn bật trang thì thêm `--khong-web`.

**Các khu vực trên trang**

- **Thanh trên cùng**: tên công ty; số thợ đang làm, rảnh tay, hết hạn mức; ô chọn chế độ mặc định cho việc mới; công tắc bật/tắt lịch tự chạy; nút **+ Giao việc mới**.
- **Sơ đồ nhóm**: trưởng nhóm ở bên trái, các thợ AI ở bên phải. Xanh lá là đang làm, cam là rảnh tay, đỏ là hết hạn mức (kèm giờ mở lại). Thanh "5 giờ" và "Tuần" chỉ là số **ước tính**. Khi có việc, đường nối sáng lên.
- **Chờ duyệt**: chỉ hiện khi có dự án đang chờ bạn (cách duyệt xem bên dưới).
- **Dự án**: danh sách dự án, mới nhất ở trên. Bấm nút **Chi tiết** ở cuối dòng để xem chi tiết, xem video và tải các file (bấm vào chính dòng dự án thì không có gì xảy ra). Dự án có thư mục có thêm nút **Mở thư mục**. Dự án bị lỗi có nút **Thử lại** (sau khi đã sửa nguyên nhân) và nút **Bỏ**.
- **Nhật ký**: những việc vừa xảy ra, mới nhất ở trên.

**Giao việc mới**: bấm **+ Giao việc mới** trên thanh trên cùng, gõ yêu cầu (ví dụ "Truyện ma làng quê, giọng kể rùng rợn"), chọn chế độ (sẵn là chế độ mặc định đang chọn trên thanh trên cùng: `step` duyệt ý tưởng và truyện, `final` chỉ duyệt video, `auto` không duyệt), rồi bấm **Giao**. Bấm **Hủy** để đóng mà không giao.

**Duyệt ngay trên trang** (mục "Chờ duyệt"):

- Bước **ý tưởng**: mỗi ý tưởng có một nút **Chọn**. Bấm **Chọn** là duyệt luôn ý tưởng đó, không cần bấm gì thêm.
- Bước **truyện**: đọc truyện rồi bấm **Duyệt**.
- Bước **video**: xem video rồi bấm **Đạt**.
- Muốn làm lại bước ý tưởng hoặc truyện: viết góp ý vào ô bên cạnh rồi bấm **Trả lại**.
- Muốn bỏ dự án: bấm **Bỏ**, nút đổi thành "Bấm lần nữa để bỏ"; bấm thêm lần nữa trong 3 giây thì dự án mới bị bỏ (quá 3 giây nút tự trở lại như cũ). Cách này cũng dùng cho nút **Bỏ** của dự án lỗi.

Bấm nhầm hai lần cũng không sao, trang sẽ báo dự án không còn chờ duyệt. Việc làm tiếp do `phuc-vu` đảm nhiệm, nên có thể mất vài giây mới thấy dự án chạy.

**Cần biết**

- Trang chỉ hoạt động **khi `phuc-vu` hoặc `bang-dieu-khien` đang chạy**. Nếu chương trình dừng, trang hiện dải đỏ "Mất kết nối với phuc-vu" và tự thử lại.
- Trang chỉ mở được **trên chính máy này**, máy khác trong mạng không vào được.
- Nếu đã cài tự khởi động bằng Task Scheduler (mục 7), thì mỗi lần đăng nhập Windows bạn cũng có sẵn bảng điều khiển ở http://127.0.0.1:8765 .

## 9. Lưu ý

- Các thanh hạn mức (5 giờ, tuần) trong `trang-thai` chỉ là **ước tính** dựa trên số lần chương trình đã gọi mỗi thợ, không phải số liệu thật từ hãng. Chỉnh `runs_per_5h`, `runs_per_week` trong `workers.yaml` cho sát gói của bạn. Khi một thợ báo hết hạn mức, chương trình tự chuyển sang thợ khác hoặc chờ.
- **Nội dung**: chỉ làm truyện gốc hoặc phóng tác truyện dân gian không còn bản quyền. Không yêu cầu chép truyện của người khác. Trưởng nhóm sẽ trả về những bản có dấu hiệu chép.
- Nếu gặp lỗi (dự án ở trạng thái "lỗi"), chạy `trang-thai` để xem nhật ký, sửa nguyên nhân rồi chạy `thu-lai <số>`. Các bước đã xong được giữ nguyên, chỉ làm tiếp từ bước bị lỗi. (`chay` chỉ chạy tiếp các dự án đang chạy dở hoặc chờ hạn mức, không động tới dự án lỗi.)
- Chương trình dùng thông báo Windows (góc phải màn hình) đứng tên Windows PowerShell, tiêu đề "Công ty AI".
