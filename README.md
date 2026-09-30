面向知识问答与数据问答的本地化 LLM 应用，当前包含：

- FastAPI 主服务
- MCP 基础工具服务
- Milvus 向量检索
- 外部 Embedding / Reranker / LLM 服务接入
- 文件解析、切片、向量化与问答

## 当前代码状态

`run.py` 是主服务入口。代码按「接口层 + 服务层 + 数据表层 + 通用封装」组织，模块不再自动注册，入口显式导入并初始化各层：

- `app/api`：FastAPI 路由，含 `auth`、`chat`、`file`、`skill`、`task`、`user` 六组接口，请求模型写在对应路由文件中
- `app/service`：业务服务实现与模块级单例，覆盖认证、用户、对话（SSE、会话、日志）、文件（解析、切片、图片提取、向量同步）、Skill 调用、任务表读写与 Milvus collection 初始化
- `app/store`：`dao.py` 集中定义 `TableSchema` 表基类与业务数据表，`vector.py` 定义 Milvus collection，`graph.py` 为图数据库封装（`base.py` 已清空）
- `app/shared`、`app/state`：数据库、模型、文件解析、Skill 框架等通用封装，全局状态与公共模型

`script/mcp` 是与本应用深度绑定的基础设施工具服务。它仍作为独立端口服务运行，依赖本项目的 `state`、`shared`、数据库、向量库、文件和模型封装；但它不承载具体审计业务流程，只提供可被 Chat / Agent / Task 编排调用的基础工具能力。

任务队列 worker 与 Redis 封装（原 `app/service/task_worker.py`、`app/service/redis`）已删除，当前只保留 `task` / `task_log` 表的读写；`run.py` 中仍残留启动 worker 的代码，详见「任务队列」和「已知未完成项」。

MCP 生命周期约定：

- MCP 使用 `config.mcp.host / config.mcp.port` 监听独立端口
- MCP worker 数由 `config.mcp.workers` 控制，默认 `1`
- MCP 通过 `python -m script.mcp.server` 独立启动和停止（`script/mcp/server.py` 的默认配置路径仍是 `./config/config.yaml`，实际启动请显式传入 `--config`）
- `run.py` 不管理 MCP 进程，只通过配置的 MCP 地址调用工具

## 启动说明

### 1. 准备配置

主服务支持通过 `-c / --config` 指定配置文件，通过 `-w / --workers` 指定 Uvicorn Worker 数量，通过 `-d / --debug` 开启热重载与 DEBUG 日志：

```powershell
python run.py --config .\config\config.oversea.yaml --workers 2
```

简写：

```powershell
python run.py -c .\config\config.oversea.yaml -w 2 -d
```

`workers` 默认值为 `1`，必须大于 `0`。未传 `--config` 时读取 `CONFIG_PATH`，环境变量也未设置时默认使用 `./config/config.oversea.yaml`：

```powershell
$env:CONFIG_PATH = ".\config\config.oversea.yaml"
python run.py
```

```bash
CONFIG_PATH=./config/config.oversea.yaml python run.py
```

MCP 入口自身的默认配置路径仍是 `./config/config.yaml`（旧路径，已不存在），因此 MCP 与主服务都应显式传入同一份配置：

```bash
python -m script.mcp.server --config ./config/config.oversea.yaml
```

当前 `Config.load_from_yaml()` 要求配置至少包含（`graph` 支持可选配置）：

- `root.path`
- `server.host / server.port / server.secret_key / server.token_key`
- `database.type / driver / host / port / user / password / name`
- `vector.collection`，当前 `type` 只支持 `kb`
- `redis.host / port / password / name`
- `mcp.host / port`（`user`、`password`、`workers` 可选，`workers` 默认 `1`）
- `embedder.type / url / key / model / normalized`
- `reranker.type / url / key / model / use_gpu / device / normalized`
- `lm`

仓库当前只保留 `config/config.oversea.yaml` 一份可用配置，`Config.load_from_yaml()` 已不再读取 `center` 配置段。当前代码读取的配置骨架如下：

