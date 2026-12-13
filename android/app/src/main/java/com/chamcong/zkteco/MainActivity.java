package com.chamcong.zkteco;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.os.Bundle;
import android.view.KeyEvent;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Mở giao diện web của app (server Python chạy ngay trong tiến trình này).
 * Python khởi động nền, khi cổng 8765 sẵn sàng thì WebView tải giao diện.
 */
public class MainActivity extends Activity {

    private static final int SERVER_PORT = 8765;
    // Activity có thể bị tạo lại (đổi cấu hình máy); server chỉ khởi động 1 lần/process.
    private static final AtomicBoolean SERVER_START_REQUESTED = new AtomicBoolean(false);
    private WebView web;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        web.setWebViewClient(new WebViewClient());
        setContentView(web);

        startPythonServer();
        waitForServerAndLoad();
    }

    private void startPythonServer() {
        if (!SERVER_START_REQUESTED.compareAndSet(false, true)) {
            return;
        }
        final Python python = Python.getInstance();
        final String home = getFilesDir().getAbsolutePath();
        Thread thread = new Thread(() -> {
            try {
                PyObject entry = python.getModule("android_entry");
                entry.callAttr("main", home);
            } catch (Throwable error) {
                android.util.Log.e("ChamCong", "Python server failed", error);
            }
        }, "chamcong-python-server");
        thread.setDaemon(true);
        thread.start();
    }

    private void waitForServerAndLoad() {
        final WebView currentWeb = web;
        Thread thread = new Thread(() -> {
            for (int attempt = 0; attempt < 240; attempt++) {
                try (Socket socket = new Socket()) {
                    socket.connect(new InetSocketAddress("127.0.0.1", SERVER_PORT), 300);
                    runOnUiThread(() -> {
                        if (currentWeb != null && !isFinishing()) {
                            currentWeb.loadUrl("http://127.0.0.1:" + SERVER_PORT + "/");
                        }
                    });
                    return;
                } catch (IOException ignored) {
                    // server chưa lên, chờ tiếp
                }
                try {
                    Thread.sleep(250);
                } catch (InterruptedException interrupted) {
                    return;
                }
            }
            runOnUiThread(() -> {
                if (currentWeb != null && !isFinishing()) {
                    currentWeb.loadData(
                            "<h2>Không khởi động được máy chủ nội bộ</h2>"
                                    + "<p>Hãy đóng app và mở lại. Nếu vẫn lỗi, xem log thiết bị.</p>",
                            "text/html; charset=utf-8", "UTF-8");
                }
            });
        }, "chamcong-wait-server");
        thread.setDaemon(true);
        thread.start();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
