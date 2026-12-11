# 万象素材台 Material Studio

跨平台「链接 → 原始素材」采集台。粘贴一条分享链接（或整段分享口令），自动识别平台并下载**官方 CDN 上的原始素材**——不是截图、不是二压、不是录屏。

- **桌面端**：Python + PySide6 壳 + 本地 Flask 服务 + Web UI（Windows 单文件 exe）
- **手机端**：Kotlin 壳 + WebView + Chaquopy（同一套 Python 解析核心跑在 Android 上，免装 Termux）
- **底座**：[MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader) v2.7.0 的 UI 骨架、多连接下载器与双端结构
- **许可**：GPL-3.0（见 [LICENSE](LICENSE)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）

## 六大主战场

| 平台 | 采集对象 | 关键点 |
|---|---|---|
| 抖音 | 视频 / 图文 / 实况 | 优先官方 CDN 无水印直链，失败降级网页嗅探 |
| B站 | 视频 / 弹幕 / 字幕 | PCDN 切换、分段 8 线程 Range |
| 豆包 | AI 生成原图 / 视频 / 分享素材 | 自研适配器，从页面运行态取原始产物 |
| 公众号 | 正文图文 / 音频 / 内嵌视频 / 封面 | `wx_fmt` 原图替换 + 离线 Markdown 归档 |
| 小红书 | 视频 / 图文 / 实况 | 原图优先，签名 URL 直取 |
| 视频号 | 视频流 | 捕获 + 密钥解密，产出标准 mp4 |

另含 yt-dlp 通用通道（YouTube / X / Instagram / TikTok 等）、网盘、磁力、Telegram。

## 快速开始（Windows）

```powershell
# 方式 A：安装包（推荐）
#   下载 dist\MaterialStudio-Setup-1.0.0.exe → 双击 → 自动装到 %LOCALAPPDATA%\MaterialStudio\app
#   并在桌面/开始菜单创建快捷方式

# 方式 B：便携版
#   解压 dist\MaterialStudio-Windows-x64-portable.zip → 双击 DouyinDownloader.exe

# 方式 C：源码跑
python -m pip install -r requirements.txt
python main.py
```

启动后自动打开浏览器（默认 `http://127.0.0.1:7868`，端口被占用会顺延）。

环境变量：`DOUYIN_DOWNLOADER_PORT`（强制端口）、`DOUYIN_DOWNLOADER_NO_BROWSER=1`（不自动开浏览器）。

## Android

```powershell
# 一次构建，产物在 dist\MaterialStudio-android-1.0.0.apk
powershell -ExecutionPolicy Bypass -File android\build_apk.ps1
```

构建自举：脚本会在 `.toolchain/` 里找 JDK 17 / Gradle 8.9，找不到才报错（也支持 `-JdkHome` / `-GradleHome` / `-SdkRoot` 显式指定）。手机端不依赖 `playwright` / `yt-dlp` / `opencv`，`android/app/src/mobile_python/watermark.py` 是桌面 `watermark.py` 的签名兼容层（无水印算法，等价于「兜底失败保留原图」）。

手机端能力：解析（六大平台）+ 下载 + 浏览器内预览 + 导出到系统「下载/MaterialStudio」，支持从任意 App「分享」文本直接进输入框。

## 架构

```
main.py                    本地服务入口（Flask + 浏览器），注册 web_api 与 material_studio 蓝图
platform_adapters/         六大平台适配器（can_handle / parse / download），Registry 统一调度
app/material_studio/       素材台中台：契约、识别、路由、五引擎、后处理、采集队列
  contract.py              ParsedMediaBundle / Asset / Detection 数据契约
  detect.py                链接识别（正则 + 口令特征 + 短链）
  router.py                双引擎路由 + Fallback 状态机
  engines/{native,material,browser,sniff,capture}.py
  postprocess/{naming,archive,watermark}.py
  integrations/            link-downloader 侧的非侵入式 Hook（Router Hook / Post-Processor Hook）
  web_api.py               /api/material/* 蓝图（parse / jobs / download / detect / capabilities）
android/                   Kotlin 壳 + Chaquopy 工程 + 构建脚本
web/                       Web UI（Claude 极简风）
docs/PRD-*.md              产品需求文档
tests/                     119 个用例（适配器契约、识别路由、后处理、集成）
```

### 双引擎与容错

```
输入文本
   │
   ├─ detect()  →  平台 + 置信度 + 命中规则
   │
   ├─ 豆包 / 公众号 / 视频号 ──▶ 自研适配器（material_studio）
   │                              失败 → capture / sniff 兜底
   │
   └─ 抖音 / 小红书 / B站 ─────▶ 已验证直链路径（native engine）
                                  失败 → yt-dlp → 内置浏览器嗅探 → 抓包
```

每个适配器返回的 `Asset` 必须声明 `http_headers`（Referer / Cookie / UA）与 `allow_multiconn`，避免 CDN 403 与分段损坏。

## 测试

```powershell
python -m pytest tests -q          # 119 passed
```

## 打包

```powershell
# Windows 单文件 exe
python -m PyInstaller --clean --noconfirm DouyinDownloader.spec

# Windows 安装器（17x MB 单文件，内嵌 exe，装完建快捷方式）
powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1

# Android APK
powershell -ExecutionPolicy Bypass -File android\build_apk.ps1
```

## 合规

本项目以 GPL-3.0 发布并链接上游 GPL 代码，分发二进制时须同时提供完整对应源码与许可声明。仅供个人学习与研究使用，请遵守各平台服务条款与当地法律；下载内容的权利归原作者所有。
