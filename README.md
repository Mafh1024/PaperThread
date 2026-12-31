# PaperThread｜学术论文辅助阅读与知识脉络梳理工具

应用界面显示「论文脉络」，仓库和安装包沿用 PaperThread。左侧保留上传论文、我的文献、阅读历史、文献搜索、知识图谱、平台聚合及用户的排序，底部固定齿轮「设置」。界面统一为简体中文，论文题录、正文、用户输入和外部网页保留原文。

## 外观与操作

- 普通页面初次打开使用白底，知识图谱单独使用黑底。设置中可以更改浅色、深色、跟随系统，单独调整图谱背景，或开关导入后的联网分析。图谱右上角切换明暗只影响图谱。
- 「设置 → 快捷键」支持改键、冲突提示和恢复默认。默认用 ⌘K 搜索、⌘O 上传、⌘1 至 ⌘4 打开文献库、历史、图谱和平台，⌘B 收放侧栏，⌘⇧L 切换明暗，⌘ 加逗号打开设置。Windows 对应使用 Ctrl 和 Shift。
- 新版桌面端把外观、快捷键和文献视图写入用户数据目录的 `preferences.json`。浏览器和未提供偏好接口的旧安装版按当前本地站点保存。源码关联会更新前端和后端，原生菜单、应用图标及桌面偏好接口随桌面主进程更新。

启动进入「文献搜索」，首页保留检索框和四个可点击的示例。点击「上传论文」选择 PDF，也可以拖入文件。右上「检索设置」可补充论文或代码链接、关闭上传后的联网分析。没有打开论文时，图谱按需读取 `public/papers.json` 的 OpenAlex 样本。打开论文后，图谱以当前论文为中心。

## 平台聚合

点击「平台聚合」进入知网，选择左侧平台切换网站。网页在独立的 Electron 会话中打开，不读取其他浏览器的登录状态。站内新窗口链接在新标签中打开，顶部可返回、前进、刷新或回到平台首页。切到其他功能再返回时保留已打开的网页。

功能栏和网站列表均可拖动排序。中文在前、英文在后，点击分类箭头折叠或展开。通过「添加搜索引擎」选择分类并填写名称和 HTTP(S) 网址，悬停平台后点铅笔编辑或删除。桌面端清单位于应用用户数据目录的 platforms.json。网页内嵌需要新版桌面端。更新桌面主进程请运行 npm run desktop:dev 或重新打包。

## 安装与源码联动

日常更新只同步 main，不再上传安装包到 GitHub Release Assets。Mac 使用已关联的桌面应用。Windows 在本机按下方流程启动或打包。

需要边改代码边看效果时，在安装版菜单中选择「工作目录 → 关联本地源码」，选中已初始化依赖的仓库。Vue 保存后会热更新，Python 保存后会重启后端。用「切回安装版」恢复随安装包发布的版本。关联只读取本机目录，Git 同步按下方协作流程执行。

## 源码开发环境（Mac / Windows）

两人使用同一个 main 分支。先安装 Git、Node.js 24 或 26 和 uv。在终端或 Windows 命令提示符（cmd）执行以下命令。已经有仓库的同学直接在仓库内执行最后两行。

```sh
git clone https://github.com/Mafh1024/PaperThread.git
cd PaperThread
npm ci
npm run desktop:setup
```

初始化会准备 Python 3.13、Electron 和打包工具，在系统桌面创建 **PaperThread**。双击即可启动本机源码，关闭主窗口会停止本次服务。也可以运行 `npm run desktop:dev` 查看日志。快捷方式依赖仓库，移动仓库后重新执行 setup。Mac 首次启动需允许访问桌面目录。

- 改 Vue/CSS 可直接看效果。改 backend 下的 Python 文件会重启服务，重新发起查询即可，运行中的任务会中断。改 desktop/main.cjs 或 server.py 会重启窗口。
- 依赖变化时先退出软件，再执行 `npm ci` 和 `npm run desktop:setup`。两人各自安装依赖，禁止同步 node_modules 和 .venv。
- 开发版和网页开发服务共用仓库下的 SQLite，避免同时处理分析任务。独立版将数据保存在系统应用数据目录。
- 需要独立安装包时在目标系统执行 `npm run desktop:pack`。输出在 release 下，Mac 为 DMG，Windows 为 NSIS EXE。独立版包含打包时的源码快照，日常开发请用桌面快捷方式。

