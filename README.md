# 海外报告助手（llmchat）

本地化 LLM 应用，面向知识库问答、共享财务问答和报告生成，包含后端服务与 Vue 3 前端。

主要能力：

- FastAPI 主服务，提供 SSE 流式问答、文件、报告、任务和用户接口
- 知识库问答 `KbAgent`：多轮会话、历史摘要、关键词检索、父子 chunk 召回
- 文件上传、解析、Wiki 提取、父子切片、向量化
- PDF 直接转换为保留页面布局的语义 HTML，支持文字、表格、图片提取和跨页自然段衔接
- 报告模板管理、报告生成、思考模式切换和 DOCX 下载
- Milvus 向量检索与 Reranker 重排
- 海外报告助手 Web 前端：登录、问答、知识管理、报告管理、任务管理、用户管理

## 快速启动

### 依赖

- Python 3.11+
- PostgreSQL 或 Kingbase
- Redis
- Milvus
- Embedding、Reranker、LLM/VLM 服务
- Pandoc（项目已提供 `script/pandoc`，Windows/Linux 路径由 `run_app.py` 设置）
- 文件解析依赖 PyMuPDF（`fitz`）、`python-docx`、`pdf2docx` 等 Python 库；PDF 转 HTML 使用 PyMuPDF 直接解析
- Node.js 20.19+ 或 22.12+（前端）

### 配置

配置文件位于 `config/`：

- `config.oversea.yaml`：正式环境配置
- `config.oversea.dev.yaml`：海外开发环境配置（默认端口 `21000`）
- `config.audit.dev.yaml`：审计局开发环境配置
- `config.gx.dev.yaml`：GX / 共享财务开发环境配置（默认端口 `20000`）
- `config.example.yaml`：脱敏配置模板

配置包含数据库、Redis、Milvus 和模型服务凭据，请勿提交真实密钥。

### 启动后端

```bash
python run_app.py --config ./config/config.gx.dev.yaml --workers 1
```

通过环境变量指定配置：

```powershell
$env:CONFIG_PATH = ".\config\config.gx.dev.yaml"
python run_app.py
```

开发调试：

```bash
python run_app.py --config ./config/config.gx.dev.yaml --workers 1 --debug
```

覆盖应用端口：

```bash
python run_app.py --config ./config/config.gx.dev.yaml --port 20000
```

### 独立任务进程

`app/task` 负责独立任务进程的启动、调度和全局限流，通过任务执行层调用 `app/agent` 内的业务 Agent，完成文件同步和报告生成，复用现有服务与基础组件，不回调 FastAPI。一条命令同时启动两类任务进程：

目录按职责分类，根目录仅保留启动入口：

```text
app/task/
├─ core/
│  ├─ launcher.py         参数解析与子进程管理
│  ├─ worker.py           队列消费、全局限流与任务执行
│  └─ runtime.py          配置、数据库和运行资源初始化
└─ handler/
   ├─ sync_file.py        SyncFileTask：任务参数读取及同步进度日志适配
   └─ report.py           ReportTask：报告任务的生成、保存及导出编排
```

业务 Agent 统一放在 `app/agent`，由服务和任务执行层引用：

```text
app/agent/
├─ qa/
│  ├─ kb.py               KbAgent：知识库问答
│  └─ db.py               DbAgent：数据库问答
├─ file.py                SyncFileAgent：文件解析、提取和同步
└─ report.py              ReportAgent：报告生成
```

Agent 统一在构造函数中接收业务输入和运行配置。图节点与条件路由只接收各自的 state，不通过 `partial` 传递额外配置；Agent 内的辅助函数也统一使用成员方法。执行时调用无参的 `KbAgent.chat()`、`DbAgent.chat()`、`ReportAgent.generate()` 或 `SyncFileAgent.run()`。

`SyncFileAgent` 是独立业务 Agent。模型、文件范围、切片和向量集合等参数保存在实例属性中，`SyncFileState` 只传递文件内容、提取结果、切片及最终结果等节点数据。图按校验 → 解析 → Wiki → 正文 → 图片 → 表格 → 切片 → 事务写库 → 向量同步 → 完成执行。创建 Agent 时传入业务参数，通过 `run()` 执行；图不读取任务记录，也不管理队列、任务状态或任务日志。任务执行层 `SyncFileTask` 负责读取任务参数、创建 Agent 并通过进度回调写日志；队列消费、状态更新和并发限制由 Worker 负责。API 可直接使用该 Agent。底层格式转换和数据库、向量库访问继续使用现有基础组件；构造参数 `vector=""` 可跳过向量节点，`type_` 控制提取类型。

