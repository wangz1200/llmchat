<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseDrawer from '@/components/BaseDrawer.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useToast } from '@/composables/useToast'
import {
  TASK_STATUS,
  TASK_TYPE_LABELS,
  TASK_TYPES,
  taskStats,
  tasks,
} from '@/mock/db'
import { listModels } from '@/api/model'
import {
  createTask as createTaskApi,
  deleteTask as deleteTaskApi,
  listTasks,
  resetTask as resetTaskApi,
  runTask as runTaskApi,
  taskLogs,
} from '@/api/task'
import { formatDateTime, formatDuration } from '@/utils/format'

const toast = useToast()

const keyword = ref('')
const type = ref('all')
const status = ref('all')
const page = ref(1)
const pageSize = ref(10)
const autoRefresh = ref(true)

const stats = computed(() => taskStats())

const TYPE_TONES = {
  'file.parse': 'blue',
  'file.sync': 'teal',
  'kb.rebuild': 'violet',
}

const filtered = computed(() => {
  const word = keyword.value.trim().toLowerCase()
  return tasks.filter((item) => {
    if (type.value !== 'all' && item.type !== type.value) return false
    if (status.value !== 'all' && item.status !== status.value) return false
    if (!word) return true
    return [item.name, item.owner, String(item.id)].some((field) => String(field).toLowerCase().includes(word))
  })
})

const pageItems = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

watch([keyword, type, status], () => {
  page.value = 1
})

watch(pageSize, () => {
  page.value = 1
})

watch(
  () => filtered.value.length,
  () => {
    const max = Math.max(1, Math.ceil(filtered.value.length / pageSize.value))
    if (page.value > max) page.value = max
  }
)

/* ---------------- 自动刷新 ---------------- */

function mapTask(row) {
  const raw = String(row.task_status || '').trim().toLowerCase()
  const status = ['waitting', 'running', 'finished', 'error'].includes(raw) ? raw : 'waitting'
  const progress = status === 'finished' || status === 'error' ? 100 : status === 'running' ? 60 : 0
  return {
    id: Number(row.task_id),
    name: String(row.task_name || ''),
    type: String(row.task_type || ''),
    status,
    progress,
    owner: String(row.user_name || ''),
    createdAt: Number(row.datetime || 0) * 1000,
    finishedAt: 0,
    duration: 0,
    remark: String(row.task_remark || ''),
    data: row.task_data || {},
    logs: [],
  }
}

let timer = 0
let listRequestId = 0

async function loadTasks() {
  const requestId = ++listRequestId
  try {
    const data = await listTasks({ pageNo: 1, pageSize: 500 })
    const rows = [...(data?.list || [])]
    let pageNo = 2
    while (rows.length < Number(data?.total || 0)) {
      const next = await listTasks({ pageNo, pageSize: 500 })
      if (requestId !== listRequestId) return
      if (!next?.list?.length) break
      rows.push(...next.list)
      pageNo += 1
    }
    if (requestId !== listRequestId) return
    const previous = new Map(tasks.map(task => [task.id, task]))
    const mapped = rows.map(row => {
      const value = mapTask(row)
      const existing = previous.get(value.id)
      return existing ? Object.assign(existing, { ...value, logs: existing.logs }) : value
    })
    tasks.splice(0, tasks.length, ...mapped)
    if (detailOpen.value && current.value) {
      current.value = tasks.find(task => task.id === current.value.id) || null
      if (current.value) await loadTaskLogs(current.value.id)
      else detailOpen.value = false
    }
  } catch (error) {
    toast.error(`任务列表加载失败：${error.message || '未知错误'}`)
  }
}

onMounted(() => {
  loadTasks()
  timer = setInterval(() => {
    if (!autoRefresh.value) return
    loadTasks()
  }, 2000)
})

onBeforeUnmount(() => {
  clearInterval(timer)
  listRequestId += 1
  logRequestId += 1
})

/* ---------------- 操作 ---------------- */

const busyId = ref(0)

async function doRun(task) {
  busyId.value = task.id
  try {
    await runTaskApi(task.id)
    toast.success(`任务「${task.name}」已提交执行`)
    await loadTasks()
  } catch (error) {
    toast.error(error.message || '执行失败')
  } finally {
    busyId.value = 0
  }
}

async function doReset(task) {
  busyId.value = task.id
  try {
    await resetTaskApi(task.id)
    toast.success('任务已重置并重新入队')
    await loadTasks()
  } catch (error) {
    toast.error(error.message || '重置失败')
  } finally {
    busyId.value = 0
  }
}