```yaml
root:
  path:

server:
  host: 127.0.0.1
  port: 9000
  public_url: http://127.0.0.1:9000
  secret_key: secret_key
  token_key: token_key
  debug: false

database:
  type: kingbase
  driver: postgresql+psycopg2
  host: 127.0.0.1
  port: 54321
  user: root
  password: root
  name: llmchat
  schema: public
  ssl_mode: disable

graph:
  enabled: false
  type: neo4j
  host: 127.0.0.1
  port: 7687
  user: neo4j
  password:
  name: default

vector:
  local: true
  type: milvus
  use_gpu: true
  device: 0
  host: 127.0.0.1
  port: 19530
  name: oversea
  user:
  password:
  collection:
    - name: oversea
      type: kb
      dim: 2560

redis:
  host: 127.0.0.1
  port: 6379
  password:
  name: llmchat-task

mcp:
  host: 127.0.0.1
  port: 15101
  workers: 1

embedder:
  type: remote
  url: http://127.0.0.1:21000/v1/embeddings
  key: EMPTY
  model: qwen3-embed

reranker:
  type: remote
  url: http://127.0.0.1:22000/v1/rerank
  key: EMPTY
  model: qwen3-reranker
  use_gpu: true
  device: cuda:0

lm:
  - type: llm
    name: llm
    model: Qwen/Qwen3-32B
    url: http://127.0.0.1:10000/v1
    key: EMPTY
    max_tokens: 8192
    temperature: 0.7
```

### 2. 启动 Embedding 服务

Embedding 由外部服务提供，地址写在配置的 `embedder.url`（当前见 `config/config.oversea.yaml`）。原 `tools/embedding.py` 和 `tools/run_embedding_*.sh` 已随 `tools` 目录删除，本仓库不再附带本地 embedding 启动脚本。

`state.init_from_config()` 通过 `Config.embedder.create()` 生成 `state.embedder`（`app/shared/model.py` 的 `EmbedderRemote`），按 OpenAI `/v1/embeddings` 兼容格式请求，取 `data[0].embedding` 作为向量。

### 3. 启动 Reranker 服务

Reranker 与 Embedding 一样由外部服务提供，本仓库不再附带启动脚本：地址写在配置的 `reranker.url`，`state.init_from_config()` 通过 `Config.reranker.create()` 生成 `state.reranker`。远程 reranker 按 vLLM `/v1/rerank` 协议调用：

```json
{
  "model": "qwen3-reranker",
  "query": "用户问题",
  "documents": ["候选文本1", "候选文本2"],
  "top_n": 5
}
```

响应按 `results[].index` 和 `results[].relevance_score` 解析，`state.reranker` 返回 `[{"index": 0, "score": 0.87}]`；返回体缺少 `results` 时抛出 `error.message`。文件服务的向量查询类在检索命中后调用它，把分数写入 `rerank_score` 并按该字段降序排序。

### 4. 启动 MCP 服务

MCP 代码位于 `script/mcp`（`server.py`、`base.py`、`tool/base.py`、`tool/dao.py`、`tool/graph.py`、`tool/io.py`、`tool/vector.py`），作为独立基础设施服务运行，监听 `CONFIG.mcp.port`，不挂载到主 FastAPI 端口下。

MCP worker 数由配置项 `mcp.workers` 控制。`workers > 1` 时，MCP 会通过 uvicorn factory 模式启动多个 worker，并自动启用 `MCP_STATELESS_HTTP=true`。

启动命令：

```bash
python -m script.mcp.server --config ./config/config.oversea.yaml
```

MCP 服务会在同一端口暴露：

- `/mcp`

也可以通过命令行参数临时覆盖配置中的 worker 数：

```bash
python -m script.mcp.server --config ./config/config.oversea.yaml --workers 2
```

`script/mcp/server.py` 中 `--config` 的默认值仍是 `./config/config.yaml`，多 worker 分支启动 uvicorn 时也仍写死 `app.service.mcp.server:create_app`，两处都是迁移前的旧路径：实际启动必须显式传 `--config`，并避免使用 `--workers > 1`。

启动主服务前应先启动 MCP。Chat 模块初始化时会连接 MCP 并加载工具，MCP 不可用会导致主服务初始化失败。

### 5. 启动主服务

```bash
python run.py --config ./config/config.oversea.yaml --workers 1
```

主服务会：

- 初始化全局 `state`
- 调用 `app/service/__init__.py` 统一创建 `app/store/dao.py` 中的业务数据表
- 依次初始化认证、用户、向量 collection、对话、文件、任务与 Skill 服务单例
- 注册 `app/api` 中的路由并启动 FastAPI，监听 `CONFIG.server.port`
- 尝试额外启动一个 `task-worker` 子进程（worker 模块已删除，该子进程会立即失败）

当前 `run.py` 中主 FastAPI 监听地址为 `0.0.0.0`。`--workers` 只控制 Uvicorn Worker 数量；CLI 选中的配置路径会写入 `CONFIG_PATH`，确保 Uvicorn Worker 读取同一份配置。`run.py` 仍保留 `start_task_worker_process()` / `stop_task_worker_process()` 以及 owner 进程存活检查，但 `start_task_worker()` 内的 `from app.service.task_worker import TaskProcessor` 指向已删除模块，子进程启动即失败，主服务本身不受影响；这段代码与 Redis 队列一起待清理。

## 代码风格

