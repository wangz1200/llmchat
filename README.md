# llmchat

本项目是一个本地化 LLM 应用，面向知识库问答和数据问答，提供：

- FastAPI 主服务与 SSE 聊天接口
- MCP 基础工具服务
- Milvus 向量检索与 Reranker 重排
- 外部 Embedding、Reranker、LLM/VLM 服务接入
- 文件上传、解析、切片、向量化和知识库问答
- Skill 加载与 Agent 编排
- 报告生成 Skill 和任务进度日志

## 快速启动

### 依赖

运行前准备：

- Python 3.11+
- PostgreSQL 或 Kingbase
- Redis
- Milvus
- Embedding、Reranker 和 LLM/VLM 服务
- Pandoc（项目已提供 `script/pandoc`，Windows/Linux 路径由 `run.py` 设置）

### 配置

配置文件位于 `config/`：

- `config.oversea.yaml`：正式环境配置
- `config.oversea.dev.yaml`：开发环境配置
- `config.audit.dev.yaml`：审计局开发环境配置
- `config.gx.dev.yaml`：GX 开发环境配置
- `config.example.yaml`：脱敏配置模板

配置文件包含数据库、Redis、Milvus 和模型服务凭据，请根据实际环境修改并妥善保管。

### 启动 MCP

先启动 MCP 基础工具服务：

```bash
python -m script.mcp.server --config ./config/config.oversea.dev.yaml --workers 1
```

MCP 默认 endpoint 为 `/mcp`，监听地址和端口由 `mcp.host`、`mcp.port` 配置。

GX 开发环境使用 `config.gx.dev.yaml`：

```bash
python -m script.mcp.server --config ./config/config.gx.dev.yaml --workers 1
python run.py --config ./config/config.gx.dev.yaml --workers 1
```

审计局开发环境使用 `config.audit.dev.yaml`：

```bash
python -m script.mcp.server --config ./config/config.audit.dev.yaml --workers 1
python run.py --config ./config/config.audit.dev.yaml --workers 1
```

### 启动主服务

```bash
python run.py --config ./config/config.oversea.dev.yaml --workers 1
```

也可以通过环境变量指定配置：

```powershell
$env:CONFIG_PATH = ".\config\config.oversea.dev.yaml"
python run.py
```

开发模式：

```bash
python run.py --config ./config/config.oversea.dev.yaml --workers 1 --debug
```

当前开发配置的主服务端口为 `20000`，MCP 端口为 `21001`；实际端口以配置文件为准。

## 主要接口

除登录接口外，业务接口需要在请求头中携带：

```text
Authorization: Bearer <token>
```

| 模块 | 接口 | 说明 |
| --- | --- | --- |
| Auth | `POST /auth/login` | 登录并获取 Token |
| Auth | `POST /auth/logout` | 退出登录 |
| Chat | `POST /chat/chat` | SSE 聊天问答，可分别或同时启用 `kb`、`db` |
| Chat | `GET /chat/session/id` | 创建会话 ID |
| Chat | `GET /chat/session/list` | 查询会话 |
| Chat | `GET /chat/log`、`GET /chat/log/list` | 查询聊天日志 |
| File | `POST /file` | 上传文件 |
| File | `GET /file/list` | 文件列表 |
| File | `POST /file/parse` | 解析文件 |
| File | `POST /file/sync` | 生成切片并同步向量 |
| File | `PUT /file`、`DELETE /file` | 更新或删除文件 |
| Skill | `POST /skill` | 调用指定 Skill |
| Task | `/task`、`/task/log` | 任务及任务日志 |
| User | `/user` | 用户管理 |

## 文件与知识库

文件会保存到：

```text
public/files/{file_id}/
```

上传文件时，`POST /file` 使用 multipart/form-data，常用字段如下：

- `file`：文件内容
- `name`：文件名称
- `type`：业务类型，知识库通常使用 `kb`
- `remark`：备注
- `vector`：Milvus collection 名称，必须与所选配置中的名称完全一致

上传负责保存文件记录和文件级信息。要生成知识片段并完成知识库检索，还需要调用 `/file/parse` 和 `/file/sync`。

`/file/parse` 将原始文件转换为 HTML 和 Markdown；`/file/sync` 提取文档 Wiki，并将包含主题、时间、地点、人物、事务、关键词六要素的内容写入 `file.wiki` 字段。同时，文本、图片和表格会生成不同类型的 `file_chunk`，写入关系库并同步到 Milvus。

`POST /file/sync` 的 `type_` 字段可指定提取内容类型，支持字符串或字符串数组。省略、传 `null` 或空值时提取全部类型：`file.wiki`、`file.text`、`file.image`、`file.table`。例如只提取文本和表格：

```json
{
  "data": {"file_id": 1001},
  "type_": ["file.text", "file.table"]
}
```