const deleteTarget = ref(null)
const confirmOpen = ref(false)
const deleting = ref(false)

function openDelete(task) {
  deleteTarget.value = task
  confirmOpen.value = true
}

async function doDelete() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await deleteTaskApi(deleteTarget.value.id)
    if (detailOpen.value && current.value?.id === deleteTarget.value.id) detailOpen.value = false
    toast.success('任务已删除')
    confirmOpen.value = false
    await loadTasks()
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    deleting.value = false
  }
}

/* ---------------- 详情 ---------------- */

const detailOpen = ref(false)
const current = ref(null)
let logRequestId = 0

async function openDetail(task) {
  current.value = task
  detailOpen.value = true
  await loadTaskLogs(task.id)
}

async function loadTaskLogs(taskId) {
  const requestId = ++logRequestId
  try {
    const data = await taskLogs(taskId)
    if (requestId !== logRequestId || !detailOpen.value || current.value?.id !== taskId) return
    const rows = data?.list || []
    current.value.logs = rows.map((row) => ({
      id: row.log_id,
      status: String(row.log_status || ''),
      remark: String(row.log_remark || ''),
      time: Number(row.datetime || 0) * 1000,
    })).sort((a, b) => b.time - a.time || Number(b.id) - Number(a.id))
  } catch (error) {
    if (requestId === logRequestId && detailOpen.value && current.value?.id === taskId) {
      toast.error(`任务日志加载失败：${error.message || '未知错误'}`)
    }
  }
}

function prettyData(data) {
  try {
    return JSON.stringify(data, null, 2)
  } catch {
    return '{}'
  }
}

/* ---------------- 新建 ---------------- */

const formOpen = ref(false)
const saving = ref(false)
const syncModels = ref([])
const syncModelsLoading = ref(false)
const syncModelsError = ref('')
const llmModels = computed(() => syncModels.value.filter(item => item.type === 'llm'))
const vlmModels = computed(() => syncModels.value.filter(item => item.type === 'vlm'))
let syncModelsRequestId = 0

function defaultTaskData(taskType) {
  return prettyData(taskType === 'file.sync' ? {
    file_id: '',
    vector: 'kb',
    rebuild: false,
    chunk_size: 3000,
    split_size: 300,
    overlap: 30,
    type_: ['file.text'],
  } : {})
}

const form = reactive({ name: '', type: 'file.sync', remark: '', llm: '', vlm: '', data: defaultTaskData('file.sync') })
const error = ref('')

watch(() => form.type, (taskType) => {
  form.data = defaultTaskData(taskType)
  error.value = ''
})

async function loadSyncModels() {
  const requestId = ++syncModelsRequestId
  syncModelsLoading.value = true
  syncModelsError.value = ''
  try {
    const models = await listModels()
    if (requestId !== syncModelsRequestId || !formOpen.value) return
    syncModels.value = models
    form.llm = llmModels.value[0]?.name || ''
  } catch (error) {
    if (requestId === syncModelsRequestId && formOpen.value) {
      syncModelsError.value = error.message || '模型列表加载失败'
    }
  } finally {
    if (requestId === syncModelsRequestId) syncModelsLoading.value = false
  }
}

function openCreate() {
  Object.assign(form, {
    name: '',
    type: 'file.sync',
    remark: '',
    llm: '',
    vlm: '',
    data: defaultTaskData('file.sync'),
  })
  error.value = ''
  syncModels.value = []
  formOpen.value = true
  loadSyncModels()
}

