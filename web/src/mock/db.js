/**
 * 演示数据层。
 *
 * 目前前端不连接后端接口，所有页面都读写这里的内存数据（reactive），
 * 刷新页面后回到初始状态。后续接入后端时，把各 view 里的调用替换为
 * `src/api/*.js` 即可，字段命名已尽量与 app/store/dao.py 对齐。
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

/* ---------------- 工具 ---------------- */

export const delay = (ms = 220) => new Promise((resolve) => setTimeout(resolve, ms))

let randomSeed = 20261024
function random() {
  randomSeed = (randomSeed * 1664525 + 1013904223) % 4294967296
  return randomSeed / 4294967296
}
const randomInt = (min, max) => Math.floor(random() * (max - min + 1)) + min
const pick = (list) => list[Math.floor(random() * list.length)]

const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR
const NOW = Date.now()

const nextId = (list) => list.reduce((max, item) => Math.max(max, Number(item.id) || 0), 0) + 1

/* ---------------- 用户 ---------------- */

const USER_SEEDS = [
  ['admin', '系统管理员', 'admin', 'active', 128, '平台内置超级管理员，拥有全部管理权限。'],
  ['zhangwei', '张伟', 'editor', 'active', 86, '知识库运营，负责文档入库与质量校验。'],
  ['lina', '李娜', 'editor', 'active', 64, '负责经营分析与报告模板维护。'],
  ['wangqiang', '王强', 'viewer', 'active', 31, '业务部门用户，主要使用知识问答。'],
  ['liuyang', '刘洋', 'viewer', 'active', 27, '业务部门用户。'],
  ['chenjing', '陈静', 'editor', 'active', 52, '设备管理部，维护巡检类文档。'],
  ['zhaolei', '赵磊', 'viewer', 'active', 19, '新入职员工，试用账号。'],
  ['sunyu', '孙宇', 'viewer', 'disabled', 8, '账号已停用，人员调岗。'],
  ['zhouxin', '周欣', 'editor', 'active', 43, '数据治理小组，负责向量库维护。'],
  ['wuhao', '吴昊', 'viewer', 'disabled', 3, '外包人员，项目结束后停用。'],
  ['xuli', '徐丽', 'viewer', 'active', 12, '财务部，使用制度类问答。'],
  ['hanmei', '韩梅', 'admin', 'active', 37, '技术负责人，管理员账号。'],
]

export const users = reactive(
  USER_SEEDS.map(([user, name, role, status, sessions, remark], index) => ({
    id: 1001 + index,
    user,
    name,
    role,
    status,
    sessions,
    email: `${user}@llmchat.cn`,
    lastLogin: status === 'disabled' ? NOW - randomInt(8, 40) * DAY : NOW - randomInt(5, 900) * MINUTE,
    createdAt: NOW - (index + 1) * randomInt(6, 22) * DAY,
    remark,
  }))
)

export function userStats() {
  const total = users.length
  const admins = users.filter((item) => item.role === 'admin').length
  const disabled = users.filter((item) => item.status === 'disabled').length
  const monthAgo = NOW - 30 * DAY
  const fresh = users.filter((item) => item.createdAt >= monthAgo).length
  return { total, admins, disabled, active: total - disabled, fresh }
}

export async function createUser(payload) {
  await delay(320)
  if (users.some((item) => item.user === payload.user)) {
    throw new Error('用户名已存在')
  }
  const user = {
    id: nextId(users),
    user: payload.user,
    name: payload.name || payload.user,
    role: payload.role || 'viewer',
    status: payload.status || 'active',
    sessions: 0,
    email: payload.email || `${payload.user}@llmchat.cn`,
    lastLogin: 0,
    createdAt: Date.now(),
    remark: payload.remark || '',
  }
  users.unshift(user)
  return user
}

export async function updateUser(id, payload) {
  await delay(280)
  const user = users.find((item) => item.id === id)
  if (!user) throw new Error('用户不存在')
  if (payload.user && users.some((item) => item.user === payload.user && item.id !== id)) {
    throw new Error('用户名已存在')
  }
  Object.assign(user, payload)
  return user
}