服务层 `app/service/*.py` 的统一写法见 [CODING_STYLE.md](./CODING_STYLE.md)：每个动作一个处理器类、跨处理器编排单独成组合用例类、`*Service` 只做接线；事务统一 `with self.state.dao.begin(tx=tx) as tx_:`，过滤统一 `conditions` + `v_`，文件内不写注释与 docstring。新增或改写服务层代码前，先看该文档第 2 节「占位符约定」和第 11 节「自检清单」。

## 主要目录

- `app/api`：FastAPI 路由层，`auth.py`、`chat.py`、`file.py`、`skill.py`、`task.py`、`user.py`
- `app/api/base.py`：接口层公共模型，当前只有 `Result`（`code` / `msg` / `data`）
- `app/service`：业务服务层，`auth.py`、`chat.py`、`file.py`、`file_helper.py`、`skill.py`、`task.py`、`user.py`、`vector.py`
- `app/service/__init__.py`：服务层入口，统一创建业务数据表
- `app/store`：数据表与存储定义，`dao.py`（`TableSchema` 与业务表）、`vector.py`（Milvus collection）、`graph.py`（图数据库）、`base.py`（已清空）
- `app/state`：`Config` 与全局 `state`
- 图数据库连接和底层存储代码保留为可选能力，默认不初始化；当前未挂载图数据库 HTTP 路由
- `script/mcp`：MCP 基础设施工具服务（`python -m script.mcp.server`）
- `script/pandoc`：pandoc 可执行文件；`run.py` 通过 `PYPANDOC_PANDOC` 引用，但写的是 `./scripts/pandoc/...`，与实际的 `script/pandoc/...` 目录名不一致
- `app/shared/skill`：Skill 加载、匹配和 LangChain Agent 组装框架
- `app/shared`：数据库、向量库、模型、文件、token 等通用封装
- `public/skills`：Skill 文档资源目录，当前有 `kb-qa`、`extract-image-info`，按子目录存放 `SKILL.md` 和可选的 `agents/openai.yaml`
- `config`：配置文件，当前只保留 `config.oversea.yaml`
- `CODING_STYLE.md`：服务层代码风格规范，见「代码风格」

## 接口概览

主服务当前默认挂载的接口（由各 `app/api/*.py` 的 `init()` 显式注册）：

| 模块 | 接口 | 说明 |
|---|---|---|
| Chat | `POST /chat/chat` | SSE 问答入口 |
| Chat | `GET /chat/session/id` | 生成会话 ID |
| Chat | `GET /chat/session/list` | 查询会话列表 |
| Chat | `DELETE /chat/session` | 删除会话 |
| Chat | `GET /chat/log` | 按日志 ID 或会话 ID 查询聊天日志；筛选参数使用 query 参数 |
| Chat | `GET /chat/log/list` | 查询会话日志 |
| Skill | `POST /skill` | 指定 Skill 的 SSE 调用入口 |
| File | `PUT /file` | 更新文件记录 |
| File | `DELETE /file` | 删除文件、切片和向量（当前调用已移除的 `FileService.delete_file`） |
| File | `GET /file/list` | 文件列表 |
| Task | `GET /task` | 查询任务详情 |
| Task | `POST /task` | 创建任务并推入 Redis 队列 |
| Task | `PUT /task` | 更新任务 |
| Task | `DELETE /task` | 删除任务 |
| Task | `GET /task/list` | 任务列表 |
| Task | `POST /task/reset` | 重新推入任务队列 |
| Task | `GET /task/log` | 查询任务日志 |
| Task | `GET /task/log/list` | 任务日志列表 |
| Task | `POST /task/log` | 写入任务日志 |
| User | `GET /user`、`POST /user`、`PUT /user`、`DELETE /user`、`GET /user/list`、`GET /user/info`、`PUT /user/password` | 用户管理 |
| Auth | `POST /auth/login`、`POST /auth/logout` | 登录与退出 |

File 模块处于重构中间态：`app/api/file.py` 中只剩 `query_file_req`（已定义但未注册）、`query_file_list_req`、`update_file_req`、`delete_file_req` 四个处理函数，而 `init()` 仍在注册 `upload_file_req`、`parse_file_req`、`sync_file_req`、`get_file_chunk_req`、`sync_file_chunk_req`、`download_file_req`、`get_file_table_req`、`get_file_media_req`、`download_document_req` 九个已删除的处理函数，主服务启动执行到 `file_api.init(app)` 时会直接抛 `NameError`。下文「文件解析与知识库入库」描述的是这些能力接回路由后的目标行为。

除无认证资源访问接口外，业务接口均依赖 `Authorization` token，校验逻辑位于 `app/shared/auth.py`。

## 文件解析与知识库入库

当前文件入库使用 HTML 作为统一中间格式。`parse()` 保存原始文件、HTML 和 Markdown：

