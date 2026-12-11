# 万象素材台 Material Studio v1.0.0

首个可安装版本：桌面端（Windows）与手机端（Android）同时可用，六大平台采集通道全部打通。

## 下载

| 平台 | 文件 | 说明 |
|---|---|---|
| Windows | `MaterialStudio-Setup-1.0.0.exe` | 单文件安装器（内嵌主程序），装完自动建桌面/开始菜单快捷方式 |
| Windows | `MaterialStudio-Windows-x64-portable.zip` | 便携版，解压双击 `DouyinDownloader.exe` 即用 |
| Android | `MaterialStudio-android-1.0.0.apk` | Android 8.0+（arm64-v8a / x86_64），内置 Python 运行时 |

## 本版能力

- **六大平台**：抖音（视频/图文/实况）、B站（视频/弹幕/字幕）、豆包（AI 生成原图/视频）、公众号（正文图文/音频/内嵌视频/封面）、小红书（视频/图文/实况）、视频号（视频流）
- **双引擎路由**：豆包/公众号/视频号走自研适配器；抖音/小红书/B站优先直链，失败自动降级 yt-dlp → 内置浏览器嗅探 → 抓包
- **智能识别**：整段分享口令里抽链接、短链展开、平台角标区分，一个输入框处理全部
- **原图优先 + 本地去水印兜底**：原图拿不到时按开关走本地修复，失败保留原图
- **统一素材目录**：按平台/作者/作品自动分目录，命名规范化，可一键打开结果目录
- **公众号离线归档**：图片（`wx_fmt` 原图替换）+ 音频 + 内嵌视频 + Markdown/HTML 正文成套落盘
- **采集助手**：主页/批量采集队列，带限流与风控退避，批量结果回流成卡片队列
- **手机端**：同一套解析核心（Chaquopy），支持浏览器预览、导出到系统「下载/MaterialStudio」、从任意 App 分享文本直接进输入框

## 已知限制

- 视频号采集依赖本机抓包/解密链路，仅 Windows 端具备；Android 端该平台降级为「复制链接到桌面端处理」
- 本地去水印为可选重依赖（ONNX 模型按需下载），Android 端不启用，等价于保留原图
- 部分平台需要登录态：先在应用内用内置浏览器登录一次，凭证经 DPAPI（Windows）/ Keystore（Android）加密保存

## 校验

```
SHA256  见各文件旁的 .sha256
测试    python -m pytest tests -q  →  119 passed
```

GPL-3.0。上游底座：[MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader) v2.7.0。