export async function deleteUser(id) {
  await delay(260)
  const index = users.findIndex((item) => item.id === id)
  if (index < 0) throw new Error('用户不存在')
  users.splice(index, 1)
}

export async function toggleUserStatus(id) {
  await delay(200)
  const user = users.find((item) => item.id === id)
  if (!user) throw new Error('用户不存在')
  user.status = user.status === 'active' ? 'disabled' : 'active'
  return user
}

/** 模拟重置密码：返回随机初始密码。 */
export async function resetUserPassword(id) {
  await delay(360)
  const user = users.find((item) => item.id === id)
  if (!user) throw new Error('用户不存在')
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789'
  let password = ''
  for (let index = 0; index < 10; index += 1) {
    password += chars[Math.floor(random() * chars.length)]
  }
  return { password }
}

/* ---------------- 知识库文档 ---------------- */

const FILE_SEEDS = [
  ['2026年第三季度经营分析报告.pdf', 'kb', 6.4, 286, 'parsed', 'synced', 'lina'],
  ['智能问答平台需求说明书.docx', 'kb', 1.2, 148, 'parsed', 'synced', 'zhangwei'],
  ['设备巡检作业指导书.pdf', 'kb', 3.8, 212, 'parsed', 'synced', 'chenjing'],
  ['客户投诉处理流程.md', 'kb', 0.1, 26, 'parsed', 'synced', 'zhangwei'],
  ['数据安全管理制度.docx', 'kb', 0.6, 74, 'parsed', 'synced', 'hanmei'],
  ['油田区块地质储量评估.pdf', 'kb', 9.1, 418, 'parsed', 'synced', 'lina'],
  ['井组生产动态分析表.xlsx', 'kb', 2.3, 96, 'parsed', 'synced', 'zhouxin'],
  ['知识库接入规范.md', 'kb', 0.2, 34, 'parsed', 'synced', 'zhangwei'],
  ['会议纪要-2026年9月产品评审.docx', 'kb', 0.3, 22, 'parsed', 'pending', 'lina'],
  ['技术咨询服务合同模板.docx', 'kb', 0.4, 31, 'parsed', 'synced', 'xuli'],
  ['2027年度培训计划.xlsx', 'kb', 1.1, 58, 'parsed', 'synced', 'zhouxin'],
  ['系统运维手册.pdf', 'kb', 4.7, 264, 'parsed', 'synced', 'hanmei'],
  ['开放平台 API 接口文档.md', 'kb', 0.5, 118, 'parsed', 'synced', 'zhangwei'],
  ['竞品调研报告-智能问答.pdf', 'kb', 5.2, 174, 'parsed', 'synced', 'lina'],
  ['财务报销管理制度.pdf', 'kb', 0.9, 62, 'parsed', 'synced', 'xuli'],
  ['新员工入职指南.docx', 'kb', 0.7, 48, 'parsed', 'pending', 'zhaolei'],
  ['供应链风险评估.xlsx', 'kb', 1.8, 84, 'parsed', 'synced', 'zhouxin'],
  ['用户调研访谈记录.md', 'kb', 0.3, 41, 'parsed', 'synced', 'lina'],
  ['数据治理白皮书.pdf', 'kb', 7.6, 322, 'parsing', 'pending', 'hanmei'],
  ['机房断电应急预案.docx', 'kb', 0.5, 0, 'pending', 'pending', 'chenjing'],
  ['日志分析周报.txt', 'chat', 0.1, 0, 'pending', 'pending', 'hanmei'],
  ['产品路线图 2027.md', 'kb', 0.2, 18, 'parsed', 'synced', 'zhangwei'],
  ['供应商准入清单.xlsx', 'kb', 0.9, 0, 'failed', 'failed', 'xuli'],
  ['知识库问答评测集.csv', 'kb', 0.4, 12, 'parsed', 'pending', 'zhouxin'],
  ['品牌视觉规范.pdf', 'kb', 3.1, 0, 'pending', 'pending', 'lina'],
  ['项目周报-第42周.docx', 'chat', 0.2, 0, 'pending', 'pending', 'zhangwei'],
]