```text
public/files/{file_id}/{file_id}.{ext}
public/files/{file_id}/{file_id}.html
public/files/{file_id}/{file_id}.md
```

`ParseFile` 转换后会为 HTML 中的每个 `<table>` 添加 `src` 属性，并将表格标签分别保存到源文件同目录的 `table/{序号}.html`。表格 `src` 指向 `http://127.0.0.1:{server.port}/file/{源文件目录名}/table/{序号}.html`，图像 `<img src>` 指向 `http://127.0.0.1:{server.port}/file/{源文件目录名}/media/{图片名}`；两者都使用源文件的父目录名作为路由目录段。

可通过 `GET /file/{file_id}/{file_name}` 下载 DOCX、Markdown 或 HTML，例如 `/file/123/开发方案.docx`、`/file/123/开发方案.md`、`/file/123/开发方案.html`（该路由的处理函数已删除，待重新接回）。历史文件缺少 `.md` 时，接口会根据现有 HTML 首次生成并缓存 Markdown。

`FileService.parse()` 不区分会话文件和非会话文件，也不使用 `session_id`。每个解析条目使用 `file_id` 组织原始文件和 HTML，条目在 `file_id`、`file_url`、`vlm` 之外还支持 `file_ext` 和 `rebuild`：

```json
{
  "data": {
    "file_id": 2054750735651831810,
    "file_url": "https://example.com/demo.pdf",
    "vlm": "vlm"
  }
}
```

`data` 可以是单个对象或对象数组。条目字段语义：

- `file_id`：必填，决定 `public/files/{file_id}/` 目录
- `file_url`：远程文件地址，仅在本地文件不存在时用于下载
- `file_ext`：显式指定扩展名；对应的本地文件已存在时直接复用，不再下载
- `vlm`：转换 HTML 时使用的视觉模型名称，对应 `CONFIG.lm` 中的 key
- `rebuild`：默认 `true`；为 `false` 且 `{file_id}.html` 已存在时复用现有 HTML

每个解析结果包含 `file_id`、`file_url`、`status` 和 `content`；`status="success"` 时 `content` 是由 HTML 转换得到的 Markdown 文本，并返回 `source_path`、`html_path`、`markdown_path`、`markdown_chars`、`markdown_parts`、`rebuild`；本地文件不存在、下载失败或扩展名为空时 `status="error"` 且 `content` 为错误信息。

`FileService.sync()` 根据 `file_id` 查询文件记录，并要求对应的 `{file_id}.html` 已存在。该方法以 HTML 作为同步输入，不会再次转换原始文件，处理流程如下：

1. 根据 `file_id` 查询文件记录并读取 `{file_id}.html`
2. 调用 `app/service/file.py` 中的切片逻辑生成文本分块，类型为 `file.text`；主分块累计长度达到 `chunk_size`，子分块按 `split_size` 继续切分，子分块 `pid` 指向所属主分块
3. 图像和表格元数据由 `ExtractFileChunk` 提取并生成对应的 `file.image` / `file.table` 分块
4. 统计分块数量：`parent_count` / `child_count` 按关系库切片类型统计（父块 `pid` 为空、子块 `pid` 非空），`image_count` 按图片分块统计
5. 在一个关系库事务中删除并重建该文件的 `file_chunk` 记录
6. `vector` 非空时，删除并重建该文件在该 collection 中的向量

方法签名：

```python
FileService.sync(
    data={"file_id": 2054750735651831810, "user_id": 1},
    chunk_size=3000,
    split_size=300,
    vector="default",
    image_llm="llm",
    extract_image=True,
)
```

`data` 同样支持单个对象或对象数组。返回值为每个文件一条记录，包含 `file_id`、`vector`、`extract_image`、`image_llm`、`parent_count`、`child_count`、`image_count`、`chunk_count`、`vector_count`，用于确认本次同步的数据规模。

切片类型常量和生成逻辑定义在 `app/service/file.py`；向量检索默认召回 `file.text` 和 `file.image` 两类分块。

异步 `sync_file` 任务原先由 `app/service/task_worker.py` 中的 `TaskProcessor` 编排，依次调用 `FileService.parse()` 和 `FileService.sync()`；该模块及其任务处理类已删除，消费端待重写。

## 向量库配置与 collection 约定

当前 `vector` 配置表示一个 Milvus 数据库连接，多个业务 collection 挂在同一个连接下：

```yaml
vector:
  local: true
  type: milvus
  use_gpu: true
  device: 0
  host: 127.0.0.1
  port: 19530
  name: oversea
  user:
  password:
  collection:
    - name: oversea
      type: kb
      dim: 2560
```

字段语义：

- `vector.name`：Milvus database 名称
- `vector.collection[].name`：Milvus collection / 数据集名称
- `vector.collection[].type`：业务类型，当前使用 `kb` 知识向量库
- `vector.collection[].dim`：当前 collection 的向量维度

