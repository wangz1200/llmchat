# 海外报告助手（llmchat）

本地化 LLM 应用，面向知识库问答、共享财务问答和报告生成，包含后端服务与 Vue 3 前端。

主要能力：

- FastAPI 主服务，提供 SSE 流式问答、文件、报告、任务和用户接口
- 知识库问答 `KbGraph`：多轮会话、历史摘要、关键词检索、父子 chunk 召回
- 文件上传、解析、Wiki 提取、父子切片、向量化
- PDF 直接转换为保留页面布局的语义 HTML，支持文字、表格、图片提取和跨页自然段衔接
- 报告模板管理、报告生成、思考模式切换和 DOCX 下载
- Milvus 向量检索与 Reranker 重排
- MCP 基础工具服务和 Skill 编排（DB 问答、文件工具等）
- 海外报告助手 Web 前端：登录、问答、知识管理、报告管理、任务管理、用户管理

## 快速启动

### 依赖

- Python 3.11+
- PostgreSQL 或 Kingbase
- Redis
- Milvus
- Embedding、Reranker、LLM/VLM 服务
- Pandoc（项目已提供 `script/pandoc`，Windows/Linux 路径由 `run.py` 设置）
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
python run.py --config ./config/config.gx.dev.yaml --workers 1
```

也可以先启动 MCP 服务（DB 问答、Skill 工具需要）：

```bash
python -m script.mcp.server --config ./config/config.gx.dev.yaml --workers 1
```

通过环境变量指定配置：

```powershell
$env:CONFIG_PATH = ".\config\config.gx.dev.yaml"
python run.py
```

开发调试：

```bash
python run.py --config ./config/config.gx.dev.yaml --workers 1 --debug
```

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
| MCP（GX） | `config.gx.dev.yaml` | `21001` |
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
| Skill | `POST /skill` | 调用指定 Skill |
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

`KbGraph` 的检索流程：

1. `prepare`：结合当前 `session_id` 的历史消息提取问题主旨 `subject`，将“原问题 + 主旨”保存为 `state.query`；同时保留必答项、关键词等辅助信息；
2. `search`：直接用 `state.query` 生成检索向量，每次检索一页 Wiki（默认 20 条），再检索该页文件的文字、图片和表格片段；命中子块时回溯父块，同一父块去重；
3. `answer`：基于检索到的 `state.chunks` 流式回答；资料未覆盖的必答项明确说明，没有相关语料时返回固定提示。

流程：`question → prepare → search → answer`。

Graph 节点名、SSE 工具消息的 `name` / `tool_call_id`、对话记录中的工具名称统一使用 `prepare`、`search`、`answer`；引用消息统一标识为 `search`。

生产 `KbGraph` 当前只保留知识问答主流程，已删除数据问答路由、SQL 生成与执行、数据回答方法，以及相关提示词、状态字段和查询步数参数。文档内容中的统计问题仍按知识问答检索证据，知识库文件总数等元数据统计暂不提供实时查询。历史数据分支用例保存在 `dev/test_kb_data_query.py.bak`。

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

报告生成入口在 `app/service/report/help.py`（`ReportGraph`），流程：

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

## Skill 与 MCP

Skill 资源位于：

```text
public/skills/{skill_name}/
  SKILL.md
  agents/openai.yaml
```

当前主要 Skill：

- `kb-qa`：知识库问答（MCP 工具链，保留用于 Skill 场景）
- `db-qa`：数据库问答，发现数据表、核验字段并执行只读 SQL
- `generate-report`：报告生成

MCP 通用数据库工具：

- `dao_table_list`
- `dao_table_definition_show`
- `dao_sql_execute`

知识库专用工具：

- `dao_kb_table_list`
- `dao_kb_table_definition_show`
- `dao_kb_sql_execute`

其他工具：

- `io_read`、`io_write`
- `vector_search`、`vector_file_wiki_search`
- `dao_file_wiki_search`
- `task_log_add`

说明：主服务 `/chat/chat` 的知识库问答当前走 `KbGraph`，不经过 MCP；MCP 工具链主要用于 Skill、DB 问答和需要显式工具调用的场景。

## 目录结构

```text
app/api        FastAPI 路由
app/service    业务服务（chat / file / report / task / user）
app/shared     数据库、模型、文件、Skill 通用封装
app/state      配置与全局状态
app/store      关系表、Milvus collection、图数据库定义
script/mcp     独立 MCP 服务
dev            文档解析 Graph、PDF 转换原型及回归测试
public/skills  Skill 资源
config         配置文件
web            Vue 3 + Vite 前端
test           接口与问答测试脚本
doc            测试问题、报告和业务文档
run.py         主服务入口
run_without_mcp.py  无 MCP 启动入口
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

- 主问答走 `KbGraph`；只有 Skill/DB 场景需要 MCP。
- MCP 与主服务应使用同一份配置，DB 问答需先启动 MCP。
- 向量参数直接使用 Milvus collection 名称，不做别名映射。
- 文件同步参数 `split_size` 必须大于 0，`overlap` 必须小于 `split_size`。
- 修改前端接口地址时，同时检查 `web/src/api/http.js` 和 `web/vite.config.js`。
- 报告生成使用 `thinking` 参数时，模型 family 需为 `qwen` 才会透传 `enable_thinking`。
- 任务接口依赖 Redis；任务状态和日志通过 `/task`、`/task/log` 查询。
- 项目变更记录见 `工作日志.md`。
- 不要将真实配置、模型密钥和生产数据库凭据复制到公开环境。
