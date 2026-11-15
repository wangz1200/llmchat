# 成果报告AI助手（llmchat）

本地化 LLM 应用，提供知识库问答和数据问答，包含后端服务与 Vue 3 前端。

主要能力：

- FastAPI 主服务，提供 SSE 流式问答、文件、任务和用户接口
- 基于 LangChain `create_agent` 的 `KbAgent`，以及基于 LangGraph 的 `DbAgent` 和 `SyncFileAgent`
- 知识库问答：多轮会话、模型自主调用知识检索工具、父块回溯、按窗口筛选关联文件和引用返回
- 数据问答支持多轮追问、按数据库方言生成只读 SQL 和分页查询
- 文件上传、解析、Wiki 提取、父子切片和向量同步；同步前可选择模型及处理参数
- 独立 Redis 任务服务，处理文件同步并实施跨进程全局限流
- 新解析模块使用 Docling 将 PDF 导出为结构化 JSON，保留文档结构与媒体引用；文件同步流程待切换到新接口
- Milvus 向量检索，知识问答使用正文检索阈值，Wiki 摘要保留用于知识管理
- Vue 3 Web 前端：真实登录、问答、知识管理、任务管理、用户管理

## 快速启动

### 依赖

- Python 3.11+
- PostgreSQL 或 Kingbase
- Redis
- Milvus
- Embedding、Reranker、LLM/VLM 服务
- Docling（`python -m pip install -r requirements-docling.txt`），应用和任务进程使用同一 Python 环境
- 旧版解析器 `parser_v1` 使用 Pandoc、PyMuPDF（`fitz`）、`python-docx` 等 Python 库；项目已提供 `script/pandoc`
- Node.js 20.19+ 或 22.12+（前端）

### 配置

项目主配置为 `config/config.yaml`，应用默认端口为 `20000`。主服务和任务进程默认使用该文件，也可通过 `CONFIG_PATH` 或 `--config` 指定其他配置。

配置包含数据库、Redis、Milvus 和模型服务凭据，请勿提交真实密钥。

模型参数使用 `lm` 下的 `name` 别名，`provider` 指定模型接口类型；`type: llm` 用于内容提取，`type: vlm` 用于图片识别。修改模型配置后，需要重启应用和任务服务；知识管理的模型选项从运行中的服务读取。

### 启动后端

```bash
python run_app.py --config ./config/config.yaml --workers 1
```

通过环境变量指定配置：

```powershell
$env:CONFIG_PATH = ".\config\config.yaml"
python run_app.py
```

开发调试：

```bash
python run_app.py --config ./config/config.yaml --workers 1 --debug
```

覆盖应用端口：

```bash
python run_app.py --config ./config/config.yaml --port 20000
```

### 独立任务进程

`app/task` 负责独立任务进程的启动、调度和全局限流，通过任务执行层调用 `app/agent` 内的业务 Agent 完成文件同步，复用现有服务与基础组件，不回调 FastAPI。

目录按职责分类，根目录仅保留启动入口：

```text
app/task/
├─ core/
│  ├─ launcher.py         参数解析与子进程管理
│  ├─ worker.py           队列消费、全局限流与任务执行
│  └─ runtime.py          配置、数据库和运行资源初始化
└─ handler/
   └─ sync_file.py        SyncFileTask：任务参数读取及同步进度日志适配
```

业务 Agent 统一放在 `app/agent`，由服务和任务执行层引用：

```text
app/agent/
├─ qa/
│  ├─ kb.py               KbAgent：知识库问答
│  └─ db.py               DbAgent：数据库问答
└─ file.py                SyncFileAgent：文件解析、提取和同步
```

Agent 统一在构造函数中接收业务输入和运行配置。`KbAgent` 使用 `langchain.agents.create_agent` 注册知识检索、资料审阅和三个知识库数据查询工具，通过 `KbState` 传递检索资料、表结构及查询结果；其他 Agent 的图节点与条件路由只接收各自的 state，不通过 `partial` 传递额外配置。Agent 内的辅助函数统一使用成员方法。执行时调用无参的 `KbAgent.chat()`、`DbAgent.chat()` 或 `SyncFileAgent.run()`。