初始化边界：

- `State.init_from_config()` 只创建 vector 数据库连接，不创建 collection
- `state.vector` 是运行时向量库客户端，当前实现为 `shared.db.Milvus`
- `state.vector.client` 是底层 `pymilvus.MilvusClient`
- `state.vector` 是运行时向量库客户端，按调用方传入的 collection 名称读写
- `Config.load_from_yaml()` 负责加载 collection 名称、类型和维度
- `app/service/vector.py` 不提供 collection 参数解析层，collection 结构定义在 `app/store/vector.py`
- 底层 `app/shared/db/vector.py` 只负责 Milvus 连接、collection 创建、检索、写入和删除

文件服务的 `vector` 参数直接作为 Milvus collection 名称使用，不再经过 `app/service/vector.py` 或其他统一解析函数：

| 传入值 | 含义 |
|---|---|
| `""` / `None` / `False` | 文件服务跳过向量操作 |
| `"default"` | 原样访问名为 `default` 的 collection |
| `"oversea"` | 原样访问名为 `oversea` 的 collection |
| 其他非空值 | 原样传给 Milvus，不做别名或配置映射 |

文件服务不提供开关值解析，`vector` 参数原样使用：`QueryFileFromVector` 在 `state.vector` 为空或 `vector` 为空字符串时直接返回 `[]`（`QueryFileChunkFromVector` 目前还没有这一步保护），`FileService.sync()` 在 `vector` 为假值时跳过向量步骤。当前配置中 Milvus database 和知识库 collection 都命名为 `oversea`，调用方需要显式传 `oversea` 才能读写知识库 collection。

MCP 工具 `vector.search_vector` 保留自己的检索参数解析逻辑，并根据 `vector.collection` 配置确定 collection 类型和 Milvus `output_fields`。该逻辑不由文件服务复用：

| collection type | output fields |
|---|---|
| `kb` | `id`、`pid`、`type`、`file_id`、`text` |

`kb` collection 未显式传入 `filter_` 时默认使用 `type in ["file.text", "file.image"]`，避免把文件名向量当作知识片段。检索命中后，工具返回包含 `references` 的结构化 JSON。Chat 服务据此生成 `role="reference"` 的 SSE 事件，并通过关系库 `file` 表补充文档名称、扩展名、类型、来源地址、下载地址和创建时间；关系库暂时不可用时，从 Milvus 的文件级向量降级补全文档名称和扩展名。

### 文件服务的操作类

`app/service/file.py` 把文件相关操作拆成一组独立类，每个类在 `__init__` 中接收 `state`，通过 `__call__` 执行，`tx` 参数可选（传入时复用外部事务）：

| 类 | 作用 | 关键参数 |
|---|---|---|
| `QueryFileFromDao` | 查询 `file` 表 | `file_id`、`file_name`、`md5`、`tx` |
| `QueryFileListFromDao` | `file` 表分页列表 | `file_id`、`file_name`、`file_ext`、`page_no`、`page_size`、`tx` |
| `AddFileToDao` | 写入 `file` 记录 | `data`、`update`、`tx` |
| `UpdateFileToDao` | 更新 `file` 记录 | `data`（含 `file_id`）、`tx` |
| `DeleteFileFromDao` | 删除 `file` 记录 | `file_id`、`tx` |
| `QueryFileChunkFromDao` | 查询 `file_chunk` | `chunk_id`、`file_id`、`tx` |
| `QueryFileChunkListFromDao` | `file_chunk` 分页列表 | `file_id`、`page_no`、`page_size`、`tx` |
| `AddFileChunkToDao` | 写入 `file_chunk` 记录 | `data`、`update`、`tx` |
| `DeleteFileChunkFromDao` | 删除文件的 `file_chunk` 记录 | `chunk_id`、`file_id`、`tx` |

向量侧同类拆分：

| 类 | 状态 | 说明 |
|---|---|---|
| `QueryFileFromVector` | 已实现 | 文件级检索，固定过滤 `type == 'file'`；`text` 为空时走 `vector.query` 过滤查询，非空时 `_embedding` 后 `vector.search`，再由 `_rerank` 写入 `rerank_score` 并降序排序 |
| `QueryFileChunkFromVector` | 已实现 | 切片检索，支持 `chunk_id` / `file_id` / `type_` 过滤；当前 `__call__` 不做 `state.vector` 空值保护，参数非法时 `_ids_expr` 返回 `None` 会直接进入过滤表达式，`type_` 默认值也未设 |
| `AddFileToVector`、`DeleteFileFromVector`、`AddFileChunkToVector`、`DeleteFileChunkFromVector` | 占位 | `__call__` 仍是 `...`，未实现 |
| `AddFileToGraph`、`DeleteFileFromGraph` | 已完成 | 图数据库写入与删除，`graph` 参数默认 `default` |
| `ParseFile`、`SyncFile` | 已完成 | 单文件解析流程与切片同步流程，`SyncFile` 支持传入 `tx` |

