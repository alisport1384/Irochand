package com.alisport.irochand;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.TextView;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * آهن‌چند (Irochand) — تابلوی قیمت روز آهن‌آلاتِ آنلاین.
 *
 * نسخه 1.1: اپ در هر بار باز شدن و با دکمه «به‌روزرسازی»،
 * آخرین تابلوی تولیدشده توسط اکشن «Update online prices» را
 * از اینترنت می‌گیرد؛ در صورت آفلاین بودن، آخرین نسخه ذخیره‌شده
 * و در نهایت نسخه پیش‌فرض بسته‌بندی‌شده را نمایش می‌دهد.
 *
 * دو نسخه معماری: arm32 (armeabi-v7a) و arm64 (arm64-v8a).
 * حداقل اندروید: 8.0 (API 26).
 */
public class MainActivity extends Activity {

    private static final String ONLINE_URL =
            "https://raw.githubusercontent.com/alisport1384/Irochand/main/web/board.html";
    private static final String CACHE_FILE = "last_board.html";

    static {
        try {
            System.loadLibrary("irochand_arch");
        } catch (UnsatisfiedLinkError ignored) {
            // کتابخانه بومی در حالت توسعه بدون مرحله NDK ممکن است نباشد.
        }
    }

    private WebView webView;
    private Button tabBoard;
    private Button tabReport;
    private Button btnRefresh;
    private TextView statusText;
    private boolean boardTab = true;
    private int fetchSeq = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        TextView variantText = findViewById(R.id.variant_text);
        variantText.setText(getString(R.string.variant_desc));

        webView = findViewById(R.id.webview);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        webView.setWebViewClient(new WebViewClient());

        tabBoard = findViewById(R.id.tab_board);
        tabReport = findViewById(R.id.tab_report);
        btnRefresh = findViewById(R.id.btn_refresh);
        statusText = findViewById(R.id.status_text);

        tabBoard.setOnClickListener(v -> selectTab(true));
        tabReport.setOnClickListener(v -> selectTab(false));
        btnRefresh.setOnClickListener(v -> loadData(true));

        if (savedInstanceState != null && webView.restoreState(savedInstanceState) != null) {
            highlight(savedInstanceState.getBoolean("board_tab", true));
            String gen = savedInstanceState.getString("generated_at");
            if (gen != null) {
                statusText.setText("نسخه ذخیره‌شده: " + gen);
            }
        } else {
            selectTab(true);
        }
    }

    private void selectTab(boolean board) {
        boardTab = board;
        highlight(board);
        if (board) {
            loadData(false);
        } else {
            webView.loadUrl("file:///android_asset/report.html");
        }
    }

    private void highlight(boolean board) {
        tabBoard.setSelected(board);
        tabReport.setSelected(!board);
        tabBoard.setAlpha(board ? 1f : 0.6f);
        tabReport.setAlpha(board ? 0.6f : 1f);
    }

    /** دریافت نسخه آنلاین؛ در صورت شکست، کش؛ در صورت نبود کش، نسخه پیش‌فرض. */
    private void loadData(final boolean manual) {
        final int seq = ++fetchSeq;
        statusText.setText(manual ? "در حال دریافت نسخه جدید…" : "در حال بررسی نسخه جدید…");
        new Thread(() -> {
            String html = null;
            String source = null;

            try {
                html = fetchText(ONLINE_URL);
                source = "online";
                writeFile(new File(getFilesDir(), CACHE_FILE), html);
            } catch (Exception ignored) {
                html = null;
            }

            if (html == null) {
                File cache = new File(getFilesDir(), CACHE_FILE);
                if (cache.exists()) {
                    html = readFile(cache);
                    source = "cache";
                }
            }

            final String page = html;
            final String src = source;
            final String generated = html != null ? extractGeneratedAt(html) : null;

            runOnUiThread(() -> {
                if (seq != fetchSeq || !boardTab) {
                    return; // کاربر در این فاصله تب عوض کرده یا درخواست جدیدی آمده
                }
                if (page == null) {
                    webView.loadUrl("file:///android_asset/board.html");
                    statusText.setText("آفلاین — نسخه پیش‌فرض (بدون دسترسی به شبکه)");
                } else if ("online".equals(src)) {
                    webView.loadDataWithBaseURL("https://raw.githubusercontent.com/",
                            page, "text/html", "utf-8", null);
                    statusText.setText("به‌روزرسانی از شبکه ✓ — داده: "
                            + (generated != null ? generated : "—"));
                } else {
                    webView.loadDataWithBaseURL(null, page, "text/html", "utf-8", null);
                    statusText.setText("آفلاین — آخرین نسخه ذخیره‌شده: "
                            + (generated != null ? generated : "—"));
                }
            });
        }).start();
    }

    private static String fetchText(String url) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(20000);
        conn.setRequestProperty("User-Agent", "Irochand/1.1 (Android)");
        try {
            int code = conn.getResponseCode();
            if (code != 200) {
                throw new Exception("HTTP " + code);
            }
            try (InputStream in = conn.getInputStream();
                 ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) != -1) {
                    out.write(buf, 0, n);
                }
                return new String(out.toByteArray(), StandardCharsets.UTF_8);
            }
        } finally {
            conn.disconnect();
        }
    }

    private static String extractGeneratedAt(String html) {
        Matcher m = Pattern.compile("name=\"generated-at\"\\s+content=\"([^\"]+)\"")
                .matcher(html);
        return m.find() ? m.group(1) : null;
    }

    private void writeFile(File f, String content) {
        try (FileOutputStream fos = new FileOutputStream(f)) {
            fos.write(content.getBytes(StandardCharsets.UTF_8));
        } catch (Exception ignored) {
        }
    }

    private String readFile(File f) {
        try (FileInputStream fis = new FileInputStream(f);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = fis.read(buf)) != -1) {
                out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (Exception e) {
            return null;
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("board_tab", boardTab);
        webView.saveState(outState);
        CharSequence st = statusText.getText();
        outState.putString("generated_at", st != null ? st.toString() : null);
    }

    @Override
    public void onBackPressed() {
        if (boardTab && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
