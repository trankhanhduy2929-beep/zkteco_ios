@echo off
rem Build APK Android: chép mã Python mới nhất rồi build bằng Gradle wrapper.
setlocal
cd /d "%~dp0.."
python android\sync_python.py || goto :error
cd android
call gradlew.bat assembleDebug
if errorlevel 1 goto :error
echo.
echo APK: android\app\build\outputs\apk\debug\app-debug.apk
exit /b 0

:error
echo Build that bai.
exit /b 1
