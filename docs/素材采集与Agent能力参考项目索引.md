# 素材采集与 Agent 能力参考项目索引

记录日期：2026-10-29。

用途：本项目功能未完成或遇到稳定性问题时，按功能查找参考实现。当前优先级是抖音的搜索、登录、结果提取、完整链接、解析下载与失败恢复。

**信息状态：下面的项目介绍来自用户提供的清单，不代表本项目已经逐项验证、接入或认可其性能宣称。** 有明确 `owner/repo` 的项目提供对应 GitHub 链接；只有名称的条目保留待确认，不猜测仓库。采纳前检查实际代码、维护状态、许可证及能否在当前环境复现。

## 1. 已给出仓库标识的项目

| 项目 | 用户提供的定位与覆盖 | 值得参考的功能 | 本项目使用优先级 |
| --- | --- | --- | --- |
| [dragon-hh/ai-boshu-crawler](https://github.com/dragon-hh/ai-boshu-crawler) | AI 博主跨平台采集与追踪；B站、抖音、小红书、YouTube；Python＋飞书多维表格 | 按平台拆分下载、同步和转写；博主、视频、内容作品的数据模型 | 中：后续作者订阅与归档模型 |
| [ballbasecn-star/claude-skill-douyin](https://github.com/ballbasecn-star/claude-skill-douyin) | 抖音运营分析 Skill；抓取博主内容、FunASR 转录、AI 分析、写入飞书 | 抖音采集流程、转录与分析的阶段编排 | 高：先核实采集模块；分析后置 |
| [sanjin587/info-collector](https://github.com/sanjin587/info-collector) | 本地内容采集工作台；X、抖音、小红书；Python，可归档到 Obsidian／飞书 | 上游采集工具解耦、X 转 Markdown、视频逐字稿；Agent-Reach／MediaCrawler 接入方式 | 高：工具边界与本地归档 |
| [SocialKit-API/skills](https://github.com/SocialKit-API/skills) | 商业 API 驱动的竞品监控；Instagram、YouTube、TikTok 等 | 转录、频道研究、竞品监控等 Skill 的接口组织 | 低：需 API Key／付费服务，非当前本地 MVP 默认依赖 |
| [guimatheus92/mcp-video-analyzer](https://github.com/guimatheus92/mcp-video-analyzer) | 视频理解 MCP Server／Agent Skill；用户清单提及 YouTube、Instagram、TikTok、X、Vimeo 等 | 转写、关键帧、OCR、元数据、多模态分析 | 中：下载完成后的分析阶段 |

## 2. 需要进一步确认仓库的项目

| 名称 | 用户提供的定位与特点 | 值得参考的功能 | 信息状态 |
| --- | --- | --- | --- |
| MediaSync | Next.js＋FastAPI＋yt-dlp 的 Web 工作台；多平台、Docker、NAS 队列；聚合搜索、订阅追踪、作者投稿与收藏夹；画质、字幕、封面及 B站弹幕 | 搜索发现到批量下载的 UI、订阅、后台任务队列 | 尚未提供唯一仓库地址；能力待核实 |
| Everything down | 本机解析的多平台视频／图文下载台；用户清单称无需 API Key，支持作者整号采集、断点续传、重试与本地转写 | 作者作品列表、失败恢复、下载状态模型 | 尚未提供唯一仓库地址；“无水印”等能力依平台与内容而定，未实测 |
| Elengrab | 用户清单称 Go 单文件／Docker 自托管下载器，基于 yt-dlp；媒体搜索、排序与浏览 | 轻量部署、本地素材浏览与搜索 | 尚未提供唯一仓库地址；需区分“已下载素材搜索”与“远端平台搜索”；1000+ 网站为待核实宣称 |
| RikkaHub Skills | 用户清单称 159 个 Skill 的集合，视频下载支持 2000+ 平台、多线程提速 5–10 倍，含图片抓取和音频提取 | Skill 包组织、下载能力的工具封装 | 尚未提供唯一仓库地址；数量、平台支持与速度均未实测 |

## 3. 本机已找到的 video-catcher Skill

位置：`C:/Users/Administrator/.agents/skills/video-catcher/SKILL.md`。

- 已阅读本机 Skill：描述了直链、yt-dlp、静态页面发现、隔离持久浏览器、请求上下文继承、音视频合并、文件验证与报告的执行链。
- 可参考：`.part` 文件、下载完整性校验、Referer／User-Agent／会话上下文传递、清晰度选择与实际媒体验证。
- 本机文件标注许可证为 **GPL-3.0-only**。当前仅参考思路，不据此声称已复制或集成其代码。
- 该 Skill 以输入链接后的媒体发现和下载为主，不能据此推断已经解决抖音站内搜索、登录验证或所有平台覆盖。
- 用户描述的“自动解析、嗅探、合并、重试、360p–4K”等能力仍需按具体目标实测。

## 4. 按当前缺口选参考

| 遇到的问题 | 优先查看 | 必须确认的证据 |
| --- | --- | --- |
| 抖音搜索、作者作品列表 | claude-skill-douyin、ai-boshu-crawler；info-collector 的上游采集适配 | 是否真有站内搜索；是否要求第三方 API；是否依赖用户登录；实际返回的作品 ID／URL |
| 登录持久化和浏览器会话 | 当前项目浏览器层；video-catcher 的请求上下文设计 | 是否复用同一账户；验证码如何接管；会话是否泄露到日志或外部服务 |
| 结果到链接的准确性 | 平台采集模块、info-collector | 来源可追溯、签名参数保留、按作品 ID 去重、无关推荐不混入 |
| 媒体解析或下载失败 | video-catcher；Everything down（仓库待确认） | 同一来源能否实际下载；文件是否可解码；失败是否清理临时文件 |
| 任务队列、重试、断点 | MediaSync／Everything down（仓库待确认） | 重启恢复、重复提交、部分失败、取消边界是否真正实现 |
| 转写／OCR／关键帧／分析 | mcp-video-analyzer、claude-skill-douyin | 模型依赖、资源需求、时间戳、输出准确性；放在采集 MVP 之后 |

## 5. 采用记录

每次实际采用参考时补充：仓库 URL、commit/tag、相关文件、许可证、采用的思路或代码范围、本地复现结果。不要把 README 的支持列表或一次演示当作长期稳定性的证据。

当前状态：尚未将上述 GitHub 项目代码引入本项目；现有 MVP 继续以本地 Python 服务和应用浏览器为基础。