`QueryFileFromVector` 和 `QueryFileChunkFromVector` 共用两个内部方法：

- `_embedding(text)`：要求 `state.embedder` 已初始化，按 OpenAI 兼容格式取 `data[0].embedding`，返回 `list[float]`，返回体为空或向量格式错误时抛 `ValueError`
- `_rerank(text, rows)`：`state.reranker` 为空或候选为空时原样返回；否则把候选文本交给 reranker，将 `relevance_score` 写入 `rerank_score`（缺失按 `0` 计），并按 `rerank_score` 降序排序

## MCP 工具

MCP 服务端当前只暴露单一 `/mcp` endpoint。MCP 只提供低层、稳定、可组合的工具能力；具体业务流程、审计模型、报告生成编排应放在 Chat / Agent / Task 等上层模块。

| endpoint | 当前工具 |
|---|---|
| `/mcp` | `dao.list_tables`、`dao.show_table_definition`、`dao.execute_sql`、`io.read_file`、`io.write_file`、`vector.search_vector` |

当前服务端暂不按 group 拆分 endpoint，所有已注册工具统一在 `/mcp` 中暴露。

图数据库工具 `graph.execute_cypher` 已有代码实现，但当前 `registered = False`，未注册到 MCP。启用前需要先明确 Cypher 权限边界、审计日志和读写限制。

MCP 工具设计边界：

- 适合放入 MCP：查询表结构、只读 SQL、字段值匹配、知识片段检索、文件表格/图片查询、文档读写、图数据库基础查询
- 不适合放入 MCP：银行流水专项分析、财政/社保等审计模型全流程、任务调度、用户业务权限决策、完整报告业务编排
- 业务模型应通过 Agent / Task 编排多个 MCP 基础工具完成

## Skill 框架

Skill 用于承载海外油田项目的问答规则、工具使用策略和输出约束，不替代 `app/service/chat.py`。当前设计中：

- `app/api/chat.py` 与 `app/service/chat.py` 负责对话入口、SSE、会话日志、用户上下文和模型选择
- `app/api/skill.py` 负责提供 `POST /skill` 调用入口
- `app/shared/skill` 负责加载 Skill、匹配 Skill、组装 LangChain Agent
- `script/mcp` 负责提供底层数据库、文件、向量和图查询工具
- `public/skills` 负责保存 Skill 文档资源

Skill 目录结构：

```text
public/skills/{skill_name}/
  SKILL.md
  agents/openai.yaml   # 可选
```

当前提供两个 Skill：

- `kb-qa`：面向项目问答，基于授权文档和业务数据回答，要求先核实工具返回的表结构、字段和文档证据再组织答案，不主动扩展用户未询问的范围；`agents/openai.yaml` 通过 `dependencies.tools` 声明 MCP 依赖（`type: mcp`、`transport: streamable_http`），其中的 `/mcp` 地址需与 `config.mcp.port` 保持一致
- `extract-image-info`：由 `FileService.extract_image()` 通过 `shared.skill.Skill.load()` 加载，配合 `image_llm` 指定的模型从 Markdown 分段中提取图片名称与地址

`kb-qa` Skill 调用示例：

```json
{
  "skill": "kb-qa",
  "content": "总结这个项目文件中的关键风险",
  "model": "llm",
  "thinking": true
}
```

## 任务队列

任务队列当前是「写入端保留、消费端已删除」的状态：

1. `POST /task` 写入 `task` 表，并由 `TaskService.add_task()` 把任务数据推入 Redis 队列 `state.config.redis.name`
2. `POST /task/reset` 把任务状态重置为 `waitting`、在 `data` 上打 `force=True`，然后再次推入队列
3. 消费端 `app/service/task_worker.py`（`TaskProcessor`、`FileTaskHandler`）和 `app/service/redis` 已删除，当前没有进程消费队列

也就是说 `task` 表与 Redis 队列只写不消费，`sync_file` 等任务不会被执行；`run.py` 中残留的 worker 启动代码同样会因模块缺失而失败。

原有任务类型约定（消费端重写后恢复）：

| task_type | 处理类 | 说明 |
|---|---|---|
| `sync_file` | `FileTaskHandler` | 解析已有文件，生成切片并同步向量和图节点 |

`sync_file` 任务数据示例：

```json
{
  "file_id": "2054750735651831810",
  "vector": "oversea",
  "graph": false,
  "vlm": "vlm",
  "chunk_size": 3000,
  "split_size": 300
}
```