const WIKI_KEYWORDS = ['营收分析', '成本结构', '区域对比', '执行动作', '风险提示', '责任分工']

export const files = reactive(
  FILE_SEEDS.map(([name, type, sizeMb, chunks, parseStatus, vectorStatus, owner], index) => {
    const ext = name.slice(name.lastIndexOf('.') + 1).toLowerCase()
    const base = name.slice(0, name.lastIndexOf('.'))
    return {
      id: 26001 + index,
      name,
      base,
      ext,
      type,
      size: Math.round(sizeMb * 1024 * 1024),
      chunks,
      parseStatus,
      vectorStatus,
      owner,
      md5: `${(index + 1).toString(16).padStart(4, '0')}c9e1b7a4f2d8`,
      createdAt: NOW - (index + 1) * randomInt(3, 30) * HOUR,
      updatedAt: NOW - randomInt(2, 60) * MINUTE,
      remark: index % 5 === 0 ? '由知识库运营小组批量导入' : '',
      wiki: `主题：${base}；时间：${new Date(NOW - index * DAY).toISOString().slice(0, 7)}；来源：${owner}；关键词：${[
        pick(WIKI_KEYWORDS),
        pick(WIKI_KEYWORDS),
        pick(WIKI_KEYWORDS),
      ].join('、')}。\n\n本文档围绕「${base}」展开，包含背景说明、关键数据分析、结论与后续行动建议，可用于知识问答检索、片段引用与报告生成。`,
    }
  })
)

export function fileStats() {
  const total = files.length
  const parsed = files.filter((item) => item.parseStatus === 'parsed').length
  const chunks = files.reduce((sum, item) => sum + item.chunks, 0)
  const size = files.reduce((sum, item) => sum + item.size, 0)
  const pending = files.filter((item) => item.parseStatus !== 'parsed').length
  return { total, parsed, chunks, size, pending, synced: files.filter((item) => item.vectorStatus === 'synced').length }
}

/** 详情抽屉里展示的片段样例（按文件生成，保证每次一致）。 */
export function chunksOf(file) {
  if (!file) return []
  const count = Math.min(8, Math.max(3, Math.round(file.chunks / 40) || 3))
  return Array.from({ length: count }, (_, index) => ({
    id: `${file.id}-${index + 1}`,
    index: index + 1,
    type: 'file.text',
    keyword: `${file.base.slice(0, 12)}·第${index + 1}节`,
    score: Number((0.92 - index * 0.045).toFixed(3)),
    text: `这是《${file.base}》的第 ${index + 1} 个检索片段。片段以标题层级与语义边界切分，保留上下文与表格结构，用于向量召回后拼接为提示词上下文。`,
  }))
}

export async function createFile(payload) {
  await delay(900)
  const ext = (payload.ext || 'pdf').toLowerCase()
  const file = {
    id: nextId(files),
    name: payload.name,
    base: payload.name.replace(/\.[^.]+$/, ''),
    ext,
    type: payload.type || 'kb',
    size: payload.size || randomInt(200, 5000) * 1024,
    chunks: 0,
    parseStatus: 'pending',
    vectorStatus: 'pending',
    owner: 'admin',
    md5: `${Date.now().toString(16).slice(-8)}c9e1`,
    createdAt: Date.now(),
    updatedAt: Date.now(),
    remark: payload.remark || '',
    wiki: '文档已上传，完成解析后将自动生成 Wiki 摘要。',
  }
  files.unshift(file)
  return file
}

export async function deleteFile(id) {
  await delay(260)
  const index = files.findIndex((item) => item.id === id)
  if (index < 0) throw new Error('文档不存在')
  files.splice(index, 1)
}

export async function parseFile(id) {
  const file = files.find((item) => item.id === id)
  if (!file) throw new Error('文档不存在')
  file.parseStatus = 'parsing'
  await delay(1400)
  file.parseStatus = 'parsed'
  file.chunks = randomInt(30, 260)
  file.owner = file.owner || 'admin'
  file.wiki = `主题：${file.base}；片段数：${file.chunks}；关键词：${pick(WIKI_KEYWORDS)}、${pick(
    WIKI_KEYWORDS
  )}。\n\n解析完成，已生成结构化片段与 Wiki 摘要，可继续执行向量同步。`
  return file
}

