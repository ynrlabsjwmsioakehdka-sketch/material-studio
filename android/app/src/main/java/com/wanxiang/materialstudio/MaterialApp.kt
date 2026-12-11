package com.wanxiang.materialstudio

import android.app.Application
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * 进程级 Python 运行时。
 *
 * Chaquopy 只允许启动一次：Application 里启动，Activity 重建时不会重复加载。
 */
class MaterialApp : Application() {
    override fun onCreate() {
        super.onCreate()
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
    }
}
