package com.wanxiang.materialstudio

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicReference

/**
 * WebView <-> Android 的桥。
 *
 * 只做三件事：读剪贴板（手机上没法 Ctrl+V）、把本地素材导出到系统「下载」目录、
 * 报告输出目录。所有耗时操作都放到后台线程，方法本身立即返回。
 */
class ExportBridge(
    private val context: Context,
    val outputDir: File,
) {
    private val main = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun outputDir(): String = outputDir.absolutePath

    @JavascriptInterface
    fun clipboard(): String {
        val ref = AtomicReference("")
        val latch = CountDownLatch(1)
        main.post {
            try {
                val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                val clip = manager.primaryClip
                if (clip != null && clip.itemCount > 0) {
                    ref.set(clip.getItemAt(0).coerceToText(context).toString())
                }
            } catch (_: Throwable) {
                // 剪贴板被系统拒绝时静默返回空串
            } finally {
                latch.countDown()
            }
        }
        latch.await(1200, java.util.concurrent.TimeUnit.MILLISECONDS)
        return ref.get()
    }

    @JavascriptInterface
    fun exportToDownloads(): String {
        Thread {
            try {
                exportFiles()
            } catch (_: Throwable) {
                // 导出失败不影响下载本身，素材仍在应用私有目录
            }
        }.start()
        return "exporting"
    }

    private fun exportFiles() {
        if (!outputDir.exists()) return
        val files = outputDir.walkTopDown().filter { it.isFile && it.length() > 0 }.toList()
        for (file in files) {
            val rel = file.relativeTo(outputDir).path.replace('\\', '/')
            val mime = mimeOf(file.name)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val values = ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, file.name)
                    put(MediaStore.MediaColumns.MIME_TYPE, mime)
                    put(
                        MediaStore.MediaColumns.RELATIVE_PATH,
                        "${Environment.DIRECTORY_DOWNLOADS}/MaterialStudio/" + rel.substringBeforeLast('/', ""),
                    )
                    put(MediaStore.MediaColumns.IS_PENDING, 1)
                }
                val resolver = context.contentResolver
                val uri: Uri? = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                if (uri != null) {
                    resolver.openOutputStream(uri)?.use { out -> file.inputStream().use { it.copyTo(out) } }
                    values.clear()
                    values.put(MediaStore.MediaColumns.IS_PENDING, 0)
                    resolver.update(uri, values, null, null)
                }
            } else {
                @Suppress("DEPRECATION")
                val downloads = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
                val target = File(downloads, "MaterialStudio/$rel")
                target.parentFile?.mkdirs()
                file.copyTo(target, overwrite = true)
            }
        }
    }

    private fun mimeOf(name: String): String {
        return when (name.substringAfterLast('.', "").lowercase()) {
            "jpg", "jpeg" -> "image/jpeg"
            "png" -> "image/png"
            "webp" -> "image/webp"
            "gif" -> "image/gif"
            "mp4" -> "video/mp4"
            "mov" -> "video/quicktime"
            "m4a" -> "audio/mp4"
            "mp3" -> "audio/mpeg"
            "md" -> "text/markdown"
            "html" -> "text/html"
            "json" -> "application/json"
            else -> "application/octet-stream"
        }
    }
}
