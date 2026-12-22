# ADR 0049：AI 助手给出链接，点开跳到 PageTide 里的位置

2026-12-22。owner 提出场景（“讲论文时附带一个链接，一点就唤起 PageTide 并跳到那个地方”，以及跳到画像等标签页），看过计划后回复“按计划做”。批准的是下面的链接格式、安全规则和 `link_to` 工具；没有批准发布。

## 做法

- 用官方 `tauri-plugin-deep-link`（2.4.x，和现有 tauri 2.11 配套）注册自定义协议。macOS 由打包时写进 Info.plist 的 `CFBundleURLTypes` 注册；Windows 由 NSIS 安装包注册，第二次启动带的链接经 `tauri-plugin-single-instance`（`deep-link` 功能）转给已运行的窗口。
- 正式版注册 `pagetide://`，开发版注册 `pagetide-dev://`，开发版不会抢走正式版的链接：
  - `src-tauri/tauri.conf.json` 默认是开发版；CI 正式版加 `--config tauri.release.conf.json`。
  - 同一个配置还决定装进 `backend/url-scheme` 的文件，`link_to` 读它来决定链接用哪个协议（助手启动后端时拿不到外壳的环境变量）。源码运行一律按开发版。
  - Rust 端按 `PAGETIDE_RELEASE` 决定接受哪个协议；`build.rs` 发现它和打包配置不一致时直接报错。
- 外壳只检查协议、长度（4096）和是否全是可见 ASCII，把最新一条存起来；页面用 `take_deep_link` 取走。链接文本从不拼进脚本。应用还在启动时，链接等页面加载完再执行。

## 链接格式

```
<scheme>://paper/<URL 编码的论文 key>?project=<id>&page=<n>&quote=<URL 编码的短引文>
<scheme>://project/<id>?view=today|library|profile|page
<scheme>://settings
```

- `project`、`page`、`quote` 都可省略；`view` 默认 `today`，`page` 指项目设置页。
- 上限：整条链接 4096 字符（300 个汉字编码后约 2.7 KB，所以不是 2 KB），论文 key 1000，引文 300，页码 1–10000。
- 表里没有的协议、主机、参数、重复参数、控制字符：整条不执行，提示“没找到这个链接指向的内容”。只有 `app/static/deep-link.js` 解析链接。
- 有页码且本机有 PDF：打开阅读器翻到该页，有引文就在文本层里找第一处并标出（忽略大小写、空格、连字符、重音和引号形状）；找不到时仍停在该页，提示“原文没找到这句”。否则打开论文详情卡片。

## 安全规则

链接可能来自任何网页或文档，所以**点链接只做跳转**：

- 不记录反馈、曝光或打开事件，不调用模型，不下载，不触发抓取或知网检索。阅读器平时走的 `/api/pdf/prepare` 会联网下载，链接改走只读的 `/api/pdf/local`。
- 阅读器平时打开时会写的两样东西，链接打开时先扣住：阅读会话（一条设置）和提取的正文。只读的状态读取和本地提取照常立即进行。用户在**这篇论文的页面或缩略图里**点击、滚动、触摸或按键（Esc 除外），或者对它提问（先存好再发送），才写入；先关掉阅读器或换了另一篇就丢弃，这篇不留任何记录。
- 链接不触发知网完整摘要读取；链接引起的切换项目不触发自动更新。页面启动时如果有链接在等（冷启动，或从别的页面转回主页），这次启动跳过 `autoMaintain()` 和 `cnkiResume()`。已经开着的应用收到链接不会停掉正在进行的任务；自动更新记住它是为哪个项目开始的，结束时的知网部分仍用那个项目。
- 离开页面前先保存正在写的笔记和论文库草稿，保存失败就留在原地。设置页和项目设置页有未保存的修改时先问，不离开就丢掉链接；学习图有未保存的修改时直接不打开并提示。转给主页的链接 60 秒后作废。
- 切换项目、切换标签页会记住“当前项目”（浏览器本地存储），这是跳转本身。
- 引导或演示项目进行中不跳到真实数据，只提示；有对话框开着时不跳转；正在创建或导入项目时不离开页面。
- 例外：论文库页和批注列表第一次有人查看时会建自己的表（幂等的结构初始化，和手动点进去一样）。测试先做一次这个初始化，再比对数据库全部内容和文件。

