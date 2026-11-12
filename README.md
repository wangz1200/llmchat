# 成果报告AI助手（llmchat）

本地化 LLM 应用，提供知识库问答、数据问答和报告生成，包含后端服务与 Vue 3 前端。

主要能力：

- FastAPI 主服务，提供 SSE 流式问答、文件、报告、任务和用户接口
- 基于 LangGraph 的 `KbAgent`、`DbAgent`、`SyncFileAgent` 和 `ReportAgent`
- 知识库问答：多轮会话、意图分析、Wiki 召回、正文检索、父块回溯和资料筛选
- 数据问答支持多轮追问、按数据库方言生成只读 SQL 和分页查询
- 文件上传、解析、Wiki 提取、父子切片和向量同步；同步前可选择模型及处理参数
- 独立 Redis 任务服务，并行处理文件同步与报告生成，按任务类型实施跨进程全局限流
- PDF 直接转换为保留页面布局的语义 HTML，支持文字、表格、图片提取和跨页自然段衔接
- 报告模板管理、报告生成、思考模式切换和 DOCX 下载
- Milvus 向量检索，支持分别设置 Wiki 和正文检索阈值
- Vue 3 Web 前端：真实登录、问答、知识管理、报告管理、任务管理、用户管理

## 快速启动

### 依赖

- Python 3.11+
- PostgreSQL 或 Kingbase
- Redis
- Milvus
- Embedding、Reranker、LLM/VLM 服务
- Pandoc（项目已提供 `script/pandoc`，应用及任务启动入口按 Windows/Linux 设置路径）
- 文件解析与报告处理依赖 PyMuPDF（`fitz`）、`python-docx` 等 Python 库；PDF 转 HTML 使用 PyMuPDF 直接解析
- Node.js 20.19+ 或 22.12+（前端）

### 配置

配置文件位于 `config/`：

- `config.oversea.dev.yaml`：海外开发环境配置（默认端口 `21000`）
- `config.audit.dev.yaml`：审计局开发环境配置
- `config.gx.dev.yaml`：GX / 共享财务开发环境配置（默认端口 `20000`）

配置包含数据库、Redis、Milvus 和模型服务凭据，请勿提交真实密钥。

启动时请显式指定实际存在的配置文件。模型参数使用 `lm` 下的 `name` 别名；`type: llm` 用于内容提取，`type: vlm` 用于图片识别。海外开发配置已包含 `deepseek-flash-vlm`。修改模型配置后，需要重启应用和任务服务；知识管理的模型选项从运行中的服务读取。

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

`SyncFileAgent` 是独立业务 Agent。模型、文件范围、切片和向量集合等参数保存在实例属性中，`SyncFileState` 只传递文件内容、提取结果、切片及最终结果等节点数据。图按校验 → 解析 → Wiki → 正文 → 图片 → 表格 → 切片 → 事务写库 → 向量同步 → 完成执行。`SyncFileTask` 读取任务参数并创建 Agent；Worker 负责队列消费、最终状态和并发限制。API 也可直接使用该 Agent。底层格式转换和数据库、向量库访问复用现有基础组件；直接构造 Agent 时，`vector=""` 可跳过向量节点，`type_` 控制提取类型。

同步和报告 Agent 的节点通过 `TaskProgress` 记录开始、完成及失败，并在同一事务内追加 `task_log`、更新 `task.status` 和 `task.remark`。`task_id=0` 时不写任务日志和状态。提取异常向上传递，任务标记为 `error`；Wiki 提取失败不会继续写库并误报成功。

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

前端接口地址由 `web/.env` 的 `VITE_API_BASE` 配置，默认值如下。

```text
http://127.0.0.1:21000
```

可通过环境变量覆盖：

```bash
# web/.env.local
VITE_API_BASE=http://127.0.0.1:20000
```