/** 创建一条向量同步任务，并在后台推进它。 */
export async function syncFile(id, owner = 'admin') {
  const file = files.find((item) => item.id === id)
  if (!file) throw new Error('文档不存在')
  const task = await createTask({
    name: `向量同步 · ${file.base}`,
    type: 'file.sync',
    owner,
    data: { file_id: file.id, collection: 'llmchat_kb' },
    remark: '由知识管理页面发起',
  })
  file.vectorStatus = 'pending'
  return task
}

export async function syncFiles(ids, owner = 'admin') {
  const targets = files.filter((item) => ids.includes(item.id))
  const task = await createTask({
    name: `批量向量同步 · ${targets.length} 个文档`,
    type: 'file.sync',
    owner,
    data: { file_ids: targets.map((item) => item.id), collection: 'llmchat_kb' },
    remark: '由知识管理页面批量发起',
  })
  targets.forEach((item) => {
    item.vectorStatus = 'pending'
  })
  return task
}

/* ---------------- 任务 ---------------- */

const TASK_SEEDS = [
  ['知识库全量重建', 'kb.rebuild', 'finished', 100, 'hanmei', 46, 312],
  ['向量同步 · 2026年第三季度经营分析报告', 'file.sync', 'running', 62, 'zhangwei', 3, 18],
  ['文档解析 · 数据治理白皮书', 'file.parse', 'running', 38, 'hanmei', 6, 9],
  ['生成报告 · 区块 A 季度生产分析', 'report.generate', 'finished', 100, 'lina', 28, 154],
  ['文档解析 · 供应商准入清单', 'file.parse', 'error', 74, 'xuli', 51, 47],
  ['向量同步 · 系统运维手册', 'file.sync', 'finished', 100, 'chenjing', 9, 66],
  ['批量向量同步 · 6 个文档', 'file.sync', 'waitting', 0, 'zhouxin', 1, 0],
  ['生成报告 · 设备巡检月度汇总', 'report.generate', 'finished', 100, 'chenjing', 74, 203],
  ['知识库增量重建', 'kb.rebuild', 'finished', 100, 'hanmei', 120, 289],
  ['文档解析 · 品牌视觉规范', 'file.parse', 'waitting', 0, 'lina', 2, 0],
  ['向量同步 · 井组生产动态分析表', 'file.sync', 'error', 41, 'zhouxin', 96, 62],
  ['生成报告 · 客户投诉季度分析', 'report.generate', 'finished', 100, 'lina', 168, 187],
  ['文档解析 · 机房断电应急预案', 'file.parse', 'finished', 100, 'chenjing', 22, 31],
  ['向量同步 · 开放平台 API 接口文档', 'file.sync', 'finished', 100, 'zhangwei', 31, 44],
  ['批量向量同步 · 12 个文档', 'file.sync', 'finished', 100, 'zhouxin', 240, 410],
  ['生成报告 · 年度经营分析', 'report.generate', 'running', 81, 'lina', 12, 26],
  ['文档解析 · 项目周报-第42周', 'file.parse', 'finished', 100, 'zhangwei', 5, 12],
  ['知识库重建 · 生产环境', 'kb.rebuild', 'error', 12, 'hanmei', 201, 88],
  ['向量同步 · 财务报销管理制度', 'file.sync', 'finished', 100, 'xuli', 58, 39],
  ['文档解析 · 用户调研访谈记录', 'file.parse', 'finished', 100, 'lina', 88, 17],
]

const TASK_REMARKS = {
  finished: '任务执行完成，产物已写入存储。',
  error: '执行失败：上游服务返回 503，请稍后重试。',
  running: '任务执行中，正在处理分片。',
  waitting: '任务已进入队列，等待执行器调度。',
}

