# Chạy Chấm Công ZKTeco ngay trên iPhone (không máy chủ)

Mô hình: app Python chạy **trong iPhone** khi anh mở lên, giao diện mở bằng Safari
tại `http://127.0.0.1:8765`. Không cần Home Assistant, không cần máy tính chạy nền,
không cần Mac/Xcode, không cần tài khoản Apple Developer, không jailbreak.
Anh dùng lúc cần mới mở — đúng giới hạn của iOS (iOS không cho app Python chạy nền 24/7).

## Vì sao có file `ios_server.py`

iOS chỉ cài được qua pip các gói Python thuần; FastAPI cần `pydantic-core` (Rust)
nên cài không được trên iPhone. `ios_server.py` dùng **toàn thư viện chuẩn của Python**,
tái sử dụng nguyên logic của `app/main.py` (đồng bộ, bảng công, đặt giờ, preset, xuất CSV,
đăng nhập) nên kết quả giống hệt bản Home Assistant. Thư viện `pyzk` (thuần Python)
đã đóng gói sẵn trong `vendor/zk/` — không phải cài thêm gì cả.

## Cách nhanh nhất — dán đúng 1 dòng

Mở Terminal của Pyto (hoặc iSH) trên iPhone, dán nguyên dòng này rồi Enter:

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh 2>/dev/null || wget -qO- https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh)"
```

Nó tự làm hết: cài `git`/`python3` nếu thiếu (iSH), tải code (hoặc cập nhật bản đã có)
vào thư mục `zkteco_ios`, tạo `ios_config.json` từ mẫu, rồi chạy server.
**Từ lần thứ hai, chỉ cần mở iSH** — bootstrap cài sẵn `/etc/profile.d/chamcong.sh`
(dự phòng `~/.profile`) để server tự chạy nền, không phải dán lệnh lại. Muốn tắt
tự chạy: `export CHAMCONG_DISABLE=1`. Log server nằm ở `/tmp/chamcong.log`.

Cần đổi IP máy chấm công thì dùng ô nhập IP trực tiếp trên giao diện web (app tự
nhớ cho lần sau), hoặc sửa trường `zk_ip` trong `ios_config.json`.

## Icon ngoài màn hình — chạm là chạy (chỉ làm được với Pyto)

iSH chưa có URL scheme để tự chạy lệnh từ icon (vẫn là feature request đang mở),
nên icon tự động chỉ làm được qua Pyto. iOS cũng không cho app nào tự thêm icon
ra màn hình, nên bước tạo icon phải bấm tay một lần — các lần sau chỉ chạm là chạy:

1. Chạy dòng bootstrap ở trên trong Pyto một lần (code nằm ở thư mục `zkteco_ios`).
2. Mở app **Shortcuts** → dấu **+** → **Add Action** → tìm **Pyto** → **Run Script**
   → chọn file `ios_server.py` trong thư mục `zkteco_ios` → tắt **Show Console** nếu có.
3. Thêm action **Wait** 3 giây, rồi action **Open URLs** nhập `http://127.0.0.1:8765`.
4. Bấm tên shortcut ở trên cùng, đổi thành **Chấm Công** → mở thông tin shortcut →
   **Add to Home Screen** → chọn màu/icon nếu thích → **Add**.

Từ đó chạm icon **Chấm Công** là Pyto chạy server rồi Safari mở sẵn giao diện.
Nếu Safari hiện không kết nối được, server chưa kịp lên — chờ vài giây rồi mở lại,
hoặc mở Pyto kiểm tra `ios_server.py` còn đang Run không (xem thêm mục Giới hạn).

## Cách cài thủ công (dự phòng)

1. Cài **Pyto** từ App Store (bản miễn phí; cần iOS 15 trở lên).
   - Pyto có module `background` giữ tiến trình sống khi anh chuyển sang Safari — đây là lý do chọn Pyto.
   - a-Shell cũng chạy được `ios_server.py` nhưng không có cơ chế giữ tiến trình tương đương,
     chuyển sang Safari sẽ bị iOS treo nên không khuyến nghị.
2. Tải code về iPhone. Cách nhanh nhất: trong Terminal của Pyto chạy
   `git clone https://github.com/trankhanhduy2929-beep/zkteco_ios.git`
   rồi mở thư mục `zkteco_ios` vừa tải. Cách khác: chép zip/code vào thư mục của Pyto qua Files.
3. Đổi tên `ios_config.example.json` thành `ios_config.json` và sửa `zk_ip` thành IP thật
   của máy chấm công trong LAN công ty. Các số còn lại giữ nguyên.
