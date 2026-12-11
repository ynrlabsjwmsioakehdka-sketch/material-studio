# 视频号实现与验证记录

目标：用户测试链接 https://weixin.qq.com/sph/ApY8h3x7Vx 必须完成真实下载和解码验证。

## 已核对的开源实现

- putyy/res-downloader（Apache-2.0）：本地代理修改微信播放器 JS 的 media getter，获取 objectDesc.media 中的 url、urlToken、decodeKey。不是匿名分享链接解析器。
- ltaoo/wx_channels_download：支持微信播放采集，以及使用本人元宝登录态的分享链接解析；新版许可为 MIT + Commons Clause。本项目未复制其实现。
- JeasonKim/wx-sph-cli、zhengzhentao86/download-wechat-channels：同样使用本人元宝登录态，不提供免登录保证。

## 当前证据

- 微信匿名分享接口能够返回该作品标题与封面，未返回可播放视频。
- 当前应用内浏览器元宝页面未登录。
- 经用户授权尝试登录态复用：Chrome 没有元宝必要登录项；Edge 标准读取失败，进一步宽范围诊断被自动审批拒绝。限定元宝域名的只读 SQL 统计也因数据库不可用失败；没有输出或保存 Cookie。
- Python ISAAC-64 与腾讯公开 decrypt-video-core/1.3.0 WASM 的三个完整 128KB 测试向量逐字节一致。
- 采集代理的 HTTPS 转发、脚本注入、媒体元数据接收通过本机集成测试；测试未安装系统证书或改动系统代理。

## 软件中的路径

1. 小红书和原有平台继续使用各自适配器。
2. 视频号保留官方接口和元宝浏览器登录模式。
3. 新增“微信播放采集”：用户明确确认后，启动限时本地代理，采集当前微信播放器公开给页面的视频元数据，选择资源后进入现有下载队列。
4. 只检查 res.wx.qq.com、channels.weixin.qq.com、wxapp.tc.qq.com 三个精确主机，其他 HTTPS 连接原样转发；已有 HTTP 上游代理保留。
5. 临时证书限制 DNS 范围，停止/退出/15 分钟到期恢复代理并移除证书；独立 watchdog 处理父进程异常退出。

## 最新真实验收（用户更换目标）

用户将验收链接更换为 https://weixin.qq.com/sph/AlNzPy6Ecp ，作品为小宁Ultra的“总裁，在上海20平的‘姐’景房别墅您喜欢吗？#小宁”。

- 通过已打包 EXE 的代理注入取得该目标资源，与官方公开标题匹配。
- 下载前缀确为加密数据；程序自动 ISAAC-64 解密后生成有效 MP4。
- 实际文件 440,884,488 字节，1080×1920，30 FPS，231.27 秒；FFmpeg 对完整音视频解码成功。
- 证据见 diagnostics/channels-live-verification.json 和 downloads/channels-live-acceptance/视频号。
- 原代理 http://127.0.0.1:12450 已恢复，临时证书确认移除。
- 真实测试发现 certutil 删除根证书可能等待隐藏确认框；已改为准确指纹定位当前用户物理证书存储的单项清理，新增幂等与范围测试。

## 未覆盖路径

- 原链接被用户替换，不再作为本次验收目标。
- 后续界面更新中元宝登录态已可用，默认元宝路径实测同一目标解析及下载成功：20,717,935 字节，576×1024，231.27 秒，完整解码通过。已验证两条路径。

不能用模拟数据测试或“取得封面”替代上述验收。

## 2026-10-05 故障诊断：元宝登录态丢失

用户报告视频号链接全部解析失败，其他平台正常。实测结论：

- 官方匿名接口（finder-preview get_feed_info）今天仍在线，短链 301 跳转正常，但响应只有 authorInfo/feedInfo 元数据（描述、封面、计数），没有 h264VideoInfo/videoUrl——匿名请求拿不到视频是微信的策略，不是程序退化。
- 腾讯元宝内部解析接口 /api/weixin/get_parse_result 未登录时返回 401（body 错误码 20000），接口本体仍在。
- 直接原因：元宝登录态存放在 %TEMP%\material-downloader\browser-profile，9 月 7 日至 10 月 5 日之间被系统临时文件清理删除。之后解析会打开未登录的元宝页面，程序空轮询 180 秒后报“仍未返回可播放地址”，用户无从知道要先登录。

### 修复

1. core/browser.py：浏览器 profile 移到 %LOCALAPPDATA%\material-downloader\browser-profile（持久），不可写时才回退 temp；首次运行把旧 temp profile（含未失效的登录态）一次性迁移过去。
2. core/video_browser.py：轮询遇到 401 视为未登录——窗口自动转到 yuanbao.tencent.com/login，等待延长到 5 分钟，超时后给出“元宝尚未登录，请扫码登录后重试”的明确错误。
3. platform_adapters/channels.py：接口只返回封面（含 data.errMsg.type 提示）时，明确说明匿名请求拿不到视频，指向元宝登录解析与微信播放采集。
4. web/app.js：采集状态显示 script_hits；运行中若始终为 0，提示当前微信客户端版本可能不兼容采集方式（社区报告微信 PC 4.1.12.26 起同类注入方案失效，见 ltaoo/wx_channels_download issue #497）。

验证：官方接口实测（201 + 仅元数据）；元宝 401 实测；Edge 持久 profile 打开元宝正常；50 项自动化测试通过。恢复登录后的完整解析与下载需要用户以真实账户重新验收。


## 2026-10-05（晚）改为官方网页扫码为主路径

用户实测发现两个问题：EXE 中 Edge 启动偶发"Target page, context or browser has been closed"（源码同环境可复现，且同一目录稍后重试即成功；Edge 无崩溃记录，属调试管道交接的偶发抖动），以及元宝登录页引导并不可靠。用户要求更换实现方式。

处理：

1. core/browser.py 新增 launch_persistent_with_retry：启动失败自动重试 3 次，每次清理占用本应用 profile 的残留浏览器进程（只匹配自身 user-data-dir，不碰用户自己的浏览器），最终失败抛出中文 BrowserLaunchError。render_page_html 与 video_browser 共用。
2. 新默认解析模式 web（read_channels_feed_web）：打开分享链接 → 页面内同源调用官方 get_feed_info → 未取得视频时跳转 channels.weixin.qq.com，匿名会 302/前端跳到 login.html，等待用户微信扫码（最长 5 分钟），登录后回到分享页再次调用官方接口。不依赖任何第三方产品。
3. 元宝解析降级为备选模式（source_mode=yuanbao），公开接口模式保留（仅元数据，会明确提示）。
4. 匿名实测：分享页接口返回 errCode 0 + 元数据（无视频字段）；登录等待分支验证 Edge 窗口停在登录页等待扫码。
5. 已知限制：登录后官方接口是否对所有分享作品返回视频直链，需用户扫码后实测；若个别作品受限，接口会返回 errMsg 提示，程序如实转述。

## 2026-10-05（夜）网页扫码路径废弃，回归元宝为默认

用户实测官方网页扫码路径：扫码后视频号助手拦截播放，要求跳转手机微信观看——网页登录态拿不到任意分享作品的直链，该路径不通。按用户决定：

- 删除 read_channels_feed_web 与相关 UI 选项；默认解析方式回到"腾讯元宝 · 登录解析"（source_mode=yuanbao），官方公开接口保留为仅元数据选项。
- 元宝路径保留本轮全部加固：登录态存 %LOCALAPPDATA% 不再被清理、401 自动打开元宝登录页并等待 5 分钟、浏览器启动失败自动重试 3 次、报错全部中文化。
