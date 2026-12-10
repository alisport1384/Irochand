package com.alisport.irochand;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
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
    private EditText taxInput;
    private SharedPreferences prefs;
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
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                view.postDelayed(() -> applyTaxToPage(), 350);
            }
        });

        tabBoard = findViewById(R.id.tab_board);
        tabReport = findViewById(R.id.tab_report);
        btnRefresh = findViewById(R.id.btn_refresh);
        statusText = findViewById(R.id.status_text);

        tabBoard.setOnClickListener(v -> selectTab(true));
        tabReport.setOnClickListener(v -> selectTab(false));
        btnRefresh.setOnClickListener(v -> loadData(true));

        // بالای اپ: درصد مالیات x — دستی، ماندگار بین اجراها
        prefs = getSharedPreferences("irochand", MODE_PRIVATE);
        taxInput = findViewById(R.id.tax_input);
        taxInput.setText(String.valueOf(prefs.getInt("tax_percent", 10)));
        taxInput.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) { }

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) { }

            @Override
            public void afterTextChanged(Editable e) {
                int x;
                try {
                    x = Integer.parseInt(e.toString().trim());
                } catch (Exception ex) {
                    return; // وسط تایپ (مثلاً خالی شدن فیلد) نادیده گرفته می‌شود
                }
                if (x < 0) x = 0;
                if (x > 100) x = 100;
                prefs.edit().putInt("tax_percent", x).apply();
                applyTaxToPage();
            }
        });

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

    /**
     * نوشتن نرخ‌ها با مالیات x: زیر هر قیمتِ عددیِ جدول یک خط نارنجی
     * «با مالیات x٪: …» اضافه می‌شود و ردیف‌های نمونه بلوک هزینه‌ها
     * با همان x بازنویسی می‌شوند. با تغییر فیلد بالای اپ فوراً اجرا می‌شود.
     */
    private void applyTaxToPage() {
        try {
            int x = 10;
            try {
                x = Integer.parseInt(String.valueOf(taxInput.getText()).trim());
            } catch (Exception ignored) {
            }
            if (x < 0) x = 0;
            if (x > 100) x = 100;
            webView.evaluateJavascript(buildTaxJs(x), null);
        } catch (Throwable ignored) {
        }
    }

    private String buildTaxJs(int x) {
        return "(function(x){try{"
                + "if(!document.getElementById('__tax_style')){var s=document.createElement('style');s.id='__tax_style';"
                + "s.textContent='.taxline{display:block;font-size:.8em;color:#B26A00;font-weight:700;line-height:1.4;margin-top:1px}';"
                + "document.head.appendChild(s);}"
                + "var P='۰۱۲۳۴۵۶۷۸۹';"
                + "function fa(n){return String(n).replace(/[0-9]/g,function(d){return P.charAt(+d);}).replace(/,/g,'٬');}"
                + "function pd(t){return t.replace(/[۰-۹]/g,function(d){return String(d.charCodeAt(0)-0x06F0);})"
                + ".replace(/[٠-٩]/g,function(d){return String(d.charCodeAt(0)-0x0660);});}"
                + "var cells=document.querySelectorAll('td,div.cell');"
                + "for(var i=0;i<cells.length;i++){var c=cells[i];"
                + "if(!c.hasAttribute('data-base')){var raw=(c.textContent||'').trim();"
                + "if(!/^[۰-۹0-9٬, ]+$/.test(raw))continue;"
                + "var dg=pd(raw).replace(/[^0-9]/g,'');if(!dg)continue;"
                + "var n=parseInt(dg,10);if(isNaN(n)||n<10000)continue;"
                + "c.setAttribute('data-base',String(n));}"
                + "var base=parseInt(c.getAttribute('data-base'),10);"
                + "var w=Math.round(base*(100+x)/100);"
                + "var line=c.querySelector('.taxline');"
                + "if(!line){line=document.createElement('span');line.className='taxline';c.appendChild(line);}"
                + "line.textContent='با مالیات '+x+'٪: '+fa(w.toLocaleString('en-US'));}"
                + "var trs=document.querySelectorAll('tr[data-rid]');"
                + "for(var k=0;k<trs.length;k++){var rid=trs[k].getAttribute('data-rid');var tds=trs[k].querySelectorAll('td');"
                + "if(rid==='cost.vat'&&tds[1]){tds[1].textContent=x+'٪ مبلغ فاکتور — قابل تغییر از بالای اپ (روی فاکتور رسمی قطعی)';}"
                + "else if(rid==='cost.example'&&tds[1]){var tx=Math.round(20000000*x/100);"
                + "var lo=(20000000+tx+1100000+1500000)/1000000;var hi=(20000000+tx+1100000+1800000)/1000000;"
                + "tds[1].textContent='مالیات '+x+'٪ از ۲۰٬۰۰۰٬۰۰۰ = '+fa(tx.toLocaleString('en-US'))"
                + "+' + بارگیری/تخلیه ~۱٬۱۰۰٬۰۰۰ + نیسان ۱٫۵–۱٫۸م ≈ جمع '+lo.toFixed(1)+' تا '+hi.toFixed(1)+' میلیون';}"
                + "}"
                + "}catch(e){}})(" + x + ");";
    }

    private static String fetchText(String url) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(20000);
        conn.setRequestProperty("User-Agent", "Irochand/1.2 (Android)");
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