```bash
python run_task.py --config ./config/config.gx.dev.yaml
```

默认文件同步、报告生成的全局上限均为 1，各启动一个执行进程。分别设置上限时，启动入口自动拉起对应数量的进程：

```bash
python run_task.py --config ./config/config.gx.dev.yaml --sync-concurrency 2 --report-concurrency 1
```

可选 `--type file.sync` 或 `--type report.generate` 仅启动某一类。

应用和任务分别通过根目录的 `run_app.py`、`run_task.py` 启动，任务调度代码位于 `app/task`。

- 一个启动入口统一管理两类执行进程；`--concurrency N` 设置两类的默认上限，`--sync-concurrency`、`--report-concurrency` 可分别覆盖。上例自动启动 2 个同步进程和 1 个报告进程，多个启动入口仍共享数据库中的全局上限。
- 两类任务使用不同 Redis 队列：`<redis.name>:file.sync`、`<redis.name>:report.generate`，达到同步上限不会阻塞报告任务。`--queue` 可覆盖队列前缀，必须与生产端一致。
- Redis 消息沿用任务记录的字段名，用户和创建时间分别为 `created_by`、`created_at`，与数据库保持一致。
- 各类型共享数据库 `task_concurrency` 表中的上限和占用数，事务加锁申请/释放名额；多个任务进程使用同一数据库时，全局合计不会突破上限。启动时自动创建此表。
- 同类进程应使用相同的 `--concurrency`；仅当该类型没有在途任务时，允许通过启动参数更新共享上限。
- 任务状态写入 `task`，开始、完成、失败和业务阶段日志写入 `task_log`；单个任务失败不会终止消费。
- Redis 连接异常后等待 `--retry-delay` 秒重试；`--poll-timeout` 控制阻塞取任务的超时，默认 5 秒。
- Ctrl+C / SIGTERM 统一停止获取新任务，等待全部在途任务完成后退出；再次发送退出信号会强制终止子进程。任一子进程启动失败或意外退出时，入口停止其他子进程并以失败状态退出。

主服务不再自动启动旧 Worker，`/task/run` 改为提交到队列。部署更新时需重启主服务并停止旧 Worker；旧公共队列内的待执行任务可在任务页面重新入队，转入类型队列。

全局名额不依赖自动过期，避免长任务被误判过期后突破并发上限。若任务进程被强制终止，`running` 状态和名额会保留；确认该类型的执行进程全部停止后，再将中断任务置为失败并重置 `task_concurrency.active`，随后重启并重新入队。正常成功或失败会自动释放名额。

### 启动前端

```bash
cd web
npm install
npm run dev
```

默认访问 `http://127.0.0.1:5174`。

当前联调环境远程访问地址为 `http://39.96.81.29:5174`（本地 Vite 监听 `5174`，隧道映射同一端口）。

前端接口地址由 `web/src/api/http.js` 的 `API_BASE` 控制，默认：

```text
http://39.96.81.29:21000
```

可通过环境变量覆盖：

```bash
# web/.env.local
VITE_API_BASE=http://127.0.0.1:20000
```

Vite 开发代理 `/api` 也指向同一后端，可在 `web/vite.config.js` 中调整。

生产构建：

```bash
cd web
npm run build
```

### 当前端口

| 服务 | 配置 | 端口 |
| --- | --- | --- |
| 主服务（GX / 共享财务） | `config.gx.dev.yaml` | `20000` |
| 主服务（海外） | `config.oversea.dev.yaml` | `21000` |
| 前端开发服务 | `web/vite.config.js` | `5174` |

实际端口以配置文件为准。

## 主要接口

除登录和文件下载等公开路由外，业务接口需要在请求头携带：

```text
Authorization: Bearer <token>
```