Vite 开发代理使用 `VITE_API_BASE` 中的完整后台地址。设为 `/api` 时，开发请求通过 Vite 转发到环境变量 `API_PROXY_TARGET` 指定的后台。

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
| Chat | `POST /chat/chat` | SSE 问答，按 `kb` 和 `db` 选择问答模式 |
| Chat | `GET /chat/session/id` | 创建会话 ID |
| Chat | `GET /chat/session/list` | 查询会话（含 `session_summary`） |
| Chat | `GET /chat/log`、`GET /chat/log/list` | 查询聊天日志 |
| Model | `GET /model/list` | 返回当前可用模型的配置别名 `name`、模型标识 `model`、类型 `type` 和 `family` |
| File | `POST /file` | 上传文件 |
| File | `GET /file/list` | 文件列表 |
| File | `GET /file/chunk?file_id=` | 查询文件片段，支持按类型和父块筛选 |
| File | `POST /file/parse` | 解析文件 |
| File | `POST /file/sync` | 直接解析、提取并同步文件；后台任务使用 `POST /task` |
| File | `GET /file/sync/options` | 当前配置的内容模型、图片模型及知识库集合 |
| File | `GET /file/download?file_id=` | 下载原始文件（带扩展名） |
| File | `GET /file/{file_id}/table/{name}` | 读取表格 HTML |
| File | `GET /file/{file_id}/media/{name}` | 读取图片等媒体 |
| Report | `GET /report/list`、`GET /report` | 报告列表 / 详情 |
| Report | `POST /report`、`PUT /report`、`DELETE /report` | 新建、更新、删除报告 |
| Report | `GET /report/download?report_id=` | 下载报告 DOCX |
| Report | `/report/template`、`/report/template/upload` | 模板查询、新建、上传 |
| Task | `POST /task`、`GET /task/list` | 创建并入队任务、分页查询任务 |
| Task | `POST /task/run`、`POST /task/reset` | 重新入队、重置任务 |
| Task | `GET /task/log?task_id=` | 查询任务阶段日志 |
| User | `/user`、`GET /user/list` | 用户查询、新建、更新、删除与密码重置 |

`POST /chat/chat` 常用参数：

| 参数 | 说明 |
| --- | --- |
| `content` | 用户问题 |
| `session_id` | 会话 ID；为空或新 ID 时自动建会话 |
| `model` | 模型配置别名，可从 `GET /model/list` 获取 |
| `kb` | 默认 `true`，启用时进入知识库问答 |
| `db` | 设置 `kb: false` 并传入数据源 ID 进入数据问答，仅限管理员。两项都关闭时进入普通对话 |
| `thinking` | 是否开启思考模式（Qwen 系列通过 `enable_thinking` 透传） |
| `max_tokens` | 知识问答和数据问答每次模型调用的输出 token 上限。省略或传 `0` 时使用 Agent 默认值 `32000`，传正整数可覆盖 |
| `wiki_score` | Wiki 向量检索阈值，默认 `0.5` |
| `chunk_score` | 正文 chunk 向量检索阈值，默认 `0.5` |
| `filter_chunk` | `true` 按片段筛选；`false` 按文件筛选并保留该文件本次召回的正文片段，默认 `false` |
| `recursion_limit` | Agent 图执行步数上限，默认 `32` |

`context`、`extra` 已从问答请求模型移除；历史由 Agent 根据 `session_id` 读取。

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

知识管理支持 PDF、DOCX、XLSX、PPTX、Markdown、TXT、JPG、JPEG、PNG，暂不支持 CSV；上传接口也会拒绝 CSV。页面暂不显示文件大小和存储占用，仍保留上传容量限制。

上传后点击“同步”打开选项弹窗，确认“开始同步”才通过 `POST /task` 创建 `file.sync` 任务；取消不会入队。任务进程在一次执行中完成解析、提取、切片、数据库与向量同步，无需先单独调用解析接口。

弹窗选项：

| 选项 | 默认值 / 说明 |
| --- | --- |
| 内容提取模型 `llm` | 配置中的第一个 `llm` 别名，必须选择 |
| 图片识别模型 `vlm` | 默认不识别图片内容；可选配置中的 `vlm` 别名，如 `deepseek-flash-vlm` |
| 提取内容 `type_` | 默认 Wiki、正文，可选图片和表格；至少选择一项 |
| 重新解析 `rebuild` | 默认 `false`，复用已有 HTML；更换图片识别模型时应开启 |
| 思考模式 `thinking` | 默认 `false` |
| 温度 `temperature` | 默认 `0.6`，前端允许 `0`—`2` |
| 父 / 子片段长度 | 默认 `3000` / `300` 字符，必须是正整数 |
| 重叠长度 `overlap` | 默认 `30` 字符，非负且小于子片段长度 |