`SyncFileAgent` 是独立业务 Agent。模型、文件范围、切片和向量集合等参数保存在实例属性中，`SyncFileState` 只传递文件内容、提取结果、切片及最终结果等节点数据。图按校验 → 解析 → Wiki → 正文 → 图片 → 表格 → 切片 → 事务写库 → 向量同步 → 完成执行。`SyncFileTask` 读取任务参数并创建 Agent；Worker 负责队列消费、最终状态和并发限制。API 也可直接使用该 Agent。底层格式转换和数据库、向量库访问复用现有基础组件；直接构造 Agent 时，`vector=""` 可跳过向量节点，`type_` 控制提取类型。

同步 Agent 的节点通过 `TaskProgress` 记录开始、完成及失败，并在同一事务内追加 `task_log`、更新 `task.status` 和 `task.remark`。`task_id=0` 时不写任务日志和状态。提取异常向上传递，任务标记为 `error`；Wiki 提取失败不会继续写库并误报成功。

```bash
python run_task.py --config ./config/config.yaml
```

默认文件同步的全局上限为 1，启动一个执行进程。设置上限时，启动入口自动拉起对应数量的进程：

```bash
python run_task.py --config ./config/config.yaml --concurrency 2
```

任务类型为 `file.sync`，也可显式传入 `--type file.sync`。

应用和任务分别通过根目录的 `run_app.py`、`run_task.py` 启动，任务调度代码位于 `app/task`。

- 一个启动入口统一管理同步进程；`--concurrency N` 设置全局上限，`--sync-concurrency` 可覆盖该值。上例自动启动 2 个同步进程，多个启动入口仍共享数据库中的全局上限。
- 文件同步使用 Redis 队列 `<redis.name>:file.sync`；`--queue` 可覆盖队列前缀，必须与生产端一致。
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
| 主服务 | `config/config.yaml` | `20000` |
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
| Model | `GET /model/list` | 返回当前可用模型的配置别名 `name`、模型标识 `model`、类型 `type` 和 `provider` |
| File | `POST /file` | 上传文件 |
| File | `GET /file/list` | 文件列表 |
| File | `GET /file/chunk?file_id=` | 查询文件片段，支持按类型和父块筛选 |
| File | `POST /file/parse` | 解析文件 |
| File | `POST /file/sync` | 直接解析、提取并同步文件；后台任务使用 `POST /task` |
| File | `GET /file/sync/options` | 当前配置的内容模型、图片模型及知识库集合 |
| File | `GET /file/download?file_id=` | 下载原始文件（带扩展名） |
| File | `GET /file/{file_id}/table/{name}` | 读取表格 HTML |
| File | `GET /file/{file_id}/media/{name}` | 读取图片等媒体 |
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
| `max_tokens` | 知识问答主模型及数据问答的输出 token 上限。省略或传 `0` 时使用 Agent 默认值 `32000`，传正整数可覆盖；审阅工具使用模型配置中的上限 |
| `wiki_score` | 兼容旧接口保留；新的知识问答不再单独检索 Wiki |
| `score` | 知识检索工具的向量相似度阈值，默认 `0.5` |
| `filter_chunk` | 兼容旧接口保留；新的知识检索工具统一按文件筛选关联性 |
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

### PDF 转结构化 JSON

新入口为 `app/shared/file/parser.py` 中的 `convert_pdf_to_json(file_path, save_path=None, *, vlm=None, page_range=DEFAULT_PAGE_RANGE) -> dict`：

- 仅接收本地 PDF；默认保存为源文件同目录的同名 `.json`，也可指定输出路径；
- 省略 `vlm` 或传入 `None` 时，使用 Docling 标准 PDF 转换管线，保留默认的版面分析、表格识别和 OCR 行为；
- 传入 `VLM` 时使用 Docling 内置 `VlmPipeline`，经 `ApiVlmEngineOptions` 调用传入视觉模型的远程接口；按页发送图像，并将模型的带坐标 HTML 输出转换为原生 `DoclingDocument` JSON；
- 保留页面图像与图片，保存至 JSON 同目录的 `<JSON文件名>_media/`，JSON 中使用相对路径引用，避免嵌入大段 Base64；
- 返回保存后的 JSON 对应的 `dict`，可继续用于分块；中文直接写入 UTF-8；
- 源文件、输入格式和输出扩展名会先校验；Docling 转换异常直接传播，解析未完整成功时抛出异常；
- `vlm` 接收项目的 `VLM` 对象，使用其 `url`、`key`、`model`、`max_tokens`；接口需兼容图像输入，按 Docling 的 Chandra HTML 协议输出布局块。协议名称不代表使用 Chandra 模型，实际模型由 `vlm.model` 决定；
- `page_range` 使用从 1 开始的闭区间，默认转换全文。VLM 模式下每次请求处理一页，远程请求超时为 120 秒；
- 层级、阅读顺序和坐标来自所选管线的解析结果；VLM 模式的坐标并非原 PDF 的精确字体几何信息。