| 模块 | 接口 | 说明 |
| --- | --- | --- |
| Auth | `POST /auth/login` | 登录并获取 Token |
| Auth | `POST /auth/logout` | 退出登录 |
| Chat | `POST /chat/chat` | SSE 问答；`kb`、`db` 可分别或同时启用 |
| Chat | `GET /chat/session/id` | 创建会话 ID |
| Chat | `GET /chat/session/list` | 查询会话（含 `session_summary`） |
| Chat | `GET /chat/log`、`GET /chat/log/list` | 查询聊天日志 |
| File | `POST /file` | 上传文件 |
| File | `GET /file/list` | 文件列表 |
| File | `POST /file/parse` | 解析文件 |
| File | `POST /file/sync` | 生成切片并同步向量 |
| File | `GET /file/download?file_id=` | 下载原始文件（带扩展名） |
| File | `GET /file/{file_id}/table/{name}` | 读取表格 HTML |
| File | `GET /file/{file_id}/media/{name}` | 读取图片等媒体 |
| Report | `GET /report/list`、`GET /report` | 报告列表 / 详情 |
| Report | `POST /report`、`PUT /report`、`DELETE /report` | 新建、更新、删除报告 |
| Report | `GET /report/download?report_id=` | 下载报告 DOCX |
| Report | `/report/template`、`/report/template/upload` | 模板查询、新建、上传 |
| Task | `/task`、`/task/log` | 任务及任务日志 |
| User | `/user` | 用户管理 |

`POST /chat/chat` 常用参数：

| 参数 | 说明 |
| --- | --- |
| `content` | 用户问题 |
| `session_id` | 会话 ID；为空或新 ID 时自动建会话 |
| `model` | 模型名称，需在配置中存在 |
| `kb` | 是否启用知识库问答 |
| `db` | 是否启用数据库问答 |
| `thinking` | 是否开启思考模式（Qwen 系列通过 `enable_thinking` 透传） |
| `context` | 是否加载历史并生成上下文摘要，默认 `true` |
| `wiki_score` | Wiki 向量检索阈值 |
| `chunk_score` | 正文 chunk 向量检索阈值 |

## 文件与知识库

### 上传、解析与同步

文件保存到：

```text
public/files/{file_id}/
```

上传使用 `POST /file`（multipart/form-data），常用字段：

- `file`：文件内容
- `name`：文件名称
- `type`：业务类型，知识库通常为 `kb`
- `remark`：备注
- `vector`：Milvus collection 名称，必须与配置一致

上传后需调用 `/file/parse` 和 `/file/sync`：

- `/file/parse`：转换为 HTML 和 Markdown，生成图片、表格等中间产物；
- `/file/sync`：提取 Wiki，按文本生成父子切片，并写入关系库和 Milvus。

`POST /file/sync` 的 `type_` 可指定提取类型，支持字符串或数组：

```json
{
  "data": {"file_id": 1001, "split_size": 300, "overlap": 30},
  "type_": ["file.wiki", "file.text", "file.table"]
}
```

省略或传空时提取全部类型：`file.wiki`、`file.text`、`file.image`、`file.table`。

### PDF 转 HTML 与 Markdown

生产入口为 `app/shared/file/parser.py` 的 `convert_pdf_to_html`，通用入口 `convert_file_to_html` 的 PDF 分支使用同一实现：

- 通过 PyMuPDF 直接解析 PDF，保留每页尺寸及文本、表格、图片的位置；
- 文字保留为 HTML 文本，识别到的表格输出为原生 `<table>`，图片保存到输出 HTML 同目录的 `media/`；
- 识别到的矢量图形以 PNG 保存，输出默认不包含 SVG；
- 保留 `vlm` 图片描述及 `image_base_url` 参数；
- Markdown 转换根据缩进、行距、字号和段落编号恢复自然段，仅对分页处疑似被截断的末段与首段进行衔接；
- HTML 保留页码用于页面展示，Markdown 过滤识别出的页脚页码；中文续行不额外插入空格，英文续行保留词间空格。

转换示例（在项目根目录执行，HTML、Markdown 共用相对媒体路径）：

```python
from pathlib import Path
from app.shared.file.parser import convert_html_to_markdown_list, convert_pdf_to_html

output = Path("dev/pdf2html_output/parser_test")
html = convert_pdf_to_html("public/files/0/0.pdf", save_path=output / "0.html")
paragraphs = convert_html_to_markdown_list(html)
(output / "0-merged.md").write_text("\n\n".join(paragraphs), encoding="utf-8")
```