对话模型和文件同步模型通过带认证的 `GET /model/list` 获取。前端按 `type` 区分内容模型 `llm` 和图片模型 `vlm`，提交时使用模型配置别名。文件同步页面使用向量集合 `kb`。

后台同步任务请求示例（`llm`、`vector` 应替换为当前环境配置值）：

```json
{
  "data": {
    "name": "同步：制度文件",
    "type": "file.sync",
    "data": {
      "file_id": 1001,
      "llm": "deepseek-flash",
      "vlm": "",
      "vector": "kb",
      "rebuild": false,
      "thinking": false,
      "temperature": 0.6,
      "chunk_size": 3000,
      "split_size": 300,
      "overlap": 30,
      "type_": ["file.wiki", "file.text"]
    }
  }
}
```

直接使用 `SyncFileAgent` 时，`type_` 省略或传空表示全部类型：`file.wiki`、`file.text`、`file.image`、`file.table`。`POST /file/parse` 和 `POST /file/sync` 仍保留，知识管理页面通过任务队列完成同步，已移除独立“重新解析”“同步向量”按钮。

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

output = Path("tmp/pdf2html_output/parser_test")
html = convert_pdf_to_html("public/files/0/0.pdf", save_path=output / "0.html")
paragraphs = convert_html_to_markdown_list(html)
(output / "0-merged.md").write_text("\n\n".join(paragraphs), encoding="utf-8")
```

PDF 通常不包含明确的自然段标记，段落恢复和跨页衔接依据版面规则判断；复杂排版仍需人工核对。扫描型 PDF 的正文识别需结合 OCR 或 VLM。

图片地址统一使用 `/file/{file_id}/media/{name}`，保留服务地址占位符供接口替换，避免 `/media/media/` 和占位符被 URL 拼接截断。重新解析 PDF 时会覆盖同名位图、矢量图输出，防止复用旧图片。原 `dev/` 解析原型已不作为运行入口，生产流程见 `app/agent/file.py`。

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

1. `analyze` 区分闲聊和知识问题。有会话历史时可补全追问中的指代和省略，否则使用用户原问题检索。闲聊直接进入回答节点。
2. `wiki`：检索 `file.wiki`，使用 `wiki_score` 筛选候选文件；`SUPER` 模式在此阶段不限制 `file_id`。
3. `search`：只检索 `file.text` 正文，使用 `chunk_score` 和 `nprobe=16`；Wiki 有结果时按这些文件过滤，即使是 `SUPER` 也保留此过滤。Wiki 为空时兜底检索：`SUPER` 不限文件，其他范围使用给定文件列表。命中子块后回溯父块并去重。
4. `review` 根据原问题及补全后的追问筛选正文。`filter_chunk=true` 按片段筛选，`false` 按文件筛选。表格内容随解析后的正文参与检索。
5. `answer`：只依据筛选后的资料流式回答；没有相关资料时返回明确提示。

知识问答按 `analyze → wiki → search → review → answer` 执行。`_check` 从 `domain.kb_url` 返回的 `data` 列表读取当前用户的文件 ID。显式传入 `files="SUPER"` 时，Wiki 检索不限文件，正文检索仍按 Wiki 命中的文件筛选。

检索结果中的引用包含：

```json
{
  "file_id": "1001",
  "name": "制度文件.pdf",
  "url": "/file/download?file_id=1001",
  "chunk_ids": ["2001", "2002"],
  "chunks": [{"id": "2001", "text": "引用的正文片段"}]
}
```

前端将引用渲染为可点击的下载卡片，并提供正文片段查看。

## 问答会话与流式响应

### 会话历史

知识问答和数据问答根据 `session_id` 读取会话历史，只取 `user` 和 `assistant` 的正文。历史用于理解追问中的指代和省略。节点过程、SQL 查询结果、引用和思考内容单独处理，不作为后续轮次的模型历史。

### 回答与引用

- 引用通过独立 SSE 消息返回文件、片段和下载地址；
- 前端补全相对链接的 `API_BASE`，支持引用侧栏、片段预览和下载；
- 正常结束需收到 `status=finished` 或 `[DONE]`，流提前断开会显示错误；停止生成会取消请求并释放响应流。

## 数据问答

管理员可在问答工作台切换到数据问答。`DbAgent` 先判断是否需要查库，再按 `analyze → select → execute → review → answer` 选表、生成并执行 SQL、审阅结果和回答。审阅节点可继续查询。查库时用 `db` 作为 `id` 请求 `domain.db_url`，在返回 `code == 200` 时使用 `data` 中的连接信息。`data.driver` 必须指定受支持的数据库驱动，缺失或无效时直接报错。

- SQL 按当前数据库方言生成，每次在只读事务中执行一条 `SELECT` 或 `WITH` 查询。
- 明细查询先用最多 `page_size + 1` 条记录探测规模，再读取指定页。页码从 `1` 开始，`DbAgent` 的 `page_size` 构造参数默认 `200` 行。达到探测上限时报告已确认的行数下限，并标记当前页是否还有下一页。
- 发给模型的单页结果表格使用 `DbAgent` 的 `max_page_chars` 默认值 `50000` 字符。精确总数通过聚合查询获取。

## 报告管理

### 模板

- 支持模板列表、详情、新建、修改、删除和上传；
- 上传模板保存为 DOCX，创建报告时选择模板；
- 模板正文按 `##` 标题解析章节，跳过封面、目录、附件等非正文章节。