```python
from app.shared.file.parser import convert_pdf_to_json
from app.state import Config

data = convert_pdf_to_json(
    file_path="public/files/0/0.pdf",
    save_path="output/document.json",
)

config = Config.load_from_yaml("config/config.yaml")
vlm = config.lm["deepseek-flash-vlm"].create()

data = convert_pdf_to_json(
    file_path="public/files/0/0.pdf",
    save_path="output/document.json",
    vlm=vlm,
    page_range=(1, 1),
)
```

当前新模块只提供这个转换函数。`SyncFileAgent` 仍调用旧 HTML 接口，需要在后续 JSON 分块入库流程中适配。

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

`KbAgent` 使用 `langchain.agents.create_agent`，按模型调用 → 工具执行 → 模型继续回答的循环运行：

1. 将当前问题和会话中的用户、助手正文交给模型，结合历史理解追问。闲聊可直接回复；文档内容问题先检索，再在下一轮审阅；文件信息和知识库统计问题使用数据表查询工具。提示词要求每轮最多调用一个工具。
2. `app/agent/qa/tool.py` 的 `SearchKnowledge` 由主模型结合当前问题和对话历史填写 `query`，补全指代、省略及用户明确的条件，保留本轮查询范围。工具按 `score` 独立检索正文、图片或表格，调用 `search` 时显式设置 `limit=16384`，单次最多召回这些候选片段；命中子块后回溯父块并去重，生成 `{file_id: XML}`，通过 `Command` 写入 `KbState.search_files`、`search_query`，清空旧 `reviewed_file_ids`，将 `status_code` 设为 `searched`。工具消息只返回数量，不将原始 XML 加入主模型上下文。
3. `app/agent/qa/tool.py` 的 `ReviewKnowledge` 通过 `ToolRuntime` 读取检索结果。按完整文件累计，超过 `100000` 个 XML 字符即组成一个审阅窗口，最后不足的窗口也会处理。仅保留正文能直接支持当前问题或其中某一部分的强相关文件，排除弱关联、间接线索、一般背景和无法确认适用性的资料；模型严格返回强相关 `file_id` 的 JSON 代码块，格式或 ID 无效时直接报错，不重试、不兜底。
4. 审阅工具将入选 ID 写入 `KbState.reviewed_file_ids`，将 `status_code` 设为 `reviewed`，通过工具消息返回原字典中对应的 XML。主模型据此回答，必要时再次按检索、审阅的顺序补充资料。未完成检索即调用审阅、同轮并行检索与审阅、或检索后跳过审阅直接作答，均直接报错。工具内部的模型筛选输出不会作为回答推送。
5. SSE 保留回答、思考、工具进度及引用消息。知识问答记录检索、审阅和回答进度，开始输出回答正文时进入 `answer` 阶段；工具调用由主模型判断，不单独展示或记录分析进度。多次检索的引用按文件合并、片段去重并按 ID 排序。

直接构造 `KbAgent` 时，`files=None` 或 `files="SUPER"` 不限制文件；显式提供文件 ID 列表时，在向量检索阶段限制文件范围，空列表跳过检索。`KbState` 初始 `status_code` 为 `ready`。新流程不再调用旧 Wiki 图或 `domain.kb_url`。

`SearchKnowledge`、`ReviewKnowledge` 各自实现检索和审阅功能。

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

### 知识库数据问答

文件信息、知识文件数量、格式分布和片段统计通过三个独立工具完成，工具均位于 `app/agent/qa/tool.py`：