`POST /task` 当前返回 `data.task_ids` 数组，即使一次只创建一条任务，调用方也应读取 `data.task_ids[0]`。`PUT /task` 使用 `exclude_unset=True`，只更新显式传入的字段。`RunTaskReq` 模型仍保留 `task_id` / `rebuild` 字段，但没有对应的 `/task/run` 路由。

任务状态约定：

- `waitting`：等待执行
- `running`：执行中
- `success`：执行成功
- `failed`：执行失败

## 聊天消息与日志设计

### 前端消息边界

前端只负责提交本次用户输入和安全的辅助信息，不传递完整历史、工具调用参数或模型私有字段。

推荐请求形态：

```json
{
  "session_id": "xxx",
  "model": "deepseek-v4-flash",
  "thinking": true,
  "content": "继续分析刚才的查询结果",
  "extra": {
    "files": {
      "items": [
        {
          "id": "123",
          "name": "制度文件.pdf",
          "ext": ".pdf",
          "content": "文件抽取文本或摘要"
        }
      ],
      "context": {
        "type": "page",
        "title": "库存分析",
        "content": "当前页面：库存分析"
      },
      "attachments": []
    }
  },
  "kb": true,
  "max_tokens": 1200
}
```

Chat 服务按 `kb` 和 `db` 选择问答 Skill：`kb` 为真值时启用 `kb-qa`；两者都不启用时不加载问答 Skill。当前 `db` 问答尚未实现，`db` 为真值时会抛出 `NotImplementedError`；`kb` 与 `db` 不能同时启用。

前端不应传递：

- `assistant` 历史消息
- `tool` 历史消息
- `tool_calls`
- `tool_call_id`
- 工具参数，例如 SQL、数据库连接信息、权限范围
- 模型原始字段，例如 `reasoning_content`

完整历史由后端根据 `session_id` 从 `chat_log` 恢复，再按不同模型转换成对应的 `messages` 格式。

当前后端会把本次请求的 `extra.files.items[].content` 渲染为：

```text
<file name="制度文件.pdf">
文件抽取文本或摘要
</file>

用户问题
```

然后与用户本次 `content` 一起进入模型上下文。原始 `content/extra` 会按原样写入 `chat_log`，避免解析后的文件正文污染用户原文。

`/chat/chat` 返回 SSE 文本事件，常见消息形态：

- `role="assistant"`：模型正文增量，`thinking=false`
- `role="assistant"`：模型思考增量，`thinking=true`
- `role="tool"`：工具调用 `running / finished`
- `role="sql"`：`dao.execute_sql` 的实际 SQL，包含 `status="running"|"finished"|"error"`、`sql` 和 `tool_call_id`；前端应按该事件展示 SQL，不要从 `role="tool"` 的提示文本中解析
- `role="reference"`：知识检索引用数组，在 `vector.search_vector` 返回后立即发送；包含知识片段、相似度和所属文档信息
- `role="assistant", status="finished"`：本轮回答结束；当前 Chat 内部异常也通过该形态返回可展示错误正文

Chat 流内部使用 `ChatStreamContext` 保存单轮顺序、增量正文、引用和工具调用状态。`chat()` 只负责创建上下文、迭代 Agent 流和分发事件；请求准备、`values` 完整消息、`messages` 增量消息、工具日志及引用事件分别由独立方法处理。该拆分不改变对外 SSE 协议。

`kb=true` 时 Chat 使用 `kb-qa` Skill，并根据问题需要选择文档、数据库、向量或图查询工具；`kb` 未启用时不加载该 Skill。用户要求展示图片时，KB-QA 输出 `![图片说明](/file/{file_id}/media/{name})` Markdown 图片语法。媒体接口收到 EMF 请求时会生成同目录、同名 PNG 并返回 PNG 内容，KB-QA 无需改写原始图片地址。工具权限由 Skill 和 MCP 配置共同限制。`db` 问答尚未实现，不能与 `kb` 同时启用。

### chat_log 表定位

`chat_log` 是后端可信的消息事件表，同时服务两类场景：

- 恢复大模型上下文，包括思考内容、工具调用和工具结果
- 生成前端安全历史，只返回可展示内容

聊天记录接口：

- `GET /chat/log/list?session_id={session_id}`：按会话查询日志，返回 `total` 和 `list`，适合前端获取完整会话历史；查询结果同时按当前登录用户隔离。
- `GET /chat/log?log_id={log_id}` 或 `GET /chat/log?session_id={session_id}`：按日志 ID 或会话 ID 查询，返回 `data.list`；两个参数至少传一个。

当前字段语义：