export const tasks = reactive(
  TASK_SEEDS.map(([name, type, status, progress, owner, minutesAgo, duration], index) => {
    const createdAt = NOW - minutesAgo * MINUTE
    return {
      id: 88001 + index,
      name,
      type,
      status,
      progress,
      owner,
      createdAt,
      finishedAt: ['finished', 'error'].includes(status) ? createdAt + duration * 1000 : 0,
      duration,
      remark: TASK_REMARKS[status],
      data: { source: 'mock', collection: 'llmchat_kb' },
      logs: [
        { id: `${88001 + index}-1`, time: createdAt, status: 'waitting', remark: '任务创建，等待执行。' },
        ...(status !== 'waitting'
          ? [{ id: `${88001 + index}-2`, time: createdAt + 2000, status: 'running', remark: '任务开始执行。' }]
          : []),
        ...(['finished', 'error'].includes(status)
          ? [
              {
                id: `${88001 + index}-3`,
                time: createdAt + duration * 1000,
                status,
                remark: TASK_REMARKS[status],
              },
            ]
          : []),
      ],
    }
  })
)

export function taskStats() {
  const running = tasks.filter((item) => item.status === 'running').length
  const waitting = tasks.filter((item) => item.status === 'waitting').length
  const finished = tasks.filter((item) => item.status === 'finished').length
  const error = tasks.filter((item) => item.status === 'error').length
  const rate = tasks.length ? Math.round((finished / tasks.length) * 1000) / 10 : 0
  return { running, waitting, finished, error, total: tasks.length, rate }
}

export async function createTask(payload) {
  await delay(320)
  const createdAt = Date.now()
  const task = {
    id: nextId(tasks),
    name: payload.name,
    type: payload.type,
    status: 'waitting',
    progress: 0,
    owner: payload.owner || 'admin',
    createdAt,
    finishedAt: 0,
    duration: 0,
    remark: payload.remark || '任务已创建，等待执行。',
    data: payload.data || { source: 'manual' },
    logs: [{ id: `${createdAt}-1`, time: createdAt, status: 'waitting', remark: '任务创建，等待执行。' }],
  }
  tasks.unshift(task)
  return task
}

export async function runTask(id) {
  await delay(240)
  const task = tasks.find((item) => item.id === id)
  if (!task) throw new Error('任务不存在')
  task.status = 'running'
  task.progress = Math.max(task.progress, 5)
  task.startedAt = Date.now()
  task.logs.push({ id: `${Date.now()}-run`, time: Date.now(), status: 'running', remark: '任务已提交执行。' })
  return task
}

export async function resetTask(id) {
  await delay(240)
  const task = tasks.find((item) => item.id === id)
  if (!task) throw new Error('任务不存在')
  task.status = 'waitting'
  task.progress = 0
  task.duration = 0
  task.finishedAt = 0
  task.logs.push({ id: `${Date.now()}-reset`, time: Date.now(), status: 'waitting', remark: '任务已重置并重新入队。' })
  return task
}

export async function deleteTask(id) {
  await delay(220)
  const index = tasks.findIndex((item) => item.id === id)
  if (index < 0) throw new Error('任务不存在')
  tasks.splice(index, 1)
}

/**
 * 推进运行中的任务，供任务页“自动刷新”使用。
 * 返回本轮是否有状态变化，便于界面提示。
 */
export function tickTasks() {
  let changed = false
  tasks.forEach((task) => {
    if (task.status !== 'running') return
    const step = randomInt(3, 9)
    task.progress = Math.min(100, task.progress + step)
    changed = true
    if (task.progress >= 100) {
      task.status = random() > 0.12 ? 'finished' : 'error'
      task.progress = 100
      task.finishedAt = Date.now()
      task.duration = Math.round((task.finishedAt - task.createdAt) / 1000)
      task.remark = TASK_REMARKS[task.status]
      task.logs.push({
        id: `${Date.now()}-${task.id}`,
        time: Date.now(),
        status: task.status,
        remark: task.remark,
      })
    }
  })
  return changed
}

/* ---------------- 对话会话 ---------------- */