### Windows 队友与 AI 本机验收

1. 退出 PaperThread，确认在 Windows 本机仓库根目录，检查 `git status -sb`。干净的 main 执行 `git pull --ff-only origin main`。有本地修改先保留并处理冲突。
2. 用 PowerShell 检查 `node --version`、`npm.cmd --version` 和 `uv --version`。首次或依赖变化时依次执行 `npm.cmd ci`、`npm.cmd run desktop:setup`。双击桌面快捷方式，打开论文并测试收藏和图谱。启动失败时运行 `npm.cmd run desktop:dev` 看日志。
3. 关闭开发窗口，在本机执行 `npm.cmd run desktop:pack`。安装并启动 `release` 下的 EXE，核对六项导航、底部设置、书架视图、图谱背景、搜索、上传与退出。需要联动时再关联源码目录，验证 Vue 保存后更新。记录失败步骤、系统架构和报错。不要提交本机依赖或安装包，不调用发布工作流。

### 本地界面验收

更新依赖后执行 `npm ci`。准备好桌面环境后，运行 `npm run build` 和 `node desktop/smoke.cjs --source`。后者使用临时配置、数据库和原件目录，检查中文导航、检索示例、图标与列表、快捷键冲突和保存、接口、图谱黑底及返回白底。Windows 打包后可执行 `node desktop/smoke.cjs` 检查 `release/win-unpacked/PaperThread.exe`。

## 两人协作

先读 [AGENTS.md](AGENTS.md) 和 [协作.md](协作.md)。如果本地仍在旧 master 分支且没有本地 main，先保存本地改动，再执行 `git fetch origin`、`git branch -m master main` 和 `git branch -u origin/main main`。

日常开始前在干净的 main 上执行 `git pull --ff-only origin main`。每次修改都在协作.md 追加记录，与对应文件一起提交。推送前先 `git pull --rebase origin main`，如有冲突保留双方内容并复测，最后 `git push origin main`。无需另建分支。

源码按职责组织。src 是界面，backend 是 Python 服务，desktop 是双端启动与打包，public 存样本，scripts 存数据脚本，tests 存测试。生成目录不提交。

## 检索与阅读

「文献搜索」默认自动识别 DOI、arXiv、OpenAlex W 编号、Semantic Scholar 40 位 ID 和 CorpusId:数字。完整长标题精确匹配后进入单篇，容易重名的短标题可选「单篇」。选择「主题」按关键词或问题查找。常见中文领域有英文检索词映射，其他查询使用原词。上传时显示浏览器发送进度，上传成功后转到我的文献，后端继续分析。

- `GET /api/search?q=深度学习&topic=true` 并行检索四个平台的首批候选，合并去重后按 75% 相关性（标题匹配和来源排名）与 25% 对数被引量排序。未返回被引量的记录不加被引分。筛选数量仅代表本批，平台被引统计口径可能不同。结果包含至少三个年份时，可以点击柱形图按年筛选。图中最多显示截至最新结果年份的 12 年，较早年份可用下拉框选择。
- `GET /api/paper/{id}` 可在排队和分析期间读取已有题录和书目，尚无题录时返回 409。通过 `GET /api/reading` 获取本地阅读记录。详情页参考文献和施引文献各至多 10 条，点击标题在应用内打开。右上角打开以当前论文为中心的三层图谱。
### 内置 PDF 阅读器与本地原件

软件内嵌 **Zotero 官方开源阅读器（`zotero/reader` 的 web 构建版，基于 pdf.js，AGPL-3.0）** 作为内置 PDF 阅读器，用户无需安装 Zotero 桌面软件或登录账号。