- `id`：日志 ID
- `session_id`：会话 ID
- `role`：消息角色，支持 `system`、`user`、`assistant`、`tool`、`reference`
- `content`：前端可展示正文，例如用户原文或模型最终回答
- `extra`：JSON 格式附属信息，顶层可包含 `reasoning`、`tools`、`files`、`references`
- `order`：会话内排序字段
- `created_by`：创建用户 ID
- `created_at`：创建时间戳

### content / extra

两者语义不同，不能混用：

- `content`：用户或前端看到的正文
- `extra.reasoning.content`：模型思考内容，不属于最终答案
- `extra.tools.calls`：工具调用列表，每项包含工具名称、调用 ID、参数、状态和原始返回
- `extra.files`：文件、附件和页面上下文等输入附属信息
- `extra.references`：知识检索产生的引用片段和文档元数据；历史消息查询时会聚合到 assistant 的 `references` 数组

示例：

```text
content = "总结这个文件"

extra = {
  "reasoning": {
    "content": "模型 thinking 模式返回的思考内容"
  },
  "tools": {
    "calls": [
      {
        "id": "call_xxx",
        "name": "vector.search_vector",
        "args": {
          "text": "制度文件有哪些审批要求",
          "vector": "kb",
          "limit": 5,
          "threshold": 0.5,
          "filter_": "type in [\file.text\, \file.image\]"
        },
        "status": "finished",
        "result": {
          "content": "工具原始返回内容",
          "error": null
        }
      }
    ]
  },
  "files": {
    "items": [
      {
        "id": "123",
        "name": "制度文件.pdf",
        "ext": ".pdf",
        "url": "/public/files/xxx.pdf",
        "status": "parsed",
        "source": "upload",
        "content": "文件抽取文本或摘要"
      }
    ],
    "attachments": [],
    "context": {
      "type": "page",
      "title": "知识问答",
      "content": "当前页面：知识问答"
    }
  },
  "references": [
    {
      "chunk_id": "456",
      "content": "引用片段",
      "score": 0.86,
      "file_id": "123",
      "file_name": "制度文件.pdf",
      "file_ext": ".pdf",
      "download_url": "/file/download?file_id=123"
    }
  ]
}
```

`content` 和 `extra.reasoning.content` 不是互斥字段。DeepSeek thinking 模式下，assistant 消息可能同时存在最终回答和思考内容。

### prompt 存放规则

不再使用独立的 `prompt` 字段。

- 系统提示词用 `role="system"` 的内部消息表达
- 用户消息的文件、附件和页面上下文放入 `extra.files`
- prompt 模板本身保存在后端代码或配置中
- 如需复现，可将本次实际使用的系统提示词快照写入 `chat_log`

## 已知未完成项

以下内容与当前代码不一致，属于重构中间态，需要后续补齐：

- 接口层：`app/api/file.py` 的 `init()` 注册了 9 个已删除的处理函数，主服务启动阶段执行 `file_api.init(app)` 会抛 `NameError`；`query_file_req` 已定义但未注册。
- 文件服务接线：`FileService.__init__` 中的操作类属性全部是 `None`，`init()` 只注入 `state`，`sync()` 执行到 `self.query_file_from_dao(...)` 会抛 `TypeError`；其中 `delete_file_chunk_from_vector`、`add_file_chunk_to_vector` 连属性都未声明，会抛 `AttributeError`。
- 迁移遗留调用：`app/api/file.py` 的 `delete_file_req` 调用 `file_service.delete_file()`，`app/service/file_helper.py` 仍按旧写法调用 `file.query_file_from_dao()`、`file.query_file_chunk_from_dao()`、`file.add_file_chunk_to_vector()` 等，这些方法要么是 `None`、要么已不存在；`file_helper.py` 当前没有被任何模块导入。
- 向量类：`AddFileToVector`、`DeleteFileFromVector`、`AddFileChunkToVector`、`DeleteFileChunkFromVector` 仍是 `...` 占位；`QueryFileChunkFromVector` 缺少 `state.vector` 空值保护，`_ids_expr()` 可能返回 `None` 并直接进入过滤表达式，`type_` 也没有默认值。
- 任务队列：`app/service/task_worker.py`、`app/service/redis` 已删除，Redis 队列只写不消费；`run.py` 中残留的 worker 启动代码需要一并清理或重写。
- MCP 入口：`script/mcp/server.py` 的 `--config` 默认值和多 worker 分支的 uvicorn app 路径仍指向旧位置 `app.service.mcp.server`。
- `run.py` 中 pandoc 路径写的是 `./scripts/pandoc/...`，实际目录是 `script/pandoc/...`。
- `app/service/chat.py` 中 `delete_chat_session_from_dao()` 重复定义了两次（约 295 行和 328 行），后者会覆盖前者。
- `app/base.py` 已删除，`app/store/base.py` 已被清空（表基类不再放这里），`tests/` 与 `tools/` 下的脚本已整体删除。

