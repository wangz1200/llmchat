/**
 * 前端本地状态与枚举（不再内置演示数据）。
 *
 * - 用户、文档、任务等列表初始为空，等对应页面接入后端接口后由接口写入；
 * - 尚未接入的写操作（新建/删除/解析/同步等）会抛出“待接入”错误，
 *   由页面现有的 try/catch 弹出提示，避免伪造本地数据；
 * - 会话列表仅作为页面缓存，真实数据由 /chat/session/list 与 /chat/log 提供。
 */
import { reactive } from 'vue'

/* ---------------- 枚举与文案 ---------------- */

export const ROLE_LABELS = {
  admin: '管理员',
  editor: '编辑者',
  viewer: '访客',
}

export const ROLE_TONES = {
  admin: 'violet',
  editor: 'blue',
  viewer: 'gray',
}

export const USER_STATUS_LABELS = {
  active: '正常',
  disabled: '已停用',
}

export const TASK_TYPES = [
  { value: 'file.parse', label: '文档解析' },
  { value: 'file.sync', label: '向量同步' },
  { value: 'kb.rebuild', label: '知识库重建' },
  { value: 'report.generate', label: '报告生成' },
]

export const TASK_TYPE_LABELS = Object.fromEntries(TASK_TYPES.map((item) => [item.value, item.label]))

export const TASK_STATUS = {
  waitting: { label: '排队中', tone: 'gray', progressTone: 'amber' },
  running: { label: '运行中', tone: 'amber', progressTone: 'teal' },
  finished: { label: '已完成', tone: 'green', progressTone: 'teal' },
  error: { label: '失败', tone: 'red', progressTone: 'red' },
}

export const PARSE_STATUS = {
  parsed: { label: '已解析', tone: 'green' },
  parsing: { label: '解析中', tone: 'amber' },
  pending: { label: '待解析', tone: 'gray' },
  failed: { label: '解析失败', tone: 'red' },
}

export const VECTOR_STATUS = {
  synced: { label: '已向量化', tone: 'teal' },
  pending: { label: '待同步', tone: 'gray' },
  failed: { label: '同步失败', tone: 'red' },
}

/* ---------------- 本地列表 ---------------- */

export const users = reactive([])
export const files = reactive([])
export const tasks = reactive([])
export const sessions = reactive([])
export const services = reactive([])

export const conversationTrend = []
export const taskTrend = []

/* ---------------- 统计 ---------------- */

export function userStats() {
  const total = users.length
  const admins = users.filter((item) => item.role === 'admin').length
  const disabled = users.filter((item) => item.status === 'disabled').length
  const monthAgo = Date.now() - 30 * 24 * 60 * 60 * 1000
  const fresh = users.filter((item) => item.createdAt >= monthAgo).length
  return { total, admins, disabled, active: total - disabled, fresh }
}

export function fileStats() {
  const total = files.length
  const parsed = files.filter((item) => item.parseStatus === 'parsed').length
  const chunks = files.reduce((sum, item) => sum + (Number(item.chunks) || 0), 0)
  const size = files.reduce((sum, item) => sum + (Number(item.size) || 0), 0)
  const pending = files.filter((item) => item.parseStatus !== 'parsed').length
  const synced = files.filter((item) => item.vectorStatus === 'synced').length
  return { total, parsed, chunks, size, pending, synced }
}

export function taskStats() {
  const running = tasks.filter((item) => item.status === 'running').length
  const waitting = tasks.filter((item) => item.status === 'waitting').length
  const finished = tasks.filter((item) => item.status === 'finished').length
  const error = tasks.filter((item) => item.status === 'error').length
  const rate = tasks.length ? Math.round((finished / tasks.length) * 1000) / 10 : 0
  return { running, waitting, finished, error, total: tasks.length, rate }
}

export function overviewStats() {
  const user = userStats()
  const file = fileStats()
  const task = taskStats()
  return {
    users: user.total,
    activeUsers: user.active,
    files: file.total,
    chunks: file.chunks,
    tasks: task.total,
    taskRate: task.rate,
    runningTasks: task.running,
    todayConversations: conversationTrend[conversationTrend.length - 1]?.value || 0,
    storage: file.size,
  }
}

export const recentFiles = () =>
  [...files].sort((a, b) => b.createdAt - a.createdAt).slice(0, 5)

export const recentTasks = () =>
  [...tasks].sort((a, b) => b.createdAt - a.createdAt).slice(0, 5)

export function findUser(id) {
  return users.find((item) => item.id === id) || users[0]
}

/* ---------------- 待接入的写操作 ---------------- */

const PENDING = '该功能待接入后端接口'

export async function createUser() {
  throw new Error(PENDING)
}

export async function updateUser() {
  throw new Error(PENDING)
}

export async function deleteUser() {
  throw new Error(PENDING)
}

export async function toggleUserStatus() {
  throw new Error(PENDING)
}

export async function resetUserPassword() {
  throw new Error(PENDING)
}

export function chunksOf() {
  return []
}

export async function createFile() {
  throw new Error(PENDING)
}

export async function deleteFile() {
  throw new Error(PENDING)
}

export async function parseFile() {
  throw new Error(PENDING)
}

export async function syncFile() {
  throw new Error(PENDING)
}

export async function syncFiles() {
  throw new Error(PENDING)
}

export async function createTask() {
  throw new Error(PENDING)
}

export async function runTask() {
  throw new Error(PENDING)
}

export async function resetTask() {
  throw new Error(PENDING)
}

export async function deleteTask() {
  throw new Error(PENDING)
}

export function tickTasks() {}

/* ---------------- 会话本地缓存 ---------------- */

export function createSession(title = '新的对话', id = 0) {
  const session = {
    id: Number(id) || 0,
    title,
    model: 'qwen3_5-122b-a10b-ali',
    updatedAt: Date.now(),
    messages: [],
    loaded: true,
  }
  sessions.unshift(session)
  return session
}

export async function deleteSession(id) {
  const index = sessions.findIndex((item) => item.id === id)
  if (index >= 0) sessions.splice(index, 1)
}

export function touchSession(session, title) {
  session.updatedAt = Date.now()
  if (title) session.title = title
  const index = sessions.findIndex((item) => item.id === session.id)
  if (index > 0) {
    sessions.splice(index, 1)
    sessions.unshift(session)
  }
}
