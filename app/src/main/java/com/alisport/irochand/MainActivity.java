package com.alisport.irochand;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.TextView;

/**
 * آهن‌چند (Irochand) — تابلوی قیمت روز آهن‌آلات + گزارش مراحل کار.
 * دو نسخه معماری: arm32 (armeabi-v7a) و arm64 (arm64-v8a).
 * حداقل اندروید: 8.0 (API 26).
 */
public class MainActivity extends Activity {

    static {
        try {
            System.loadLibrary("irochand_arch");
        } catch (UnsatisfiedLinkError ignored) {
            // کتابخانه بومی در حالت توسعه بدون مرحله NDK ممکن است نباشد؛ اپ بدون آن هم کار می‌کند.
        }
    }

    private WebView webView;
    private Button tabBoard;
    private Button tabReport;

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
        tabBoard.setOnClickListener(v -> selectTab(true));
        tabReport.setOnClickListener(v -> selectTab(false));

        if (savedInstanceState != null && webView.restoreState(savedInstanceState) != null) {
            highlight(savedInstanceState.getBoolean("board_tab", true));
        } else {
            selectTab(true);
        }
    }

    private void selectTab(boolean board) {
        highlight(board);
        if (board) {
            webView.loadUrl("file:///android_asset/board.html");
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

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("board_tab", tabBoard.isSelected());
        webView.saveState(outState);
    }

    @Override
    public void onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
