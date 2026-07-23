package com.cuttlefish.jsonviewer

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient

/**
 * Deeplink: adb shell am start -a android.intent.action.VIEW -d "jsonviewer://open" \
 *   --es json '<raw json>' [--es theme light] com.cuttlefish.jsonviewer/.MainActivity
 *
 * The JSON payload travels as an intent extra (--es), not a URI query param —
 * a query param would need URL-encoding and hits URI length limits well before
 * a "long" JSON string does. The deeplink URI still exists so the same
 * intent-filter can be triggered from links/other apps too; if present,
 * ?json=<url-encoded> in the URI is honored as a fallback.
 *
 * `theme` is optional and explicit per invocation, not sticky: omit it (or
 * pass anything other than "light") and you get the app's original dark
 * look, same as before this extra existed.
 */
class MainActivity : Activity() {

    private lateinit var webView: WebView

    @Volatile
    private var pendingJson: String = ""

    @Volatile
    private var pendingTheme: String = ""

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        pendingJson = extractJson(intent)
        pendingTheme = extractTheme(intent)

        webView = WebView(this)
        webView.settings.javaScriptEnabled = true
        webView.settings.allowFileAccess = true
        webView.webViewClient = WebViewClient()
        webView.addJavascriptInterface(JsBridge(), "Native")
        setContentView(webView)
        webView.loadUrl("file:///android_asset/editor.html")
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingJson = extractJson(intent)
        pendingTheme = extractTheme(intent)
        webView.post {
            webView.evaluateJavascript(
                "window.__loadFromNative && window.__loadFromNative();",
                null
            )
        }
    }

    private fun extractJson(intent: Intent?): String {
        intent ?: return ""
        intent.getStringExtra("json")?.let { return it }
        return intent.data?.getQueryParameter("json") ?: ""
    }

    private fun extractTheme(intent: Intent?): String {
        intent ?: return ""
        intent.getStringExtra("theme")?.let { return it }
        return intent.data?.getQueryParameter("theme") ?: ""
    }

    /** Exposed to the WebView as `Native`. */
    inner class JsBridge {
        @JavascriptInterface
        fun getInitialJson(): String = pendingJson

        @JavascriptInterface
        fun getTheme(): String = pendingTheme
    }
}