- **原件落盘**：上传 PDF 时原件会持久保存到本地数据目录 `pdfs/{任务ID}.pdf`（桌面版即 `%APPDATA%\PaperThread\pdfs`，开发版与 SQLite 同目录；可用环境变量 `PT_PDF_DIR` 覆盖），采用临时文件原子替换写入。重试任务会同步复制原件。
- **软件内直接阅读**。有本地原件或可用开放全文时，从详情页点「进入阅读」打开内置阅读器。支持目录、缩略图、全文搜索、缩放、页码跳转、高亮、下划线、便签、选区复制和页码记忆。阅读器把滚动、鼠标、键盘活动回传给主页面，用于统计有效阅读时长和估算阅读进度。
- **本地优先与 Range**：`GET /api/pdf/{id}` 优先返回本地保存的用户原件（不依赖后台分析是否完成、不受外部域名白名单限制），支持 HTTP Range 分段请求（200/206/416）与 `?download=true` 下载；本地无原件时再回退 `.pdf-cache` 中的开放全文（OA）。`GET /api/paper/{id}` 返回 `has_local_pdf` 供前端判断。
- **批注持久化**：`GET/PUT /api/pdf/{id}/annotations` 按任务把批注保存到本地数据库 `pt_records`（`kind='annot'`），重启或从收藏/历史重进后自动恢复。桥接页 `public/zreader/host.html` 将阅读器增量回调 `onSaveAnnotations`（变更子集）与 `onDeleteAnnotations`（ID 数组）合并为全量快照，通过串行 Promise 队列顺序上传，避免并发覆盖丢数据。

第三方组件说明：`public/zreader/` 存放 Zotero Reader 官方 CI 预构建的 web 产物（已附 AGPL-3.0 许可证全文 `COPYING`），随仓库提交以便 Mac/Windows 直接 `npm run build` 和 `desktop:pack` 而无需各自编译 pdf.js。桥接页 `public/zreader/host.html` 为本项目自维护文件。以后如需升级官方阅读器产物，执行 `node scripts/sync-reader.mjs [commitSha]`（需能访问 S3；脚本会自动保留自维护的 `host.html`，升级后建议复测批注回调签名）。

### 三栏阅读与论文问答

- 宽屏默认打开目录，无内嵌书签时显示页面预览。中间是原文与中文批注工具，右侧是「论文问答」。左右栏可拖宽或折叠，窄窗口优先显示正文。选中文字后点「引用到对话」会把原文和页码填入草稿，确认后再发送。回答中识别到的页码可点击跳转。
- 点击加号、粘贴或拖入 PNG、JPEG、WebP、PDF、DOCX 或 UTF-8 文本（TXT、MD、CSV、JSON、PY）。最多 5 个文件，每个 10 MB。图片通过本机 Tesseract 提取简体中文与英文文字，需安装 tesseract 和 chi_sim、eng 语言包。扫描版 PDF 请先提取文字。
- 点击麦克风开始录音，再点停止，转写后可修改并发送。最长 120 秒。两端需在 PATH 安装 ffmpeg 和 whisper-cli，使用本地 Whisper 多语言模型。默认模型为用户主目录下的 `.cache/paperthread/ggml-base.bin`，也可用 `PT_WHISPER_MODEL` 指向本地模型文件。本次 Mac 使用 [whisper.cpp 的 base 量化模型](https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q5_1.bin)。这些外部程序和模型不随安装包分发。
- 发送时 `POST /api/chat/{id}` 将论文题名、摘要、正文前 16 万字符、当前附件各前 2 万字符及最近 10 条消息交给 DeepSeek Flash。录音由 `POST /api/dictate` 在本机转写。对话按论文保存，支持停止、重新提问、复制回答、导出和清空。Enter 发送，Shift+Enter 换行。

### 单篇论文操作

