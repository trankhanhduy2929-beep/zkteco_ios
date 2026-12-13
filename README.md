# Chấm Công ZKTeco

Quản lý máy chấm công ZKTeco trên **Android**, **iPhone** hoặc **Home Assistant** —
đồng bộ nhân viên, bảng công, đặt giờ máy.

## 📱 Cài đặt nhanh

### Android — tải APK cài thẳng (khỏi lệnh)

1. Tải file APK mới nhất tại https://github.com/trankhanhduy2929-beep/zkteco_ios/releases
   (file `chamcong-2.0.18-android.apk`).
2. Mở file vừa tải → cho phép **Cài đặt ứng dụng không rõ nguồn gốc** → **Cài**.
   Yêu cầu Android 7.0 trở lên.
3. Mở app **Chấm Công** — server tự chạy bên trong app, không cần lệnh gì cả.
4. Lần đầu: nối điện thoại đúng Wi-Fi của công ty, vào **Thiết bị → Quét tìm
   thiết bị** → nhập IP máy chấm công (xem trên màn hình máy chấm công ở mục
   Communication/TCP/IP, ví dụ `192.168.1.130`) → **Kết nối IP này**.
   App nhớ IP cho các lần sau.

Chi tiết build lại từ mã nguồn: xem `ANDROID.md`.

### iPhone — cài iSH + 1 dòng lệnh (lần sau chỉ mở iSH)

1. Cài app **iSH** từ App Store (miễn phí). Mở iSH lên.
2. Dán nguyên dòng lệnh này vào Terminal của iSH rồi bấm Enter:

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh 2>/dev/null || wget -qO- https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh)"
```

3. Đợi vài giây tới khi thấy dòng `Đã bật giữ chạy nền iSH` (lần đầu iOS sẽ hỏi
   quyền **Vị trí** cho iSH → chọn cho phép; quyền này chỉ dùng để iOS không
   đóng băng iSH khi anh chuyển sang Safari).
4. Mở **Safari** vào `http://127.0.0.1:8765` — vào thẳng giao diện, không cần
   tạo tài khoản/đăng nhập.
5. Lần đầu: nối iPhone đúng Wi-Fi công ty, vào **Thiết bị → Quét tìm thiết bị**
   → nhập IP máy chấm công → **Kết nối IP này**. App nhớ IP cho lần sau.
6. Từ lần sau: **chỉ cần mở iSH** là server tự chạy nền (không phải dán lệnh nữa).
   Log nằm ở `/tmp/chamcong.log`. Tắt tự chạy: `export CHAMCONG_DISABLE=1`.

> **Thay thế iSH bằng Pyto nếu muốn nhanh hơn:** cài **Pyto** từ App Store,
> mở Terminal của Pyto và dán cùng dòng lệnh trên. Pyto chạy native nên mượt
> hơn, và có sẵn cơ chế giữ chạy nền. Các bước còn lại giống hệt.
> Cách tạo icon ngoài màn hình chạm-là-chạy (Shortcuts): xem `IOS.md`.

## Tính năng

- Đồng bộ nhân viên và lịch sử chấm công từ thiết bị.
- Bảng công tách cột giờ vào và giờ ra, kèm ước tính tổng giờ làm và thời gian nghỉ trưa.
- Xem đầy đủ bảng công tháng và toàn bộ lượt chấm trong ngày.
- Lọc theo tháng, khoảng ngày, hôm nay hoặc xem toàn bộ dữ liệu lịch sử.
- Chế độ lượt chấm thô để xem từng bản ghi riêng biệt.
- Mở bảng công tháng riêng của từng nhân viên ở chế độ chỉ xem.
- Theo dõi lượt chấm trực tiếp bằng `live_capture()` và tự cập nhật bảng công.
- Danh sách nhân viên chỉ xem, không có thao tác thêm, sửa hoặc xóa.
- Xem metadata mẫu vân tay từ `get_templates()` mà không gửi dữ liệu mẫu thô tới trình duyệt.
- Quét mạng LAN để tìm lại IP máy ZKTeco khi địa chỉ thiết bị thay đổi.
- Chỉnh giờ máy ZKTeco trực tiếp.
- Đồng bộ nhanh giờ GMT+7 theo múi giờ TP.HCM.
- Điều khiển giờ máy ngay tại **Tổng quan** với bộ chọn ngày/giờ tối ưu cho điện thoại, gồm chế độ đặt giữ nguyên và giờ tạm tự khôi phục.
- Tab **Đặt giờ** dùng giao diện card, cho phép tạo/sửa nhiều preset ngày giờ và bấm để đặt ngay lên máy ZKTeco.
- Preset có chế độ giờ tạm 3–300 giây, tự về GMT+7, đếm ngược trực tiếp và có thể phục hồi sớm sau lượt chấm vân tay.
- Giờ tạm có thể giữ thêm 1–30 giây sau lượt chấm để máy kịp ghi log, đồng thời luôn có timer dự phòng nếu Live Capture mất kết nối.
- Quản lý nhân viên, xuất CSV và sao lưu dữ liệu.
- Đồng hồ Tổng quan lấy trực tiếp từ `get_time()` của thiết bị và tự cập nhật liên tục.
- Xuất báo cáo toàn nhân viên theo ngày/tháng/năm, có giờ công mỗi ngày và tổng giờ từng tháng.
- Giao diện, phân trang và long-poll realtime được tối ưu cho điện thoại/Home Assistant Ingress; tab ẩn không giữ request nền.
- Không lưu PIN/password nhân viên vào database; log nội bộ dùng múi giờ GMT+7 nhất quán.
- Danh tính người đăng nhập web chỉ lưu trong audit cục bộ; lệnh gửi tới máy chấm công chỉ chứa `datetime` hoặc tham số giao thức, không chứa username/cookie/session.
- Có security header, giới hạn đăng nhập sai và kiểm thử tự động cho ranh giới danh tính.
- Dữ liệu bền vững trong volume `/data` của Add-on.

## 🛠 Xử lý nhanh khi lỗi

| Hiện tượng | Cách xử lý |
|---|---|
| Quét không thấy máy, log báo `errno 113` | Điện thoại và máy chấm công phải cùng một Wi-Fi; bật **Cài đặt → Quyền riêng tư & Bảo mật → Mạng nội bộ** cho iSH/Pyto, rồi nhập IP máy trực tiếp ở ô IP trong hộp thoại quét. |
| Đặt giờ trong Safari không chạy, quay lại iSH mới chạy | iOS đang đóng băng iSH ở nền: kiểm tra quyền Vị trí của iSH còn bật không, xem dòng `Đã bật giữ chạy nền iSH` có hiện không; hoặc chuyển sang Pyto. |
| Safari không mở được `127.0.0.1:8765` | Mở iSH trước (server tự chạy nền) hoặc chạy lại dòng bootstrap ở trên. |
| Chậm thao tác trên iSH | Chuyển sang Pyto (chạy native) hoặc bản APK Android. |

## 💻 Cài trên Home Assistant (Add-on)

Giải nén thư mục `cham_cong_zkteco` vào `/addons` trên Home Assistant OS. Sau đó vào **Settings → Apps → App store**, chọn **Check for updates** và cài **Chấm Công ZKTeco** trong mục Local apps. Giao diện mở thẳng bằng Home Assistant Ingress, không cần tạo thêm tài khoản.

Xem `DOCS.md` để biết cấu hình chi tiết, `IOS.md` để biết bản iPhone/Pyto, `ANDROID.md` để biết cách build APK.
