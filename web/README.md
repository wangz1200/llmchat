# AI助手 Web

Vue 3 + Vite + Vue Router 前端，提供流式问答工作台和管理后台。登录、问答、文件、任务及用户操作已接入后端；`src/mock/db.js` 目前用于共享列表缓存、枚举和统计，不再提供演示数据。

## 启动与构建

需要 Node.js 20.19+ 或 22.12+。

```bash
cd web
npm install
npm run dev        # http://127.0.0.1:5174
npm run build      # 产物在 web/dist
npm run preview    # 预览构建产物
```

后端应用和任务服务启动方式见[项目 README](../README.md)。文件同步需要 `run_task.py` 持续运行。

## 接口地址与登录

后台地址在 `web/.env` 中通过 `VITE_API_BASE` 配置，默认值为 `http://127.0.0.1:21000`。本地联调可在 `web/.env.local` 中覆盖。

```dotenv
VITE_API_BASE=http://127.0.0.1:21000
```

使用 GX 环境时改为 `http://127.0.0.1:20000`。Vite 开发代理优先使用 `VITE_API_BASE` 中的完整后台地址。若前端设置 `VITE_API_BASE=/api`，代理目标取自 `API_PROXY_TARGET`。修改环境变量后重启 Vite，生产环境需重新构建。

各业务 API 模块直接调用真实接口，不受 `http.js` 中遗留的 `USE_MOCK` 占位开关控制，无需修改该开关接入后端。

登录调用 `POST /auth/login`，需要有效账号。Token 保存于 `localStorage` 的 `llmchat.token`，业务请求携带 `Authorization: Bearer <token>`；未登录时路由守卫跳转登录页。

## 页面与路由

路由使用 hash 模式，静态部署无需额外 rewrite。

| 路由 | 页面 | 当前功能 |
| --- | --- | --- |
| `#/login` | 登录 | 真实账号登录及跳转 |
| `#/chat` | 知识问答 | 会话历史、流式回答、思考内容、检索参数、引用片段、下载、停止生成 |
| `#/chat/data` | 数据问答 | 与知识问答切换、查询及多轮追问。查询仅限管理员 |
| `#/admin/overview` | 概览 | 用户、知识、任务与会话数据概览 |
| `#/admin/users` | 用户管理 | 搜索、分页、新建、编辑、重置密码、删除 |
| `#/admin/knowledge` | 知识管理 | 上传、同步选项、Wiki 摘要、正文片段预览、原文件下载、删除 |
| `#/admin/tasks` | 任务管理 | 列表自动刷新、执行、重置、删除、任务参数和阶段日志 |

用户管理仅使用后端支持的用户名、显示名、密码和备注；暂不展示角色、启停、邮箱和会话统计。知识管理暂不显示文件大小、存储占用及向量化指标。

## 知识管理同步

支持上传 PDF、DOCX、XLSX、PPTX、Markdown、TXT、JPG、JPEG、PNG，暂不支持 CSV。点击“同步”先打开选项，确认后创建 `file.sync` 任务；取消不会创建任务。

- 内容提取模型和图片识别模型通过 `GET /model/list` 获取，按 `llm` 和 `vlm` 类型筛选，提交时使用模型配置别名。图片识别默认关闭，海外开发配置可选 `deepseek-flash-vlm`。
- 提取内容：Wiki、正文、图片、表格，默认选择 Wiki 和正文，至少选一项。
- 重新解析：默认关闭，复用已有 HTML；更换图片模型时开启。
- 高级选项：思考模式默认关闭，温度默认 `0.6`，父片段 `3000`、子片段 `300`、重叠 `30` 字符。
- 确认后通过 `POST /task` 入队，任务服务完成解析、提取与同步；到任务管理查看进度和日志。

模型选项每次打开弹窗重新读取，加载失败可重试。修改 YAML 模型配置后需重启应用与任务服务，再重新打开弹窗。配置中的密钥和模型服务地址不返回前端。

## 请求与状态约定