- 上传成功自动保存原件并加入我的文献。联网时，后台解析结束后将正文或摘要、题名和参考书目摘要发给 DeepSeek Flash 生成贡献。离线上传可稍后手动分析。使用环境变量或 .env 中的 `DEEPSEEK_API_KEY`，源码版也可读取上一级已有配置。贡献按任务保存，可重新分析，证据原句与页码从解析结果取回。
- 在详情页可加入或移出我的文献、复制引用、补传本地原文。上传成功后自动入库。文献库右上角切换「图标视图」和「列表」，初次使用默认图标，后续记住选择。点击有首页预览的封面进入阅读，点击题名查看详情。
- `GET /api/pdf/{id}/preview` 仅从本地原件或已有全文缓存提取第一页，生成长边 384 像素的缩略图。浏览缩略图不会下载全文或计为阅读。缺少可预览原文时显示题名、作者等题录信息。
- 两种视图共用分组、筛选、排序和选择。拖入分组可保留原有分组，右键可置顶、修改备注或移动。选中多篇可批量管理、导出 RIS 题录或移出我的文献。移出保留阅读历史和批注。历史按日期分组，支持勾选删除和一键清除，不影响文献库。
- 论文贡献下方并排展示参考文献和施引文献，每栏最多 10 条。联网任务按 OpenAlex ID 或 DOI 查询施引文献，离线任务可手动联网查询。图谱只展示中心论文指向其全部参考文献，可点击节点查看原句、用途和切换中心。

## 单独启动网页版

使用 Python 3.13、Node.js 和支持 WebGL 2 的浏览器。在仓库根目录启动两个终端。

```sh
# 终端一，首次运行先创建环境并安装依赖
uv venv --python 3.13
uv pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.api:app --port 8196
```

```sh
# 终端二
npm ci
npm run dev -- --port 5186
```

打开 http://localhost:5186 。Vite 将 /api 转发到后端。生产构建执行 `npm run build`，部署 dist 时同样需要反向代理 /api。接口文档位于 http://127.0.0.1:8196/docs 。运行 `.venv/bin/python -m pytest -q` 使用隔离数据库和模拟响应。

## 数据服务

启动后端前按需导出以下环境变量。默认单进程本地运行，无需密钥即可上传，关闭联网后仅解析本地 PDF。未实现用户鉴权，服务仅供本地使用。

- `DATABASE_URL` 可设为 `mysql+pymysql://USER:PASSWORD@127.0.0.1:3306/paperthread?charset=utf8mb4`。使用已有数据库，自动创建 pt_records 表，按 kind 和 id 保存任务、解析块、书目、引用语境、来源等级、卡片、报告、图谱和缓存。未配置时使用 paperthread.sqlite。原样本表和 public/papers.json 不会被修改。
- `NEO4J_URI`、`NEO4J_USER`、`NEO4J_PASSWORD` 启用 NetworkX 到 Neo4j 的同步。PTNode 按 job 和 id 隔离，layer 区分三层。引用、撰写、主题、合作、共现关系按任务合并，合作及共现用固定方向只存一次。同步失败仍可读取本次图谱。
- `S2_KEY` 和 `OPENALEX_KEY` 可配置检索凭据。联网时向 arXiv、Semantic Scholar、OpenAlex 和 Crossref 发送检索词或标识符。OpenAlex 未配 `OPENALEX_KEY` 时使用出口 IP 共享每日免费额度；若配额耗尽或持续 429，会自动熔断跳过该源并继续用 arXiv/Crossref 查找，不再逐条空等超时。Crossref 默认带 polite pool `mailto`（可用 `CROSSREF_MAILTO` 环境变量改成自己的邮箱）。各数据源按域名间隔并发请求，避免单域名锁内串行等待导致超时。手动附加链接只保存，不请求。仅下载允许列表中的 HTTPS 开放 PDF，不追踪跳转。付费或受限来源请手动上传有权使用的文件。
- 默认用原句摘录和相邻引用定位贡献。配置 `LLM_URL`（完整 Chat Completions 地址）、`LLM_MODEL` 和 `LLM_KEY` 后，联网分析会把最多 5 条目标摘录和 8 张参考卡片（含引用上下文）交给模型比较，不发送整篇或其他文献。模型失败保留原句。
- `DEEPSEEK_API_KEY` 可写在环境变量或仓库根目录的 `.env`（已被 Git 忽略）中，可选 `DEEPSEEK_MODEL`（默认 `deepseek-chat`）和 `DEEPSEEK_URL`（默认 `https://api.deepseek.com/chat/completions`）。联网分析时，对缺少 DOI/arXiv 的 PDF 原文书目（最多 150 条，每批 20 条、并发 4 批）批量清洗题名、作者和年份，结果缓存 7 天。为避免外部源限流拖慢整体分析，各阶段设有默认硬时间预算（根论文匹配 6s、清洗与 arXiv 批量预取各 10s、书目补全池 12s、重点全文 6s），到点即带已获取结果生成卡片与图谱，可用 `PT_ROOT_BUDGET`、`PT_CLEAN_BUDGET`、`PT_ARXIV_BATCH_BUDGET`、`PT_RESOLVE_BUDGET`、`PT_DEEP_BUDGET` 环境变量调整。清洗字段须能在原文核实才采纳，外部题录仍由 OpenAlex、Crossref、arXiv 核验；模型请求失败时沿用本地解析字段。