同步任务的 `data.type_` 使用相同规则；未指定时提取全部类型。`image_llm` 用于选择同步内容提取所用的 LLM 模型名称。

Wiki 也会同步到 Milvus，记录类型为 `file.wiki`，每个文件的 Wiki 记录绑定该文件的 `file_id`；同名 Wiki 在不同文件中分别保留。文件重新同步时，先清理该文件旧的 Wiki 向量，再写入最新 Wiki。

## Skill 与 MCP

Skill 资源位于：

```text
public/skills/{skill_name}/
  SKILL.md
  agents/openai.yaml
```

当前主要 Skill：

- `kb-qa`：知识库问答，结合 MCP 工具和授权文档回答问题
- `db-qa`：数据库问答，发现数据表、核验字段并执行只读 SQL
- `generate-report`：基于结构化数据和知识库资料编制单井、井组或区块开发分析报告草稿

MCP 提供通用数据库工具：

- `dao.table.list`
- `dao.table.definition.show`
- `dao.sql.execute`

知识库问答还提供固定使用默认数据源的专用工具：

- `dao.kb.table.list`：只列出 `file` 和 `file_chunk`
- `dao.kb.table.definition.show`：只展示 `file` 和 `file_chunk` 的表定义
- `dao.kb.sql.execute`：只接收 SQL，固定使用 `db="default"`

其他可组合工具包括：

- `io.read`
- `io.write`
- `vector.search`
- `vector.file.wiki.search`
- `dao.file.wiki.search`
- `task.log.add`

`ChatService` 根据启用模式筛选 MCP 工具：KB 模式使用向量、Wiki 和知识库专用表工具；DB 模式使用通用数据库工具；同时启用时使用两组工具的并集。具体业务流程由 Chat、Skill 或 Task 编排，不在 MCP 中实现完整业务模型。

MCP 通过 `forward_auth: true` 透传当前请求的 `Authorization` 头。`task.log.add` 从 MCP 请求上下文读取该 Token，并调用主服务的 `/task/log` 接口；Token 不作为模型可见的工具参数。

### 知识库检索流程

启用 `kb` 后，`kb-qa` Skill 让模型通过 `vector.file.wiki.search` 定位文档，再通过 `vector.search` 检索正文。涉及知识库表数据时，先调用 `dao.kb.table.list` 和 `dao.kb.table.definition.show`，再调用 `dao.kb.sql.execute`。

启用 `db` 后，`db-qa` Skill 让模型依次调用 `dao.table.list`、`dao.table.definition.show` 和 `dao.sql.execute`。`db` 可以与 `kb` 同时启用。

`vector.search` 工具参数包括：

- `vector`：配置中已存在的 Milvus collection 名称。
- `score`：Milvus 相似度检索阈值。
- `types`：可选内容类型，如 `file.text`、`file.image`、`file.table`；不传时不按类型过滤。
- `limit`：最终返回的 XML 文档块数，默认 `30`；设为 `0` 返回全部。

正文检索会先对命中的子 chunk 回查父 chunk，使用父级完整文本并按父级去重。随后按文档和内容类型合并片段，块内按 `chunk_id` 升序拼接；reranker 对合并后的文档块排序，再应用 `limit`。工具只返回供模型作为知识背景的 XML 字符串，不单独返回引用 JSON。

XML 结构如下：

```xml
<file file_id="1001" file_name="会议纪要.docx">
  <chunk chunk_id="20">
    父级 chunk 正文
  </chunk>
</file>
```

同一文档的多个父级 chunk 会合并到同一个 `<file>` 中，并按 `chunk_id` 排序；`score` 和 `rerank_score` 不写入 XML。

## 目录结构

```text
app/api       FastAPI 路由
app/service   业务服务
app/shared    数据库、模型、文件和 Skill 通用封装
app/state     配置与全局状态
app/store     关系表、Milvus collection、图数据库定义
script/mcp    独立 MCP 服务
public/skills Skill 资源
config        配置文件
run.py        主服务入口
```

服务层代码规范见 `CODING_STYLE.md`。

## 开发提示

- `run.py` 是主服务入口，使用 `--config` 明确指定配置文件。
- MCP 和主服务应使用同一份配置，且应先启动 MCP。
- 向量参数直接使用 Milvus collection 名称，不进行别名映射。
- 知识库检索类型通过 `types` 指定；留空时不添加类型过滤。
- 文件同步时主题由指定的 LLM 提取；使用 Ali 模型时，将 `/file/sync` 的 `image_llm` 设置为对应的 Ali 模型名称。
- `/file/sync` 的 `type_` 可限制提取类型；留空时处理 Wiki、文本、图片和表格全部类型。
- 任务接口依赖 Redis；任务执行状态和日志可通过 `/task`、`/task/log` 查询。
- 不要将真实配置、模型密钥和生产数据库凭据复制到公开环境。