PDF 通常不包含明确的自然段标记，段落恢复和跨页衔接依据版面规则判断；复杂排版仍需人工核对。扫描型 PDF 的正文识别需结合 OCR 或 VLM。

### 文档解析开发原型

`dev/parse_file_graph.py` 提供 `ParseFileGraph`，当前作为独立开发原型，尚未替换生产文件同步 Graph：

```text
read → prepare → parse → wiki → text → image → table
```

- `prepare`：解析前创建文档同目录的 `media/`、`table/`；`parse` 调用共享文件解析器生成 HTML。
- `wiki`：按完整段落累积窗口，达到 `WIKI_WINDOW_SIZE = 20000` 字符后提取，末尾不足窗口的内容仍处理；上次 Wiki 作为下次背景，每轮更新 `state.wiki`。
- `text`：大块按完整段落累积至 `text_big_size`，不截断段落；小块按 `text_small_size` 固定长度切分，相邻小块重叠 30 字符。默认大块 3000、小块 300。
- `image` / `table`：分别以单个图片或表格所在的 HTML 块为中心，向前、向后各按 `CHUNK_SIZE = 1000` 字符累积完整 HTML 块，逐个提炼名称；字符数按 HTML 字符串计算，首尾不足时取可用内容。结果保存相对 `public/` 的路径及名称。

文本切片保存在 `state.text`，结构为：

```json
[{"text": "大块正文", "children": [{"text": "小块正文"}]}]
```

### 父子切片

`file_chunk` 使用 `id` / `pid` 表达父子关系：

- 父块：`pid = 0`，保存按 `chunk_size` 切分的完整段文本；
- 子块：`pid = 父块 id`，由父块按 `split_size` 和 `overlap` 继续切分。

默认值：

```text
chunk_size = 3000
split_size = 300
overlap    = 30
```

父子切片同时用于关系库和向量库：

- 父块、子块均写入 Milvus，便于同时命中和回溯；
- 图片、表格以语义名称写入；
- Wiki 以 `file.wiki` 单独写入并绑定 `file_id`。

检索命中子块时，通过 `pid` 回查父块，使用父块完整文本；同一父块只保留一次，避免重复上下文。

### 检索与引用

`KbAgent` 的检索流程：

1. `prepare`：结合当前 `session_id` 的历史消息提取问题主旨 `subject`，将“原问题 + 主旨”保存为 `state.query`；同时保留必答项、关键词等辅助信息；
2. `search`：直接用 `state.query` 生成检索向量，每次检索一页 Wiki（默认 20 条），再检索该页文件的文字、图片和表格片段；命中子块时回溯父块，同一父块去重；
3. `answer`：基于检索到的 `state.chunks` 流式回答；资料未覆盖的必答项明确说明，没有相关语料时返回固定提示。

流程：`question → prepare → search → answer`。

Graph 节点名、SSE 工具消息的 `name` / `tool_call_id`、对话记录中的工具名称统一使用 `prepare`、`search`、`answer`；引用消息统一标识为 `search`。

生产 `KbAgent` 当前只保留知识问答主流程，已删除数据问答路由、SQL 生成与执行、数据回答方法，以及相关提示词、状态字段和查询步数参数。文档内容中的统计问题仍按知识问答检索证据，知识库文件总数等元数据统计暂不提供实时查询。历史数据分支用例保存在 `dev/test_kb_data_query.py.bak`。

检索结果中的引用包含：

```json
{
  "file_id": "1001",
  "name": "制度文件.pdf",
  "url": "/file/download?file_id=1001",
  "chunk_ids": ["2001", "2002"]
}
```

前端将引用渲染为可点击的下载卡片；回答正文的“## 引用资料”也使用同名下载链接。

## 知识库问答

### 会话历史与摘要

- 历史只读取 `user` 和 `assistant` 两种角色，`tool`、`reference` 等中间记录不会进入模型上下文；
- 历史较长时先分块摘要，再合并为 `context_summary`；
- 结合历史理解指代、提取问题主旨，将“原问题 + 主旨”保存为 `state.query`，由检索节点直接使用；
- 最新摘要写回 `chat_session.summary`，会话列表可返回该字段。

### 回答与引用

- 回答正文不直接出现文件名，统一在末尾“## 引用资料”列出；
- 引用格式：

```markdown
1. [《文件名》](/file/download?file_id=1001)
```