## API 与统计范围

1. `POST /api/jobs` 使用 multipart，传 file（文字 PDF，≤25 MB、≤300 页）或 query，另可传 links（空白分隔）、online（默认 true）和 k（1–8，默认 6）。返回 202 和 id。例如 `curl -F query=1706.03762 http://127.0.0.1:8196/api/jobs`。
2. `GET /api/jobs/{id}` 返回 queued、running、done、partial 或 failed 和 message。单工作进程异步队列最多等待 8 个任务，重启后中断任务标记失败。分域限速。429 和部分 5xx 按域名退避，读取秒数形式的 Retry-After，单次请求最多重试一次，成功响应缓存一天。部分完成后可通过 API 调用 POST /api/jobs/{id}/retry，沿用已有书目、摘要和全文，保留原报告。
3. done 或 partial 后读取 `GET /api/jobs/{id}/report`（含 markdown 和 errors）、`/api/jobs/{id}/parsed`（解析结果）及 `/api/jobs/{id}/graph`（kgstrata 数据）。全文可核对表示已解析并提供页码，摘要推断和低置信度书目单独标记。未找到直接证据的字段留空。
4. 以连续、从 1 起的 PDF 编号书目或至少 5 条均有年份的无编号原文书目为统计范围，外部未匹配候选保留在 parsed.root.unmatched_candidates。按稳定 ID 对齐，缺少标识时检索最多 5 个候选，核验题名、作者和年份。存在冲突时保留原文条目。双栏、扫描件、无编号文献或版本年份差异会影响抽取，请核对原始书目。缺少关键词时使用标题词。优先识别依赖和比较措辞、方法和实验章节及反复引用，再参考被引数和相似度，仅为重点参考尝试获取全文。图中被引数只统计当前任务内部关系。

## 三层知识图谱

