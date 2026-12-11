# handdrawn-skill（手绘讲解动画引擎）

复现小红书手绘知识笔记的成片效果：**做旧纸 + 手写笔顺动画 + 手绘示意图 + 黑色字幕条 + 红印章**。
纯 Python + PIL 程序化渲染，不调生图/生视频模型，1280×720 / 30fps / h264。

已安装为全局 Skill：`C:\Users\Administrator\.agents\skills\handdrawn-explainer\`（那里有完整 SKILL.md 与 API 说明，本目录是开发副本）。

## 跑一遍

```powershell
$py="C:\Users\Administrator\AppData\Local\Programs\Python\Python313\python.exe"; $env:PYTHONUTF8="1"
cd F:\Code2\douyin-downloader\handdrawn-skill
& $py scripts\moon_demo.py --still 8.4 16.5 27.5 39.5     # 静帧校版式
& $py scripts\moon_demo.py --out ..\artifacts\xhs-6b127270\repro\moon_why_gap.mp4
```

## 结构

| 文件 | 作用 |
|---|---|
| `handdrawn/paper.py` | 做旧纸纹理（米黄底 + 颗粒 + 纤维 + 污渍 + 暗角） |
| `handdrawn/glyph.py` | hanzi-writer 笔画中心线数据（CDN 拉取 + `data/glyphs/` 缓存），缺字退化成字体 |
| `handdrawn/sketch.py` | 手抖几何 / 排线填充 / 钢笔 / Scene / Timeline / Painter / Renderer |
| `scripts/moon_demo.py` | 四幕 41 秒案例《月亮为什么会缺一块？》 |
| `data/glyphs/` | 字形缓存（已预热 34 个常用字） |

## 产物

- `artifacts/xhs-6b127270/repro/moon_why_gap.mp4` —— 复现成片（41s，1.9 MB）
- `artifacts/xhs-6b127270/repro/compare_source_vs_repro.jpg` —— 原片 / 复现 四格对比
- `artifacts/xhs-6b127270/source.mp4` —— 原片（小红书笔记已下载）
