# congty - Công ty AI làm video truyện tiếng Việt

Giao đề tài bằng tiếng Việt để Claude viết truyện và chia kịch bản. Gemini chọn giọng đọc, tốc độ, kiểu clip và nhạc. FFmpeg tạo một bản ngang và các phần dọc có phụ đề.

![Trung tâm sản xuất với dữ liệu minh họa](docs/screenshots/dashboard.png)

**Muốn xem và sửa trước khi đăng?** Chọn chế độ `final`. Trong **Tổng quan**, bấm **Xem duyệt**, chọn một video rồi đổi giọng, tốc độ hoặc tắt nhạc. Bấm **Dựng lại bản này** để thay riêng tệp đó. Nếu quá trình dựng bị gián đoạn, xưởng giữ các phần đã xong khi đầu vào còn khớp. [Xem cách tiếp tục và dựng lại](HUONG_DAN.md#tiếp-tục-khi-gián-đoạn-và-sửa-một-video).

### Từ danh sách ý tưởng đến lịch đăng

1. Chạy `congty --company companies/video_ai kiem-tra` để biết công cụ hoặc tư liệu nào còn thiếu.
2. Mở **+ Giao việc mới → Giao theo lô**. Dán tối đa 30 đề tài khác nhau hoặc nhập tệp TXT. Mặc định bạn duyệt từng dự án sau khi dựng.
3. Ở **Xem duyệt**, tải MP4 và phụ đề SRT của bản đang chọn. Nếu chỉ đổi clip hoặc nhạc, xưởng có thể dùng lại giọng đọc đã lưu.
4. Đặt giờ, chủ đề và quy tắc duyệt ở **Cài đặt → Lịch sản xuất**. Bật **Lịch** ở **Tổng quan** khi muốn tạo việc định kỳ. Hàng đăng chạy riêng, kể cả trong lúc AI viết truyện hay FFmpeg dựng phim.

[Xem mẫu tệp đề tài](docs/de-tai.txt) · [Hướng dẫn giao theo lô](HUONG_DAN.md#giao-theo-lô) · [Đặt lịch](HUONG_DAN.md#6-lịch-chạy-và-giờ-yên-tĩnh)

## Bắt đầu

- Cài đặt và cách dùng (tiếng Việt, cho Windows): [HUONG_DAN.md](HUONG_DAN.md)
- Bảng điều khiển trên trình duyệt (cục bộ, tiếng Việt): chạy `congty --company companies/video_ai bang-dieu-khien`, xem [HUONG_DAN.md](HUONG_DAN.md#8-bảng-điều-khiển)
- Văn phòng 3D (trang **Văn phòng**: phòng ban, nhân vật AI đi tới phòng đang làm, giao việc nhanh, nhật ký sống): xem [HUONG_DAN.md](HUONG_DAN.md#văn-phòng-3d-trang-văn-phòng)
- Mở bảng điều khiển từ xa (điện thoại) qua Cloudflare Tunnel + Access: xem [HUONG_DAN.md](HUONG_DAN.md#14-mở-bảng-điều-khiển-từ-xa-điện-thoại-máy-khác-qua-cloudflare-tunnel). Chương trình **không** chạy trên Cloudflare Workers/Pages.
- Nhạc nền và đăng bài tự động (YouTube, TikTok, Facebook, Instagram), cách tạo ứng dụng nhà phát triển: xem [HUONG_DAN.md](HUONG_DAN.md#9-nhạc-nền) (mục 9 đến 12)
- Thiết kế: [docs/superpowers/specs/2026-12-03-cong-ty-video-ai-design.md](docs/superpowers/specs/2026-12-03-cong-ty-video-ai-design.md)
- Kế hoạch triển khai: [docs/superpowers/plans/2026-12-03-cong-ty-video-ai-dot-1.md](docs/superpowers/plans/2026-12-03-cong-ty-video-ai-dot-1.md)

## Đo tốc độ trên máy của bạn

Sau khi cài chương trình, chạy lệnh sau từ thư mục dự án.

```powershell
python tools/do_hieu_nang.py --video
```

Công cụ tạo cơ sở dữ liệu tạm với 10 tài khoản và 20.000 bài, đo thời gian chọn bài đến hạn và dựng thử clip dọc 4 giây bằng FFmpeg. Bỏ `--video` để chỉ đo hàng đăng. Mỗi phép đo loại lượt khởi động và báo trung vị. Các phép đo không tính thời gian gọi AI, tổng hợp giọng hay tải lên mạng.
