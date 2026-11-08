import { createRouter, createWebHashHistory } from 'vue-router'

import AdminLayout from '@/layouts/AdminLayout.vue'
import ChatView from '@/views/ChatView.vue'
import LoginView from '@/views/LoginView.vue'
import KnowledgeView from '@/views/admin/KnowledgeView.vue'
import OverviewView from '@/views/admin/OverviewView.vue'
import ReportsView from '@/views/admin/ReportsView.vue'
import TasksView from '@/views/admin/TasksView.vue'
import UsersView from '@/views/admin/UsersView.vue'
import { isAuthed } from '@/utils/auth'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: LoginView,
    meta: { title: '登录', public: true },
  },
  {
    path: '/chat',
    name: 'chat',
    component: ChatView,
    meta: { title: '智能问答', auth: true },
  },
  {
    path: '/chat/data',
    name: 'data-chat',
    component: ChatView,
    props: { dataMode: true },
    meta: { title: '数据问答', auth: true },
  },
  {
    path: '/admin',
    component: AdminLayout,
    meta: { auth: true },
    children: [
      { path: '', redirect: { name: 'overview' } },
      {
        path: 'overview',
        name: 'overview',
        component: OverviewView,
        meta: { title: '概览', desc: '平台运行状态、知识库与任务的整体情况。' },
      },
      {
        path: 'users',
        name: 'users',
        component: UsersView,
        meta: { title: '用户管理', desc: '维护平台账号、显示名、密码和备注。' },
      },
      {
        path: 'knowledge',
        name: 'knowledge',
        component: KnowledgeView,
        meta: { title: '知识管理', desc: '上传和同步文档，管理知识库片段。' },
      },
      {
        path: 'reports',
        name: 'reports',
        component: ReportsView,
        meta: { title: '报告管理', desc: '查看报告生成任务产出的草稿，按名称、类型与状态筛选。' },
      },
      {
        path: 'tasks',
        name: 'tasks',
        component: TasksView,
        meta: { title: '任务管理', desc: '查看解析、同步与报告任务的执行情况。' },
      },
    ],
  },
  { path: '/', redirect: '/chat' },
  { path: '/:pathMatch(.*)*', redirect: '/chat' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach((to) => {
  if (to.meta.auth && !isAuthed()) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title
  document.title = title
  ? `${title} · 成果报告AI助手`
  : '成果报告AI助手 · 智能问答与报告生成平台'
})

export default router