### 生成

报告生成入口在 `app/agent/report.py`（`ReportAgent`），流程：

```text
background → data → plan → research → write → validate → repair → assemble
```

报告任务由 `POST /task` 创建，任务类型为 `report.generate`，常用任务参数：

- `name`：报告名称
- `content`：内容要求
- `object`、`period`：报告对象与期间
- `template_id`：模板 ID
- `llm`：生成模型
- `thinking`：是否开启思考模式
- `remark`：备注

`ReportTask` 调用 Agent、保存 Markdown 正文并导出 DOCX；DOCX 使用 `asset/report/reference.docx` 作为版式基准，并统一表格边框、列宽、表头重复和跨页控制。DOCX 导出由任务执行层完成，不是报告 Agent 的图节点。

前端“报告管理”包含“正文管理”和“模板管理”两个页签，支持创建报告、查看状态、下载 DOCX。

## 运行入口与业务资源

应用业务执行统一由 `app/agent` 负责。`public/skills` 保留提示词等资源；旧 Skill 服务、`app/shared/skill` 加载层及 MCP 服务和启动代码已移除。应用和任务分别使用 `run_app.py`、`run_task.py` 启动。

## 目录结构

```text
app/api        FastAPI 路由
app/agent      LangGraph 业务 Agent（问答、文件同步、报告生成）
app/service    业务服务（chat / file / report / task / user）
app/task       Redis 任务进程、调度、限流和执行适配
app/shared     数据库、模型、文件和队列通用封装
app/state      配置与全局状态
app/store      关系表、Milvus collection、图数据库定义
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

本地回归测试（测试使用临时文件、测试数据库或 Mock，不调用真实报告生成）：

```bash
python -B -X utf8 -m unittest discover -s test -p "test_*.py"
node test/frontend_api_fixed.mjs
node test/frontend_sync_options.mjs
```

覆盖 Agent 方法与节点约定、模型参数、任务限流和日志、Wiki 范围与兜底、PDF/DOCX 图片地址及重建、文件和用户接口，以及前端 SSE 取消、任务刷新、同步弹窗参数提交。测试脚本位于本地 `test/`；该目录当前被 Git 忽略，新的检出环境需另行提供测试材料。

真实服务联调脚本：

```bash
python test/gx_e2e_smoke.py
node test/frontend_live_fixed.mjs
```

联调脚本会连接配置中的真实数据库、Redis 和模型服务，并可能创建测试数据，执行前需检查脚本使用的配置和地址。最近验证记录见 `工作日志.md`，本轮未执行真实报告生成测试。

## 开发提示

- 向量参数直接使用 Milvus collection 名称，不做别名映射。
- 文件同步参数 `split_size` 必须大于 0，`overlap` 必须小于 `split_size`。
- 修改前端接口地址时，同时检查 `web/src/api/http.js` 和 `web/vite.config.js`。
- 报告生成使用 `thinking` 参数时，模型 family 需为 `qwen` 才会透传 `enable_thinking`。
- 任务接口依赖 Redis；任务状态和日志通过 `/task`、`/task/log` 查询。
- 项目变更记录见 `工作日志.md`。
- 不要将真实配置、模型密钥和生产数据库凭据复制到公开环境。