1. `ListKnowledgeTable`（`list_knowledge_table`）：查看当前知识库的 `file`、`file_chunk` 表及描述，写入 `KbState.sql_tables`。
2. `DescribeKnowledgeTable`（`describe_knowledge_table`）：按表名获取字段、类型、备注、主键及关联关系，写入 `KbState.sql_schemas`，同一轮可以补充其他表的结构。
3. `ExecuteKnowledgeSql`（`execute_knowledge_sql`）：根据完整问题 `query`、查询主旨 `theme` 和已获取的表结构生成结构化查询计划，再用 SQLAlchemy 构造并执行只读 SQL。问题、主旨、SQL 和结果分别写入 `sql_query`、`sql_theme`、`sql_stmt`、`sql_result`。

必须先查看目录和相关表结构，执行工具只允许使用已描述的表。文件查询限定 `file.type='kb'`，片段通过 `file_id` 关联知识文件；显式文件范围同样适用于数据查询。文件总数使用数据库计数，片段统计区分父子块和类型，不使用向量召回数估算。列表和分组结果每页默认 200 行，`has_more` 标识后续页；总数通过聚合查询获取。数据查询结果直接用于回答，无需调用知识资料审阅工具；失败直接传播，不自动重试。

数据工具不会改写检索、审阅的 `status_code`，可以在同一轮结合文档资料和数据库统计回答。前端分别显示“查看数据表”“查看表结构”“查询知识库数据”，保存调用记录供历史展示。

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

## 运行入口与业务资源

应用业务执行统一由 `app/agent` 负责。`public/skills` 保留提示词等资源；旧 Skill 服务、`app/shared/skill` 加载层及 MCP 服务和启动代码已移除。应用和任务分别使用 `run_app.py`、`run_task.py` 启动。

## 目录结构

```text
app/api        FastAPI 路由
app/agent      LangChain / LangGraph 业务 Agent（问答、文件同步）
app/service    业务服务（chat / file / task / user）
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
run_task.py    文件同步任务启动入口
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

此前的软件开发组知识库问答测试（使用当时的 GX 开发环境配置、`deepseek-flash`、`kb` 向量库）：

- 原始登记表包含 40 行，按问题文本去重后保留 30 道独立问题，每组保留首次测试结果；
- 去重结果中 28 道完成回答，2 道因未检索到证据标记为 `no_evidence`；
- 详细报告：`doc/共享东分/软件开发/软件开发组知识库知识问答测试报告_20261101.docx`；
- 去重后的问题明细：`doc/共享东分/软件开发/软件开发组知识库知识问答测试明细_20261101.xlsx`。

本地回归测试（测试使用临时文件、测试数据库或 Mock）：

```bash
python -B -X utf8 -m unittest discover -s test -p "test_*.py"
node test/frontend_api_fixed.mjs
node test/frontend_sync_options.mjs
```

覆盖 Agent 方法与节点约定、模型参数、任务限流和日志、知识检索文件范围、`create_agent` 工具循环与引用、PDF/DOCX 图片地址及重建、文件和用户接口，以及前端 SSE 取消、任务刷新、同步弹窗参数提交。`test/test_kb_create_agent.py` 使用真实 Agent 编排和本地模型替身检查检索、审阅的 state 更新、执行顺序、历史、引用和取消；`test/test_knowledge_state_tools.py` 检查两个独立工具的 XML、窗口、严格解析和异常直接传播，不连接真实模型服务。测试脚本位于本地 `test/`；该目录当前被 Git 忽略，新的检出环境需另行提供测试材料。

真实服务联调脚本：

```bash
python test/gx_e2e_smoke.py
node test/frontend_live_fixed.mjs
```

联调脚本会连接配置中的真实数据库、Redis 和模型服务，并可能创建测试数据，执行前需检查脚本使用的配置和地址。最近验证记录见 `工作日志.md`。

## 开发提示

- 向量参数直接使用 Milvus collection 名称，不做别名映射。
- 文件同步参数 `split_size` 必须大于 0，`overlap` 必须小于 `split_size`。
- 修改前端接口地址时，同时检查 `web/src/api/http.js` 和 `web/vite.config.js`。
- 任务接口依赖 Redis；任务状态和日志通过 `/task`、`/task/log` 查询。
- 项目变更记录见 `工作日志.md`。
- 不要将真实配置、模型密钥和生产数据库凭据复制到公开环境。
