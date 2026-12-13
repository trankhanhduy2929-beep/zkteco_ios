# Build APK Android

App Android đóng gói **toàn bộ server Python** (Chaquopy) + giao diện WebView.
Mở app là server tự chạy ở `127.0.0.1:8765`, không cần iSH, không cần máy chủ.

## Bản phát hành

Tải APK đã build sẵn tại:
**https://github.com/trankhanhduy2929-beep/zkteco_ios/releases**

Cài trên Android: mở file APK → cho phép "Cài đặt ứng dụng không rõ nguồn gốc"
→ Cài. Yêu cầu Android 7.0 trở lên.

Dữ liệu (SQLite, `ios_config.json`) nằm trong bộ nhớ riêng của app, giữ nguyên
khi cập nhật APK. Muốn đổi IP máy chấm công: mở app → **Thiết bị → Quét tìm
thiết bị** → nhập IP trực tiếp → **Kết nối IP này**; app nhớ cho lần sau.

## Build lại APK

Cần: JDK 17, Android SDK (platform 35, build-tools 36), Internet cho Gradle.

```bat
cd android
build-apk.bat
```

Script sẽ chép mã Python mới nhất (app/, vendor/, ios_server.py) vào project
Android rồi build. APK ra ở:

```
android\app\build\outputs\apk\debug\app-debug.apk
```

Build thủ công:

```bat
python android\sync_python.py
cd android
gradlew.bat assembleDebug
```

## Cấu trúc

- `app/src/main/java/com/chamcong/zkteco/MainActivity.java` — WebView + khởi động Python
- `app/src/main/python/android_entry.py` — điểm vào Python, đặt dữ liệu vào thư mục app
- `app/src/main/python/{app,vendor,ios_server.py}` — bản chép tự động, **không sửa tay**
  (nguồn thật ở thư mục gốc dự án)
- `sync_python.py` — chép mã nguồn vào project Android

## Ghi chú kỹ thuật

- Python 3.10 (Chaquopy 17.2), chỉ ABI arm64-v8a + armeabi-v7a.
- `extractPackages("app")` để template/static giải nén ra đĩa, đọc được bằng `Path(__file__)`.
- Bản build trên Windows có đường dẫn chứa dấu tiếng Việt cần `android.overridePathCheck=true`
  (đã bật trong `gradle.properties`).