- 文件列表字段含 `file_wiki`，摘要直接使用数据库中的已有内容；下载通过 `GET /file/download?file_id=`。
- 任务类型为 `file.sync`，状态为 `waitting`、`running`、`finished`、`error`；刷新时同步更新当前任务及日志，并继续获取超过单页上限的记录。
- 问答通过 `GET /model/list` 获取可用的 `llm` 模型。知识问答保留模型、知识库开关、思考模式和检索阈值（`score`）；已移除 Wiki 阈值和片段筛选开关，请求不再提交 `wiki_score`、`filter_chunk`。新后台由 `create_agent` 分轮调用检索、审阅工具，统一按文件筛选关联性。
- 数据问答页面提交 `kb: false` 和 `db: true`。通过接口发起数据库查询时，`db` 需要传入数据源 ID。每页结果表格使用后端默认的 `50000` 字符上限。两种问答默认使用后端的 `32000` 输出 token 上限，接口调用方可通过 `max_tokens` 覆盖。
- SSE 支持 `assistant`、`tool`、`reference` 消息；收到完成帧或 `[DONE]` 才按成功结束。提前断流、显式错误会显示失败，停止生成会取消请求并释放响应流。
- 回答下方的引用资料默认收起，标题保留文件数量；点击标题或聚焦后按 Enter 可展开、收起，展开后可继续查看引用片段和下载资料。
- 知识问答显示“检索知识库”“审阅相关资料”“回答问题”进度，按 `tool_call_id` 更新同一次调用，并保留多次检索、审阅记录。实时消息和历史记录均隐藏分析进度（`analyze`、`prepare`、旧版 `model`）；历史记录保留工具与回答的完成、失败和取消状态，请求失败或停止后，运行中的进度标记同步结束。
- 文件信息、文件数量和片段统计在知识问答内完成，依次显示“查看数据表”“查看表结构”“查询知识库数据”三个工具进度，事件名称分别为 `list_knowledge_table`、`describe_knowledge_table`、`execute_knowledge_sql`，无需切换到外部数据源问答页面。
- 用户编辑可清空备注；未提交密码时保留原密码。
- Redis 队列与数据库审计字段保持 `created_by`、`created_at`；部分查询接口使用 `user_id`、`datetime` 别名，页面按接口映射。

## 目录结构

```text
web/
├── index.html
├── vite.config.js          # @ 别名、5174 端口、/api 开发代理
└── src/
    ├── main.js
    ├── App.vue             # 路由出口和全局 Toast
    ├── router/index.js     # 路由和登录守卫
    ├── api/                # auth、chat、file、model、task、user 请求
    ├── mock/db.js          # 共享缓存、枚举和统计
    ├── layouts/AdminLayout.vue
    ├── views/
    │   ├── LoginView.vue
    │   ├── ChatView.vue
    │   └── admin/          # Overview、Users、Knowledge、Tasks
    ├── components/         # 弹窗、抽屉、分页、状态、文件 Markdown 等
    ├── composables/useToast.js
    ├── utils/              # 格式化、Markdown、登录态
    └── styles/             # 设计变量和公共组件样式
```

## 验证

从项目根目录执行：

```bash
node test/frontend_api_fixed.mjs
node test/frontend_sync_options.mjs
npm run build --prefix web
```

本地回归覆盖 SSE 分包、断流和取消、新知识工具的调用 ID、失败及停止收尾、历史状态恢复、任务刷新竞态、Wiki 映射、CSV 拒绝、用户接口及同步弹窗参数。`test/` 当前被 Git 忽略，新的检出环境需另行提供测试脚本。

`test/frontend_kb_browser.mjs` 使用本地模拟 SSE 检查设置、连续检索和审阅、引用弹窗、失败、停止及移动布局；运行时依次传入 Playwright 包目录和 Chrome/Edge 可执行文件路径，不连接真实后台。

`node test/frontend_live_fixed.mjs` 会连接真实 oversea.dev 服务，创建并清理临时账号，核验用户、文件和任务接口；执行前检查脚本中的地址。详细变更与验证记录见[工作日志](../工作日志.md)。