4. Trong Pyto, mở `ios_server.py` và bấm **Run**. Console hiện:
   `Chấm Công đang chạy tại http://127.0.0.1:8765` — script tự mở Safari giúp anh
   (nếu Pyto bật được BackgroundTask).
5. Mặc định app **bỏ qua đăng nhập** — mở địa chỉ trên là vào thẳng giao diện,
   không phải tạo tài khoản. Muốn bật lại đăng nhập, đặt `"skip_auth": false`
   trong `ios_config.json` rồi chạy lại dòng bootstrap; khi đó app hiện trang
   tạo tài khoản quản trị lần đầu như bản web bình thường. Lưu ý bỏ qua đăng nhập
   chỉ nên dùng trên iPhone cá nhân (server nghe ở localhost trên máy này).
   Muốn có icon như app thật: trong Safari bấm **Chia sẻ → Thêm vào Màn hình chính**.
6. Cho phép Pyto truy cập mạng nội bộ khi iOS hỏi (hoặc bật sẵn tại
   **Cài đặt → Quyền riêng tư → Mạng nội bộ → Pyto**). Thiếu quyền này app sẽ không
   nối được máy chấm công.

iPhone và máy ZKTeco phải cùng một WiFi/LAN. Dữ liệu (SQLite, tài khoản) nằm trong
thư mục `data/` cạnh `ios_server.py`, không mất khi đóng/mở lại app.

Nếu dò IP báo quét 254 IP trong chưa tới 1 giây và mọi IP đều lỗi `errno 113`:
iPhone đang không tới được dải đó (khác Wi-Fi, Wi-Fi khách chặn thiết bị, hoặc
iSH bị chặn mạng nội bộ). Mở **Thiết bị → Quét tìm thiết bị**, xem gợi ý có kèm
"IP hiện tại của máy chạy server" — nếu khác dải với máy chấm công thì nối iPhone
vào đúng Wi-Fi; nếu cùng dải thì nhập thẳng IP máy chấm công vào ô bên dưới
(lấy trên màn hình máy ở mục Communication/TCP IP), app sẽ nhớ IP đó cho lần sau.

## Dùng hằng ngày

- Mở Pyto → Run `ios_server.py` → dùng trong Safari như app web.
- Bấm icon trên Màn hình chính để mở nhanh (icon vẫn trỏ về `127.0.0.1:8765`,
  nên phải Run Pyto trước).
- Muốn dừng: bấm Stop trong Pyto. Khi dừng bình thường, app cố gắng trả giờ máy
  chấm công về GMT+7 nếu đang có phiên giờ tạm.

## Giới hạn phải biết (đã kiểm chứng trên máy tính, chưa có iPhone thật để thử)

- **Chỉ sống khi Pyto còn chạy.** BackgroundTask giúp Pyto không bị iOS treo khi
  anh ở Safari, nhưng iOS vẫn có thể thu hồi tiến trình khi khóa máy lâu/nghe máy.
  Bị dừng giữa chừng thì mở lại Pyto và Run tiếp — dữ liệu không mất.
- **Với iSH:** iOS đóng băng iSH ngay khi chuyển sang Safari nên lệnh từ web
  (đặt giờ, đồng bộ...) chỉ chạy tiếp khi mở lại iSH. Bootstrap tự bật mẹo giữ
  chạy nền bằng định vị của iSH (`cat /dev/location`, theo wiki iSH) — lần đầu
  iOS sẽ hỏi quyền Vị trí cho iSH, hãy cho phép. Console iOS cũng in dòng
  "tiến trình vừa bị iOS đóng băng khoảng ... giây" mỗi khi bị treo để dễ nhận biết.
- **Theo dõi trực tiếp** chỉ hoạt động trong lúc Pyto còn sống. Bỏ lỡ lượt chấm nào,
  mở app bấm **Đồng bộ** là lấy lại đầy đủ từ máy.
- **Giờ tạm tự khôi phục** cần Pyto còn sống đúng thời điểm hẹn. Nếu app bị dừng
  giữa phiên, mở lại app sẽ tự khôi phục giờ GMT+7 khi khởi động; vẫn nên kiểm tra
  bằng nút **Đồng bộ GMT+7 ngay**.
- Đây là bản chạy trên iPhone thật để dùng đúng lúc cần. Muốn chạy 24/7 không
  phụ thuộc điện thoại, hãy quay lại bản Home Assistant Add-on trong `README.md`.