## link_to 工具（MCP，第 10 个，只读）

输入 `target`（`paper` / `project` / `settings`）及 `paper_key`、`project_id`、`page`、`quote`、`view`。`project_id` 上限 100 字符（和页面一致）。`has_pdf` 与 `/api/pdf/local` 用同一个判断（`eligibility.local_pdf`：记录的文件存在、是 PDF、哈希相符）。引文的归一化在页面和 Python 里逐字符一致，共用 `tests/fixtures/quote_match_vectors.json`。返回前核对：论文和项目存在；页码不超过已提取正文的页数；引文确实出现在该页的已存正文里（和页面同一套匹配规则）。没有已存正文时拒绝带引文。返回 `{url, app_url, label, checked, note}`（`url` 见下面的补记），`label` 不含论文文字，`checked.title` 按不可信数据包裹。

Skill 要求：引用具体段落时紧跟一个链接；建议改画像后给画像页链接；不自己拼链接。

## 没验证的

- 真正点击链接唤起应用（macOS 冷启动、已运行、最小化），由 owner 试。
- Windows：NSIS 注册协议、单实例转发、整个 Windows 构建。
- 正式版打包出的 Info.plist（只在 CI 里检查）。
- 本机打开页在各浏览器里的实际表现：首次询问框、Safari 是否必须点按钮、关页是否成功。
- 开发版和正式版的 bundle identifier 相同，两者同时存在时 macOS LaunchServices 如何分派链接。错发到另一版时链接会被协议检查丢掉。

## 补记（2026-12-22）：链接改走本机 http 打开页

**为什么。** owner 实测：Claude Desktop 和 Codex 会去掉协议不是 `http(s)` 或 `file` 的链接，只剩链接文字，没有可点的东西。参考 answer-me-with-html：它只给 `http(s)` / `file` 链接，在固定的本机端口提供页面，只接受回环 Host。

**做法。** `app/link_opener.py` 在固定端口提供打开页：正式版 38517，开发版 38518（按 `link_to` 读的同一个 `url-scheme` 判断），只绑 127.0.0.1。

- 由 MCP 进程（`pagetide-server --mcp`，启动时起后台线程，助手开着就在，PageTide 窗口关着链接也能用）和桌面后端（应用开着时，助手退出后旧链接仍然能点）提供。谁先占到端口谁提供；其他进程每 5 秒试着接手（这个后台循环只尝试绑定，不发请求），只有在调用 `link_to` 且自己绑不上时才向占用者发一次识别请求。
- 端口不能提供服务时（别的程序占着，或刚释放还绑不上），`link_to` 的 `url` 退回自定义协议，`note` 说明可能点不了、可点的链接可能需要开着 PageTide。
- 识别是质询应答：`GET /pagetide-link-opener?n=<随机十六进制>`，占用者回 `{"app":"pagetide","scheme":…,"mac":HMAC-SHA256(key, n)}`，协议一致且 MAC 对得上才算自己人。`key` 是 32 字节随机数，存在当前用户的缓存目录（macOS `~/Library/Caches/PageTide(-Dev)/link-opener.key`，Windows `%LOCALAPPDATA%\PageTide(-Dev)\link-opener.key`），权限 0600，第一次用到时原子创建，两个进程共用。这是 MCP 进程唯一会写的文件，在资料库之外。整个识别限时 1 秒、最多读 4 KB；判定不是自己人后 10 秒内不再问。
- 绑端口时不设 `SO_REUSEADDR`：macOS 上它能让我们在别的程序监听 `0.0.0.0:端口` 时再绑 `127.0.0.1`，抢走对方的回环连接。代价是服务端先关连接会留下约 30 秒 TIME_WAIT、下一个进程绑不上，所以服务端发完响应后最多等 2 秒让客户端先关。不按长度关连接的客户端仍会造成这段延迟。
- 只有 `GET /open/paper/<key>?project=&page=&quote=`、`/open/project/<id>?view=`、`/open/settings` 和上面的识别路由；其他路径 404，其他方法 405，HTTP/0.9 和读不懂的请求 400。
- 打开页服务启动失败只写一行 stderr，不影响应用和 MCP 启动。`PAGETIDE_LINK_PORT`（只给测试用）只接受 0–65535 的 ASCII 数字。
- 论文 key 或项目 id 是 `.` 或 `..` 时不能做成链接（两边解析器都拒绝，`link_to` 报错）：浏览器和 URL 库会把这种路径段折叠掉，写成 `%2E` 也一样。
- `link_to` 返回 `url`（http）和 `app_url`（自定义协议）。Skill 要求用 `url` 写成带简短说明的 Markdown 链接，终端里直接给裸地址。点开后浏览器出现一下，再进 PageTide。