- 前端渲染时补全 `API_BASE`，并替换为下载胶囊样式；
- 引用侧栏默认关闭，用户点击顶部引用数量按钮后展开。

## 报告管理

### 模板

- 支持模板列表、详情、新建、修改、删除和上传；
- 上传模板保存为 DOCX，创建报告时选择模板；
- 模板正文按 `##` 标题解析章节，跳过封面、目录、附件等非正文章节。

### 生成

报告生成入口在 `app/agent/report.py`（`ReportAgent`），流程：

```text
background → plan → research → write → validate → repair → assemble → docx
```

请求参数：

- `name`：报告名称
- `requirements`：内容要求
- `template_id`：模板 ID
- `llm`：生成模型
- `thinking`：是否开启思考模式
- `remark`：备注

生成结果保存为 Markdown 和 DOCX；DOCX 使用 `asset/report/reference.docx` 作为版式基准，并统一表格边框、列宽、表头重复和跨页控制。

前端“报告管理”包含“正文管理”和“模板管理”两个页签，支持创建报告、查看状态、下载 DOCX。

## Skill 资源

`public/skills` 中保留知识库问答、数据库问答和报告生成的提示词与资源文件，`app/shared/skill` 提供文件加载和资源管理。应用业务执行统一由 `app/agent` 负责。

## 目录结构

```text
app/api        FastAPI 路由
app/service    业务服务（chat / file / report / task / user）
app/shared     数据库、模型、文件、Skill 通用封装
app/state      配置与全局状态
app/store      关系表、Milvus collection、图数据库定义
dev            文档解析 Graph、PDF 转换原型及回归测试
public/skills  Skill 资源
config         配置文件
web            Vue 3 + Vite 前端
test           接口与问答测试脚本
doc            测试问题、报告和业务文档
run_app.py     应用服务启动入口
run_task.py    文件同步、报告生成任务启动入口
```

## 测试

知识库问答冒烟测试（多轮、引用、日志、摘要）：

```bash
python test/chat_gx.py
```

共享财务 30 题一致性测试（思考/非思考 × 3 次，共 180 次调用）：

```bash
python test/finance_qa_test.py
```

测试脚本会输出 Excel 报告和原始 JSONL；结果文件位于 `doc/共享东分/`。

软件开发组知识库问答测试（使用 `config/config.gx.dev.yaml`、`deepseek-flash`、`kb` 向量库）：

- 原始登记表包含 40 行，按问题文本去重后保留 30 道独立问题，每组保留首次测试结果；
- 去重结果中 28 道完成回答，2 道因未检索到证据标记为 `no_evidence`；
- 详细报告：`doc/共享东分/软件开发/软件开发组知识库知识问答测试报告_20261101.docx`；
- 去重后的问题明细：`doc/共享东分/软件开发/软件开发组知识库知识问答测试明细_20261101.xlsx`。

PDF 转换与跨页段落回归测试（无需启动服务或调用模型）：

```bash
python -m unittest discover -s dev -p "test_pdf2html.py" -v
```

覆盖语义 HTML 的文字、表格、图片及无 SVG 输出，以及跨页续段、自然段保留、新章节、首行缩进、空白页和普通 HTML 段落。另可运行 PDF 转 DOCX 回归：

```bash
python -m unittest discover -s dev -p "test_pdf_to_docx.py" -v
```

最近一次使用 `public/files/0/0.pdf`（15 页）验证时，Markdown 仅衔接 5 处跨页续段，保留章节与其他段落分隔。结果位于 `dev/pdf2html_output/parser_test/0.html`、`0-merged.md`，分页核对记录为同目录的 `paragraph-check.json`。

## 开发提示

- 向量参数直接使用 Milvus collection 名称，不做别名映射。
- 文件同步参数 `split_size` 必须大于 0，`overlap` 必须小于 `split_size`。
- 修改前端接口地址时，同时检查 `web/src/api/http.js` 和 `web/vite.config.js`。
- 报告生成使用 `thinking` 参数时，模型 family 需为 `qwen` 才会透传 `enable_thinking`。
- 任务接口依赖 Redis；任务状态和日志通过 `/task`、`/task/log` 查询。
- 项目变更记录见 `工作日志.md`。
- 不要将真实配置、模型密钥和生产数据库凭据复制到公开环境。
