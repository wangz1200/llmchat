# LLMChat Web

LLMChat 的前端工程：**流式问答工作台** + **管理后台**（用户 / 知识 / 任务）。

技术栈：Vue 3 + Vite + Vue Router，Markdown 渲染使用 `marked` + `DOMPurify`。
当前版本为**纯前端演示**，所有数据来自 `src/mock`，不请求后端接口，刷新页面后恢复初始数据。

## 快速开始

```bash
cd web
npm install
npm run dev        # http://localhost:5173
npm run build      # 产物在 web/dist
npm run preview    # 预览构建产物
```

Node.js 20+（开发时使用 24.x、Vite 8）。

## 页面与路由

路由使用 hash 模式（`#/chat`），静态部署无需额外的 rewrite 配置。

| 路由 | 页面 | 说明 |
| --- | --- | --- |
| `#/login` | 登录 | 演示环境任意账号密码可登录，默认视为已登录 |
| `#/chat` | 流式问答 | 会话列表、逐字输出、深度思考、工具调用、引用来源、停止 / 重新生成 / 复制 / 反馈 |
| `#/admin/overview` | 概览 | 核心指标、14 天问答趋势、任务分布、最近任务与文档、依赖服务状态 |
| `#/admin/users` | 用户管理 | 搜索筛选、新建 / 编辑、角色与状态、重置密码、删除 |
| `#/admin/knowledge` | 知识管理 | 文档上传（拖拽）、解析、向量同步、批量同步、Wiki 摘要与片段预览 |
| `#/admin/tasks` | 任务管理 | 任务列表、进度自动刷新、执行 / 重置 / 删除、日志时间线、新建任务 |

## 目录结构

```
web/
├── index.html
├── vite.config.js          # @ 别名指向 src；后端代理示例（默认注释）
└── src/
    ├── main.js             # 应用入口：路由 + 全局样式
    ├── App.vue             # 路由出口 + 全局 Toast
    ├── router/index.js     # 路由表与登录守卫
    ├── api/http.js         # 后端请求占位（USE_MOCK = true）
    ├── mock/
    │   ├── db.js           # 演示数据与增删改查（reactive，页面间共享）
    │   └── chat.js         # 流式问答事件流模拟（异步生成器）
    ├── layouts/AdminLayout.vue
    ├── views/
    │   ├── LoginView.vue
    │   ├── ChatView.vue
    │   └── admin/{Overview,Users,Knowledge,Tasks}View.vue
    ├── components/         # AppIcon、BaseModal、BaseDrawer、StatusBadge、PaginationBar 等
    ├── composables/useToast.js
    ├── utils/              # 时间 / 体积格式化、Markdown 渲染、登录态
    └── styles/             # tokens.css（设计变量）、base.css、components.css
```

## 设计与数据约定

- 颜色、圆角、阴影等统一在 `src/styles/tokens.css` 中维护；通用按钮、表格、徽标、弹窗样式在 `components.css`。
- 字段命名对齐后端表结构（`app/store/dao.py`）：
  - 用户：`user / name / type / remark / created_at`，角色映射为 `admin / editor / viewer`；
  - 文档：`name / ext / type / md5 / url / wiki`，另有 `parseStatus`、`vectorStatus` 等前端派生状态；
  - 任务：`name / type / status / data / remark`，状态使用后端的 `waitting / running / finished / error`；
  - 问答：请求体对齐 `app/api/chat.py` 的 `content / session_id / model / kb / db / score / thinking`。
- 时间戳统一用毫秒，展示时走 `utils/format.js`。

## 接入后端

1. 在 `src/api/http.js` 将 `USE_MOCK` 改为 `false`，按 `app/api/*.py` 补充接口方法；
2. 在 `vite.config.js` 中启用 `/api` 代理（后端默认 `127.0.0.1:20000`）；
3. 把各页面里 `@/mock/db` 的调用替换为接口调用，数据结构保持不变即可。

问答的 SSE 事件格式（`assistant` / `tool` / `reference`、以 `[DONE]` 结束）与 `src/mock/chat.js` 中的模拟事件一一对应：
`ChatView.vue` 中 `sendMessage()` 的 `for await` 循环可以直接替换为 `fetch` + `ReadableStream` 解析。

## 说明

- 演示登录态保存在 `localStorage`（`llmchat.auth`、`llmchat.user`）；默认视为已登录，退出后由路由守卫跳转登录页。
- 所有增删改操作只影响内存数据；任务页的「自动刷新」每 2 秒推进一次运行中任务的进度。