async function save() {
  if (!form.name.trim()) {
    error.value = '请输入任务名称'
    return
  }
  let data
  try {
    data = JSON.parse(form.data || '{}')
  } catch {
    error.value = '任务参数不是合法的 JSON'
    return
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    error.value = '任务参数必须是 JSON 对象'
    return
  }
  if (form.type === 'file.sync') {
    const fileIds = Array.isArray(data.file_id) ? data.file_id : [data.file_id]
    if (!fileIds.length || fileIds.some((id) => !/^[1-9]\d*$/.test(String(id ?? '')))) {
      error.value = '请在任务参数中填写有效的 file_id，可填写单个文件 ID 或 ID 数组'
      return
    }
    const types = Array.isArray(data.type_) ? data.type_ : data.type_ ? [data.type_] : []
    const needsLlm = !types.length || types.some(type => ['file.image', 'file.table'].includes(String(type).trim().toLowerCase()))
    if ((needsLlm || form.vlm) && (syncModelsLoading.value || syncModelsError.value)) return
    if (needsLlm && !llmModels.value.some(item => item.name === form.llm)) {
      error.value = '请选择图片和表格命名模型'
      return
    }
    data.llm = needsLlm ? form.llm : ''
    data.vlm = form.vlm
  }
  error.value = ''
  saving.value = true
  try {
    await createTaskApi({ name: form.name.trim(), type: form.type, remark: form.remark.trim(), data })
    toast.success('任务已创建，等待执行')
    formOpen.value = false
    await loadTasks()
  } catch (err) {
    toast.error(err.message || '创建失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">任务管理</h1>
        <p class="page-desc">文件同步任务统一完成文档解析、切片和知识同步，支持查看执行日志与重试。</p>
      </div>
      <div class="page-actions">
        <label class="switch auto-switch">
          <input v-model="autoRefresh" type="checkbox" />
          <span class="switch-track"></span>
          自动刷新
        </label>
        <button class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建任务
        </button>
      </div>
    </div>

    <div class="stat-grid">
      <StatCard
        label="运行中"
        :value="stats.running"
        unit="个"
        :hint="autoRefresh ? '进度自动刷新中' : '自动刷新已暂停'"
        icon="refresh"
        tone="amber"
      />
      <StatCard label="排队中" :value="stats.waitting" unit="个" hint="等待执行器调度" icon="clock" />
      <StatCard label="已完成" :value="stats.finished" unit="个" hint="累计执行成功" icon="checkCircle" tone="blue" />
      <StatCard
        label="成功率"
        :value="stats.rate"
        unit="%"
        :hint="`失败 ${stats.error} 个任务`"
        icon="chart"
        tone="violet"
      />
    </div>

    <div class="card task-card">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="keyword" class="input search-input" type="search" placeholder="搜索任务名 / 创建人 / ID" />
        </div>
        <select v-model="type" class="select filter-select" aria-label="按类型筛选">
          <option value="all">全部类型</option>
          <option v-for="item in TASK_TYPES" :key="item.value" :value="item.value">{{ item.label }}</option>
        </select>
        <select v-model="status" class="select filter-select" aria-label="按状态筛选">
          <option value="all">全部状态</option>
          <option value="waitting">排队中</option>
          <option value="running">运行中</option>
          <option value="finished">已完成</option>
          <option value="error">失败</option>
        </select>
        <span class="spacer"></span>
        <span class="toolbar-count">
          <span class="live-dot" :class="{ paused: !autoRefresh }"></span>
          {{ autoRefresh ? '每 2 秒刷新' : '已暂停刷新' }}
        </span>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>任务</th>
              <th>类型</th>
              <th>状态</th>
              <th>进度</th>
              <th class="hide-sm">创建人</th>
              <th class="hide-sm">创建时间</th>
              <th class="num hide-sm">耗时</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="task in pageItems" :key="task.id">
              <td>
                <div class="cell-stack">
                  <button class="task-name" type="button" @click="openDetail(task)">{{ task.name }}</button>
                  <span class="cell-sub mono">#{{ task.id }}</span>
                </div>
              </td>
              <td>
                <StatusBadge :tone="TYPE_TONES[task.type] || 'gray'" :dot="false">
                  {{ TASK_TYPE_LABELS[task.type] || task.type }}
                </StatusBadge>
              </td>
              <td>
                <StatusBadge :tone="TASK_STATUS[task.status].tone">{{ TASK_STATUS[task.status].label }}</StatusBadge>
              </td>
              <td>
                <ProgressBar
                  v-if="task.status !== 'waitting'"
                  :value="task.progress"
                  :tone="TASK_STATUS[task.status].progressTone"
                />
                <span v-else class="muted">—</span>
              </td>
              <td class="muted hide-sm">{{ task.owner }}</td>
              <td class="muted hide-sm">{{ formatDateTime(task.createdAt) }}</td>
              <td class="num muted hide-sm">{{ task.duration ? formatDuration(task.duration) : '—' }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button
                    class="icon-btn"
                    type="button"
                    title="执行任务"
                    :disabled="task.status === 'running' || busyId === task.id"
                    @click="doRun(task)"
                  >
                    <AppIcon name="play" :size="14" />
                  </button>
                  <button class="icon-btn" type="button" title="重置入队" :disabled="busyId === task.id" @click="doReset(task)">
                    <AppIcon name="history" :size="15" />
                  </button>
                  <button class="icon-btn" type="button" title="查看日志" @click="openDetail(task)">
                    <AppIcon name="list" :size="15" />
                  </button>
                  <button class="icon-btn danger" type="button" title="删除" @click="openDelete(task)">
                    <AppIcon name="trash" :size="15" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!pageItems.length">
              <td colspan="8">
                <EmptyState title="没有找到任务" desc="调整筛选条件，或手动创建一个执行任务。" icon="tasks">
                  <button class="btn btn-ghost btn-sm" type="button" @click="openCreate">新建任务</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar v-model:page="page" v-model:page-size="pageSize" :total="filtered.length" />
    </div>

    <!-- 详情 -->
    <BaseDrawer
      v-model:open="detailOpen"
      :title="current?.name || ''"
      :subtitle="current ? `#${current.id} · ${TASK_TYPE_LABELS[current.type] || current.type} · ${current.owner}` : ''"
      width="560px"
    >
      <template v-if="current">
        <div class="task-status-row">
          <StatusBadge :tone="TASK_STATUS[current.status].tone">{{ TASK_STATUS[current.status].label }}</StatusBadge>
          <span class="muted">创建于 {{ formatDateTime(current.createdAt) }}</span>
        </div>

        <div class="progress-panel">
          <ProgressBar :value="current.progress" :tone="TASK_STATUS[current.status].progressTone" />
          <p class="progress-hint">{{ current.remark }}</p>
        </div>

        <dl class="detail-grid">
          <dt>任务 ID</dt>
          <dd class="mono">{{ current.id }}</dd>
          <dt>任务类型</dt>
          <dd>{{ TASK_TYPE_LABELS[current.type] || current.type }}</dd>
          <dt>创建人</dt>
          <dd>{{ current.owner }}</dd>
          <dt>开始时间</dt>
          <dd>{{ formatDateTime(current.createdAt) }}</dd>
          <dt>结束时间</dt>
          <dd>{{ current.finishedAt ? formatDateTime(current.finishedAt) : '—' }}</dd>
          <dt>耗时</dt>
          <dd>{{ current.duration ? formatDuration(current.duration) : '—' }}</dd>
          <dt>任务参数</dt>
          <dd>
            <pre class="json-box">{{ prettyData(current.data) }}</pre>
          </dd>
        </dl>

        <div class="detail-section">
          <div class="detail-heading">执行日志</div>
          <ol class="log-timeline">
            <li v-for="log in current.logs" :key="log.id" class="log-item">
              <span class="log-dot" :class="log.status"></span>
              <div class="log-body">
                <div class="log-head">
                  <span class="log-status">{{ TASK_STATUS[log.status]?.label || log.status }}</span>
                  <span class="log-time">{{ formatDateTime(log.time) }}</span>
                </div>
                <p class="log-text">{{ log.remark }}</p>
              </div>
            </li>
          </ol>
        </div>
      </template>

      <template #footer>
        <button class="btn btn-quiet btn-sm" type="button" @click="current && doReset(current)">
          <AppIcon name="history" :size="14" />
          重置
        </button>
        <div style="flex: 1"></div>
        <button class="btn btn-ghost btn-sm" type="button" @click="openDelete(current)">删除</button>
        <button
          class="btn btn-primary btn-sm"
          type="button"
          :disabled="current?.status === 'running'"
          @click="current && doRun(current)"
        >
          <AppIcon name="play" :size="14" />
          执行任务
        </button>
      </template>
    </BaseDrawer>

    <!-- 新建 -->
    <BaseModal v-model:open="formOpen" title="新建任务" subtitle="任务创建后进入排队状态，可手动执行或由执行器调度。" width="560px">
      <div class="form-stack">
        <div class="field">
          <label class="field-label" for="task-name">任务名称<span class="req">*</span></label>
          <input
            id="task-name"
            v-model="form.name"
            class="input"
            :class="{ invalid: error }"
            type="text"
            placeholder="例如 知识库文件同步"
          />
          <span v-if="error" class="field-error">{{ error }}</span>
        </div>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="task-type">任务类型</label>
            <select id="task-type" v-model="form.type" class="select">
              <option v-for="item in TASK_TYPES" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="task-remark">备注</label>
            <input id="task-remark" v-model="form.remark" class="input" type="text" placeholder="执行说明" />
          </div>
        </div>

        <template v-if="form.type === 'file.sync'">
          <p v-if="syncModelsLoading" class="field-hint" role="status">正在读取模型列表…</p>
          <div v-if="syncModelsError" role="alert">
            <span class="field-error">{{ syncModelsError }}</span>
            <button class="btn btn-ghost btn-sm" type="button" @click="loadSyncModels">重试</button>
          </div>
          <div class="form-grid">
            <div class="field">
              <label class="field-label" for="task-llm">图片和表格命名模型</label>
              <select id="task-llm" v-model="form.llm" class="select" :disabled="syncModelsLoading || saving">
                <option value="" disabled>请选择模型</option>
                <option v-for="item in llmModels" :key="item.name" :value="item.name">{{ item.model || item.name }}</option>
              </select>
            </div>
            <div class="field">
              <label class="field-label" for="task-vlm">图片识别模型</label>
              <select id="task-vlm" v-model="form.vlm" class="select" :disabled="syncModelsLoading || saving">
                <option value="">不使用</option>
                <option v-for="item in vlmModels" :key="item.name" :value="item.name">{{ item.model || item.name }}</option>
              </select>
            </div>
          </div>
        </template>

        <div class="field">
          <label class="field-label" for="task-data">任务参数（JSON）</label>
          <textarea id="task-data" v-model="form.data" class="textarea mono" rows="6" spellcheck="false"></textarea>
          <span class="field-hint">{{ form.type === 'file.sync' ? '填写已上传文档的 file_id，模型以上方选项为准。' : '不同类型任务需要的字段不同，参数会原样提交给执行器。' }}</span>
        </div>
      </div>

      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="saving" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="save">
          {{ saving ? '创建中…' : '创建任务' }}
        </button>
      </template>
    </BaseModal>

    <ConfirmDialog
      v-model:open="confirmOpen"
      title="删除任务"
      :message="`确定删除任务「${deleteTarget?.name || ''}」吗？执行日志会一并删除。`"
      confirm-text="删除"
      :loading="deleting"
      @confirm="doDelete"
    />
  </div>
</template>

<style scoped>
.task-card {
  margin-top: 16px;
}

.filter-select {
  width: 128px;
  height: 34px;
  font-size: 12.5px;
}

.auto-switch {
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--line-strong);
  border-radius: 10px;
  background: #fff;
}

.task-name {
  overflow: hidden;
  max-width: 360px;
  color: var(--ink-900);
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-name:hover {
  color: var(--teal-700);
}

.live-dot.paused {
  background: var(--ink-300);
  box-shadow: none;
}

/* 详情 */
.task-status-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
  font-size: 12px;
}

.progress-panel {
  padding: 13px 14px;
  margin-bottom: 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.progress-hint {
  margin-top: 8px;
  color: var(--ink-400);
  font-size: 11.5px;
}

.json-box {
  max-height: 180px;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  border-radius: 9px;
  background: var(--surface-2);
  color: var(--ink-500);
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.7;
}

.detail-section {
  margin-top: 22px;
}

.detail-heading {
  margin-bottom: 12px;
  color: var(--ink-900);
  font-size: 12.5px;
  font-weight: 700;
}

.log-timeline {
  position: relative;
  padding-left: 18px;
}

.log-timeline::before {
  content: '';
  position: absolute;
  top: 6px;
  bottom: 6px;
  left: 4px;
  width: 1px;
  background: var(--line);
}

.log-item {
  position: relative;
  padding-bottom: 14px;
}

.log-dot {
  position: absolute;
  top: 5px;
  left: -18px;
  width: 9px;
  height: 9px;
  border: 2px solid #fff;
  border-radius: 50%;
  background: var(--ink-300);
  box-shadow: 0 0 0 1px var(--line-strong);
}

.log-dot.running {
  background: var(--amber-500);
}

.log-dot.finished {
  background: var(--green-500);
}

.log-dot.error {
  background: var(--red-500);
}

.log-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.log-status {
  color: var(--ink-700);
  font-size: 12px;
  font-weight: 600;
}

.log-time {
  color: var(--ink-300);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.log-text {
  margin-top: 2px;
  color: var(--ink-400);
  font-size: 11.5px;
  line-height: 1.7;
}

@media (max-width: 760px) {
  .filter-select {
    width: 100%;
  }

  .auto-switch {
    width: auto;
    flex: 1;
  }
}
</style>
