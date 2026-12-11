package com.wanxiang.materialstudio

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.app.Activity
import android.util.TypedValue
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import com.chaquo.python.Python
import java.io.File
import java.net.InetSocketAddress
import java.net.Socket

/**
 * 单 Activity 壳：起本地 Flask（Chaquopy Python）→ WebView 指向 127.0.0.1:PORT。
 *
 * UI 全部是 HTML（`mobile_ui.py` 里的 INDEX_HTML），与桌面端共用同一套
 * 与桌面端同名的 /api/material 契约，所以解析/下载逻辑只有一份。
 */
class MainActivity : Activity() {

    private lateinit var webView: WebView
    private lateinit var status: TextView
    private lateinit var outputDir: File
    private var port = PORT_BASE

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        outputDir = File(getExternalFilesDir(null), "MaterialStudio").apply { mkdirs() }

        val root = FrameLayout(this)
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.loadWithOverviewMode = true
            settings.useWideViewPort = true
            settings.setSupportZoom(false)
            settings.allowFileAccess = false
            settings.cacheMode = android.webkit.WebSettings.LOAD_DEFAULT
            addJavascriptInterface(ExportBridge(this@MainActivity, outputDir), "AndroidBridge")
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
            setBackgroundColor(Color.parseColor("#F7F4EF"))
        }
        root.addView(
            webView,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT),
        )

        status = TextView(this).apply {
            text = getString(R.string.starting)
            setTextColor(Color.parseColor("#6B6257"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#F7F4EF"))
        }
        root.addView(
            status,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 120, Gravity.BOTTOM).apply {
                val pad = (16 * resources.displayMetrics.density).toInt()
                setMargins(0, 0, 0, pad)
            },
        )
        setContentView(root)
        startServer()
    }

    private fun startServer() {
        Thread {
            try {
                val module = Python.getInstance().getModule("mobile_server")
                module.callAttr("run_server", port, outputDir.absolutePath)
            } catch (exc: Throwable) {
                runOnUiThread { status.text = "内核启动失败：${exc.message}" }
            }
        }.apply { isDaemon = true }.start()

        Thread {
            val deadline = System.currentTimeMillis() + 60_000
            while (System.currentTimeMillis() < deadline) {
                if (isUp(port)) {
                    runOnUiThread {
                        status.visibility = android.view.View.GONE
                        webView.loadUrl("http://127.0.0.1:$port/")
                    }
                    return@Thread
                }
                Thread.sleep(400)
            }
            runOnUiThread { status.text = "本地服务启动超时，请重启应用" }
        }.apply { isDaemon = true }.start()
    }

    private fun isUp(p: Int): Boolean = try {
        Socket().use { it.connect(InetSocketAddress("127.0.0.1", p), 300) }
        true
    } catch (_: Throwable) {
        false
    }

    /** 从其它 App「分享」过来的文本直接塞进输入框。 */
    private fun sharedText(): String? {
        if ((intent?.action ?: "") != Intent.ACTION_SEND) return null
        return intent?.getStringExtra(Intent.EXTRA_TEXT)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        sharedText()?.let { text ->
            val js = "window.__acceptShared && window.__acceptShared(${quote(text)})"
            webView.evaluateJavascript(js, null)
        }
    }

    override fun onBackPressed() {
        if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        webView.destroy()
        super.onDestroy()
    }

    private fun quote(text: String): String =
        '"' + text.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n") + '"'

    companion object {
        private const val PORT_BASE = 8731
    }
}