Vue 3、[kgstrata](https://github.com/iiwish/kgstrata) 和 Three.js 共用同一画布。样本入口读取 public/papers.json，无需启动数据库。数据来自本地 PaperThread 的 OpenAlex 样本，保留论文和作者 ID。更新快照时，可对已启动的同结构数据库执行 `python3 scripts/export.py -u 用户名 -p`，其他 MySQL 客户端连接选项可一并传入。

Windows 桌面端默认将 WebGL 交给 SwiftShader 软件渲染、普通界面交给 CPU 合成（`disable-gpu-compositing`）并将画布像素比封顶为 1，既规避部分 AMD 核显驱动（`amdkmdag.sys`）在 3D 图谱下触发 LiveKernelEvent 141 导致全屏黑屏、壁纸/覆盖层软件连带退出的问题，又避免单独使用 SwiftShader 时界面呈现深灰块的问题；画布在静置时不重复绘制。显卡驱动正常、希望改用硬件 WebGL 的用户，可在启动前设置环境变量 `PT_HARDWARE_GL=1`。若安装后窗口纯白/纯深灰但标题正常，请检查安装目录是否缺少 `d3dcompiler_47.dll`、`vulkan-1.dll` 或 `resources/service/_internal` 下的 MSVC 运行库 DLL：360 安全卫士实时防护会在后台隔离这些文件（即使关闭 360 主界面，其主动防御服务仍在运行），需将整个安装目录 `Programs\paperthread` 加入 360 信任区后再运行安装包。

- 输入标题、OpenAlex 论文 ID、关键词或作者，选择搜索结果更换中心。点击图中节点查看详情，选中论文可继续以它为中心探索。
- 上层展示关键词共现，中层展示论文引用，下层展示作者合作。跨层表示主题和署名。论文层只显示中心论文及当前数据中全部去重参考文献，箭头从中心论文指向参考文献。
- 演示库覆盖 9,600 篇论文及 144,643 条样本内引用。关键词和作者按共用篇数选取前 18 和 22 个，点击详情可补显节点。共现与合作仅统计画布内论文。

## 项目目标

- 减少阅读和初步整理学术论文所需的重复劳动。
- 从论文中提取摘要、研究方法、核心贡献和实验结论等信息。
- 建立文献引用关系，并探索关键词共现、作者合作等知识脉络。
- 通过可视化图谱辅助用户了解研究主题及其关联。

## 需求范围

- **论文上传与解析**：上传 PDF，提取全文和结构化信息。
- **智能阅读辅助**：生成长文摘要，整理核心贡献、研究方法与实验结论。
- **参考文献处理**：识别参考文献元数据，建立论文间的引用关系。
- **知识图谱**：组织引用网络、关键词共现网络和作者合作网络。
- **可视化浏览**：交互式查看文献关系与主题脉络。
- **文献检索**：按标题、作者、关键词和摘要等条件查找文献。
- **个人文献库**：注册登录并管理个人收藏或上传的论文。

以上为需求规划，不代表这些功能均已实现。

## 技术方案

| 部分 | 需求约束 / 计划选型 |
| --- | --- |
| 前端 | Vue 3，ECharts 绘制检索年份分布，kgstrata 和 Three.js 绘制三层图谱 |
| 后端 | Python + FastAPI |
| PDF 解析 | PyMuPDF |
| 桌面端 | Electron |
| 关系型数据 | SQLite，按需配置 MySQL |
| 图数据 | NetworkX，按需同步 Neo4j |
| 大模型 | Qwen、ChatGLM 等可用 API 服务 |
| 文献元数据 | arXiv、Semantic Scholar、OpenAlex 等公开数据源 |

界面复用 Fluent 设计变量、Radix Colors、Reka UI、Lucide、Floating UI、Motion for Vue、Number Flow 和 Vue Sonner。检索页书本插图改编自 [Inspira UI 的 Book 组件](https://github.com/unovue/inspira-ui/tree/main/app/components/inspira/ui/book)，版权声明随 `public/InspiraUI-LICENSE.txt` 分发。

## 目标用户

- 需要快速了解研究领域进展的科研工作者。
- 整理文献、准备开题或撰写综述的研究生。
- 希望借助可视化方式浏览论文引用与主题联系的读者。

## 数据与使用原则

- 文献元数据来自 arXiv、Semantic Scholar、OpenAlex 等公开来源。
- 请确保上传和处理的论文文件具有合法使用权限。
- 大模型处理可能会将文本发送至配置的 API 服务；接入前应说明数据处理方式，并妥善管理 API 密钥与调用成本。

## 项目文档

项目规划要求逐步完善以下材料：

- 需求分析规格说明书
- 系统设计说明书
- 数据库设计说明书
- API 接口文档
- 用户使用手册
- 系统部署文档

## 开发状态

项目处于实训协作开发阶段。功能完成情况、部署方式和使用说明将在实现后持续更新。

## 小组信息

- 小组成员：牛德良（组长）、张益维
- 指导老师：樊银亭
- 专业方向：软件工程

## 许可证

尚未指定许可证。未经仓库维护者另行授权，请勿将本项目代码视为已授予开源许可。