**安全理由。**

- 只做跳转：这个服务不开数据库、除自己的密钥文件外不读写文件、不联网、不记请求日志。页面里没有库里的数据，只有请求本身带来的、校验后重新编码的链接。
- 只在回环地址监听，并且只接受 `127.0.0.1:<端口>` / `localhost:<端口>` 的 Host（挡 DNS rebinding）。
- 语法和上限与 `deep-link.js` 一致（共用 `tests/fixtures/link_grammar_vectors.json`）；自定义协议地址只由校验过的部分拼出。
- 响应带严格 CSP（脚本和样式按哈希放行）、`frame-ancestors 'none'`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cache-Control: no-store`。
- 网页不能借打开页跳进应用：`/open/…` 要求 `Sec-Fetch-Site` 缺省或为 `none`，带 `Sec-Fetch-Mode` / `Sec-Fetch-Dest` 时必须是 `navigate` / `document`（用户从别的应用点开，或自己粘进地址栏），否则 403。识别路由拒绝任何带 `Origin` 或 `Sec-Fetch-*` 的请求。所有响应带 `Cross-Origin-Resource-Policy` 和 `Cross-Origin-Opener-Policy: same-origin`。不发送这些请求头的旧浏览器挡不住，效果等同于网页直接放一个 `pagetide://` 链接，“点链接只做跳转”仍然成立。
- 剩下的风险：同一用户身份运行的恶意程序读得到密钥，不在防护范围内。其他用户和沙盒应用没有密钥，占了端口也不会让 `link_to` 把 http 链接指向它们；但**已经发出去的** http 链接，如果在它们占着端口时被点开，请求（含论文 key 和引文）仍会到它们那里。

**网页里的链接。** 因为上面的请求头检查，聊天界面本身是网页（或应用内嵌网页视图）时，点链接可能得到 403，需要把地址复制到地址栏。Claude Desktop、Codex 里实际发什么请求头还没试。

**Windows 端口延迟（未验证）。** Windows 用 `SO_EXCLUSIVEADDRUSE`，持有端口的进程退出后，若有连接处于 TIME_WAIT 或尚未关完，下一个进程可能在一段时间内绑不上；期间 `link_to` 返回自定义协议地址，旧链接要等端口可用或打开 PageTide 后才点得开。这里没有 Windows 机器，没有测过。密钥所在的 `%LOCALAPPDATA%\PageTide` 也是安装器的默认安装目录，卸载后可能留下这个文件。

**已知取舍。** 打开页 10 秒后才尝试关闭自己：浏览器第一次会先问“是否打开应用”，关得太早会把询问框一起关掉。浏览器可能拒绝脚本关页，这时页面上写着“可以关闭这个页面”。浏览器历史里会留下这个地址（含论文 key 和引文），只在本机。