const SESSION_SEEDS = [
  ['第三季度经营分析要点', 26, 'gxllm', true],
  ['设备巡检异常处理流程', 180, 'gxllm', true],
  ['知识库中有哪些安全制度文档？', 320, 'qwen3_5-122b-a10b-ali', false],
  ['帮我整理一份客户投诉季度报告', 1440, 'deepseek-reasoner', true],
  ['供应商准入需要哪些材料', 2880, 'gxllm', false],
  ['分析井组 A 的产量变化', 4320, 'gxllm', false],
]

const SESSION_ANSWERS = [
  '《2026年第三季度经营分析报告》显示，集团三季度营业收入 **12.86 亿元**，同比增长 8.4%，毛利率 31.2%，环比提升 0.8 个百分点。\n\n主要结论：\n\n1. **区域表现**：华东与西南区域贡献了 63% 的增量，华北区域受项目延期影响同比下降 2.1%。\n2. **成本结构**：人工成本占比下降 1.4%，采购成本因原材料涨价上升 2.2%。\n3. **后续动作**：Q4 重点推进华北区域两个延期项目的交付，并把毛利率目标锁定在 32% 以上。\n\n> 以上数据来自经营分析报告第 3 章与附录 A，引用片段已按检索得分排序。',
  '设备巡检发现异常时，应按以下顺序处理：\n\n1. **现场确认**：复核仪表读数与设备外观，拍照留存。\n2. **分级上报**：一般异常 2 小时内上报班组长，重大异常立即上报值班经理并启动应急预案。\n3. **隔离处置**：按作业指导书第 4.2 节执行停机、挂牌、隔离操作。\n4. **闭环记录**：在巡检系统中登记异常单，跟踪整改进度直至关闭。\n\n需要注意：涉及高温高压设备的异常，禁止在未泄压的情况下拆卸法兰。',
]

export const sessions = reactive(
  SESSION_SEEDS.map(([title, minutesAgo, model, hasHistory], index) => {
    const updatedAt = NOW - minutesAgo * MINUTE
    return {
      id: 7001 + index,
      title,
      model,
      updatedAt,
      messages: hasHistory
        ? [
            { id: `m-${index}-1`, role: 'user', content: title, createdAt: updatedAt - 5 * MINUTE },
            {
              id: `m-${index}-2`,
              role: 'assistant',
              content: SESSION_ANSWERS[index % SESSION_ANSWERS.length],
              thinking: '',
              refs: [
                {
                  name: files[index % files.length].name,
                  snippet: '检索命中的原文片段，用于回答引用。',
                  score: 0.87,
                },
              ],
              createdAt: updatedAt,
            },
          ]
        : [],
    }
  })
)

export function createSession(title = '新的对话') {
  const session = {
    id: nextId(sessions),
    title,
    model: 'gxllm',
    updatedAt: Date.now(),
    messages: [],
  }
  sessions.unshift(session)
  return session
}

export async function deleteSession(id) {
  await delay(180)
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

/* ---------------- 概览 ---------------- */

export const conversationTrend = Array.from({ length: 14 }, (_, index) => {
  const date = new Date(NOW - (13 - index) * DAY)
  return {
    label: `${date.getMonth() + 1}/${date.getDate()}`,
    value: randomInt(18, 96),
  }
})

export const taskTrend = Array.from({ length: 7 }, (_, index) => {
  const date = new Date(NOW - (6 - index) * DAY)
  return {
    label: `${date.getMonth() + 1}/${date.getDate()}`,
    finished: randomInt(8, 26),
    error: randomInt(0, 3),
  }
})

export const services = reactive([
  { name: 'PostgreSQL', desc: '业务主库 · llmchat', status: 'online', latency: 12 },
  { name: 'Redis', desc: '会话缓存 · cache', status: 'online', latency: 3 },
  { name: 'Milvus', desc: '向量检索 · llmchat_kb', status: 'online', latency: 21 },
  { name: 'Neo4j', desc: '知识图谱 · graph', status: 'degraded', latency: 86 },
])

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

export const recentFiles = () => [...files].sort((a, b) => b.createdAt - a.createdAt).slice(0, 5)

export const recentTasks = () => [...tasks].sort((a, b) => b.createdAt - a.createdAt).slice(0, 5)

export function findUser(id) {
  return users.find((item) => item.id === id) || users[0]
}
