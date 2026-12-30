# PaperThread｜学术论文辅助阅读与知识脉络梳理工具

启动后进入文献搜索。左侧为上传 PDF、文献搜索、知识图谱、我的阅读。「我的阅读」只显示本地阅读记录。未打开论文时从侧栏进入图谱会按需加载 public/papers.json 的 OpenAlex 样本。打开论文后进入的是本次分析图谱。

左上「上传 PDF」可分析文字版论文，页面顶部「检索设置」可关闭上传后的联网补全。阅读页显示题录、摘要、PDF 入口和参考文献，右上角「知识图谱」打开本次分析图谱。

## 安装与源码联动

在 [GitHub Releases](https://github.com/Mafh1024/PaperThread/releases) 下载对应系统的安装包。Windows 运行 EXE，Mac 打开 DMG 后将 PaperThread 拖入「应用程序」。安装版包含运行所需的组件。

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

## 两人协作

先读 [AGENTS.md](AGENTS.md) 和 [协作.md](协作.md)。如果本地仍在旧 master 分支且没有本地 main，先保存本地改动，再执行 `git fetch origin`、`git branch -m master main` 和 `git branch -u origin/main main`。

日常开始前在干净的 main 上执行 `git pull --ff-only origin main`。每次修改都在协作.md 追加记录，与对应文件一起提交。推送前先 `git pull --rebase origin main`，如有冲突保留双方内容并复测，最后 `git push origin main`。无需另建分支。

源码按职责组织。src 是界面，backend 是 Python 服务，desktop 是双端启动与打包，public 存样本，scripts 存数据脚本，tests 存测试。生成目录不提交。

## 检索与阅读

「文献搜索」默认自动识别 DOI、arXiv、OpenAlex W 编号、Semantic Scholar 40 位 ID 和 CorpusId:数字。完整长标题精确匹配后进入单篇，容易重名的短标题可选「单篇」。选择「主题」按关键词或问题查找。常见中文领域有英文检索词映射，其他查询使用原词。上传时显示浏览器发送进度，传输完成后显示服务端任务阶段。

- `GET /api/search?q=深度学习&topic=true` 并行检索四个平台的首批候选，合并去重后按 75% 相关性（标题匹配和来源排名）与 25% 对数被引量排序。未返回被引量的记录不加被引分。筛选数量仅代表本批，平台被引统计口径可能不同。
- `GET /api/paper/{id}` 可在排队和分析期间读取已有题录和书目，尚无题录时返回 409。通过 `GET /api/reading` 获取本地阅读记录。参考文献先显示 10 条，缺少稳定地址时跳转到 Google Scholar 题名检索。右上角打开以当前论文为中心的三层图谱。
- `GET /api/pdf/{id}` 下载取得的开放全文，缓存于 .pdf-cache。用户上传的原始文件仅在本次页面中通过浏览器临时地址下载。没有可用全文时仅展示已有来源。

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
2. `GET /api/jobs/{id}` 返回 queued、running、done、partial 或 failed 和 message。单工作进程异步队列最多等待 8 个任务，重启后中断任务标记失败。分域限速。429 和部分 5xx 按域名退避，读取秒数形式的 Retry-After，单次请求最多重试一次，成功响应缓存一天。部分完成后可点「重新获取缺失资料」调用 POST /api/jobs/{id}/retry，沿用已有书目、摘要和全文，保留原报告。
3. done 或 partial 后读取 `GET /api/jobs/{id}/report`（含 markdown 和 errors）、`/api/jobs/{id}/parsed`（解析结果）及 `/api/jobs/{id}/graph`（kgstrata 数据）。全文可核对表示已解析并提供页码，摘要推断和低置信度书目单独标记。未找到直接证据的字段留空。
4. 以连续、从 1 起的 PDF 编号书目或至少 5 条均有年份的无编号原文书目为统计范围，外部未匹配候选保留在 parsed.root.unmatched_candidates。按稳定 ID 对齐，缺少标识时检索最多 5 个候选，核验题名、作者和年份。存在冲突时保留原文条目。双栏、扫描件、无编号文献或版本年份差异会影响抽取，请核对原始书目。缺少关键词时使用标题词。优先识别依赖和比较措辞、方法和实验章节及反复引用，再参考被引数和相似度，仅为重点参考尝试获取全文。图中被引数只统计当前任务内部关系。

## 三层知识图谱

Vue 3、[kgstrata](https://github.com/iiwish/kgstrata) 和 Three.js 共用同一画布。样本入口读取 public/papers.json，无需启动数据库。数据来自本地 PaperThread 的 OpenAlex 样本，保留论文和作者 ID。更新快照时，可对已启动的同结构数据库执行 `python3 scripts/export.py -u 用户名 -p`，其他 MySQL 客户端连接选项可一并传入。

Windows 桌面端默认将 WebGL 交给 SwiftShader 软件渲染并将画布像素比封顶为 1（UI 合成不变），规避部分 AMD 核显驱动（`amdkmdag.sys`）在 3D 图谱下触发 LiveKernelEvent 141 导致全屏黑屏、壁纸/覆盖层软件连带退出的问题；画布在静置时不重复绘制。显卡驱动正常、希望改用硬件 WebGL 的用户，可在启动前设置环境变量 `PT_HARDWARE_GL=1`。

- 输入标题、OpenAlex 论文 ID、关键词或作者，选择搜索结果更换中心。点击图中节点查看详情，选中论文可继续以它为中心探索。
- 上层展示关键词共现，中层展示论文引用，下层展示作者合作。跨层表示主题和署名。右侧“引用 →”表示当前论文引用该行论文，“被引 ←”表示该行论文引用当前论文。
- 演示库统计覆盖样本内全部 9,600 篇论文及 144,643 条引用。画布最多展示 9 篇，优先取 3 篇参考文献，再取施引论文和剩余参考文献，各组按样本内被引数排序。关键词和作者优先覆盖各篇论文，再按共用篇数补足至 12 和 16 个，点击详情可补显节点。共现与合作仅统计画布内论文。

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
| 前端 | Vue 3，三层图谱使用 kgstrata 和 Three.js |
| 后端 | Python + FastAPI |
| PDF 解析 | PyMuPDF |
| 桌面端 | Electron |
| 关系型数据 | SQLite，按需配置 MySQL |
| 图数据 | NetworkX，按需同步 Neo4j |
| 大模型 | Qwen、ChatGLM 等可用 API 服务 |
| 文献元数据 | arXiv、Semantic Scholar、OpenAlex 等公开数据源 |

框架和服务的最终选择以仓库后续配置及代码为准。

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
