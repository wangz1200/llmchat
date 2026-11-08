<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseDrawer from '@/components/BaseDrawer.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import FileMarkdown from '@/components/FileMarkdown.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useToast } from '@/composables/useToast'
import {
  files,
  PARSE_STATUS,
} from '@/mock/db'
import {
  deleteFile as deleteFileApi,
  downloadFile as downloadFileApi,
  listFileChunks,
  listFiles,
  uploadFile as uploadFileApi,
} from '@/api/file'
import { listModels } from '@/api/model'
import { createTask } from '@/api/task'
import { formatDateTime } from '@/utils/format'

const toast = useToast()

function mapFile(row) {
  const name = String(row.file_name || '')
  const ext = String(row.file_ext || '').replace(/^\./, '').toLowerCase()
  const base = ext && name.toLowerCase().endsWith(`.${ext}`)
    ? name.slice(0, name.length - ext.length - 1)
    : name
  const chunks = Number(row.chunk_count || 0)
  const time = Number(row.datetime || 0) * 1000
  return {
    id: Number(row.file_id),
    name,
    base,
    ext,
    type: String(row.file_type || 'kb'),
    chunks,
    parseStatus: chunks > 0 ? 'parsed' : 'pending',
    owner: String(row.user_name || ''),
    md5: String(row.file_md5 || ''),
    createdAt: time,
    updatedAt: time,
    remark: String(row.file_remark || ''),
    wiki: String(row.file_wiki || ''),
  }
}

const keyword = ref('')
const page = ref(1)
const pageSize = ref(10)
const total = ref(0)
const statsRows = ref([])

async function loadFiles() {
  try {
    const data = await listFiles({
      fileName: keyword.value.trim(),
      pageNo: page.value,
      pageSize: pageSize.value,
    })
    const rows = data?.list || []
    files.splice(0, files.length, ...rows.map(mapFile))
    total.value = Number(data?.total || 0)
  } catch (error) {
    toast.info(`文件列表加载失败：${error.message || '未知错误'}`)
  }
}

async function loadStats() {
  try {
    const data = await listFiles({ pageNo: 1, pageSize: 1000 })
    statsRows.value = (data?.list || []).map(mapFile)
  } catch {
    statsRows.value = []
  }
}

onMounted(async () => {
  await Promise.all([loadFiles(), loadStats()])
})

const stats = computed(() => {
  const rows = statsRows.value
  const parsed = rows.filter((item) => item.parseStatus === 'parsed').length
  const chunks = rows.reduce((sum, item) => sum + (Number(item.chunks) || 0), 0)
  const totalCount = total.value || rows.length
  return {
    total: totalCount,
    parsed,
    chunks,
    pending: Math.max(0, totalCount - parsed),
  }
})

const pageItems = computed(() => files)

watch(keyword, () => {
  page.value = 1
  loadFiles()
})

watch([page, pageSize], () => {
  loadFiles()
})

/* ---------------- 行内操作 ---------------- */

const syncingId = ref(0)
const syncOpen = ref(false)
const syncTarget = ref(null)
const syncLoading = ref(false)
const syncError = ref('')
const syncOptionsError = ref('')
const syncModels = reactive({ llm_models: [], vlm_models: [] })
let syncOptionsRequestId = 0
const syncForm = reactive({
  llm: '',
  vlm: '',
  rebuild: false,
  thinking: false,
  temperature: 0.6,
  chunk_size: 3000,
  split_size: 300,
  overlap: 30,
  type_: ['file.wiki', 'file.text'],
})
const syncTypes = [
  { value: 'file.wiki', label: 'Wiki 摘要' },
  { value: 'file.text', label: '正文' },
  { value: 'file.image', label: '图片' },
  { value: 'file.table', label: '表格' },
]

async function loadSyncOptions() {
  const requestId = ++syncOptionsRequestId
  syncLoading.value = true
  syncOptionsError.value = ''
  try {
    const models = await listModels()
    if (requestId !== syncOptionsRequestId || !syncOpen.value) return
    syncModels.llm_models = models.filter(item => item.type === 'llm')
    syncModels.vlm_models = models.filter(item => item.type === 'vlm')
    if (!syncModels.llm_models.some(item => item.name === syncForm.llm)) {
      syncForm.llm = syncModels.llm_models[0]?.name || ''
    }
    if (syncForm.vlm && !syncModels.vlm_models.some(item => item.name === syncForm.vlm)) {
      syncForm.vlm = ''
    }
    if (!syncForm.llm) syncOptionsError.value = '当前服务未配置内容提取模型'
  } catch (error) {
    if (requestId === syncOptionsRequestId && syncOpen.value) {
      syncOptionsError.value = error.message || '模型配置加载失败'
    }
  } finally {
    if (requestId === syncOptionsRequestId) syncLoading.value = false
  }
}

function openSync(file) {
  if (syncingId.value) return
  syncTarget.value = file
  Object.assign(syncForm, {
    llm: '', vlm: '', rebuild: false, thinking: false, temperature: 0.6,
    chunk_size: 3000, split_size: 300, overlap: 30,
    type_: ['file.wiki', 'file.text'],
  })
  syncError.value = ''
  syncModels.llm_models = []
  syncModels.vlm_models = []
  syncOpen.value = true
  loadSyncOptions()
}

watch(syncOpen, open => {
  if (!open) {
    syncOptionsRequestId += 1
    syncLoading.value = false
  }
})

async function doSync() {
  if (syncingId.value || !syncTarget.value || syncLoading.value || syncOptionsError.value) return
  syncError.value = ''
  if (!syncModels.llm_models.some(item => item.name === syncForm.llm)) {
    syncError.value = '请选择内容提取模型'
    return
  }
  if (syncForm.vlm && !syncModels.vlm_models.some(item => item.name === syncForm.vlm)) {
    syncError.value = '请选择有效的图片识别模型'
    return
  }
  if (!syncForm.type_.length) {
    syncError.value = '请至少选择一种提取内容'
    return
  }
  const chunkSize = Number(syncForm.chunk_size)
  const splitSize = Number(syncForm.split_size)
  const overlap = Number(syncForm.overlap)
  const temperature = Number(syncForm.temperature)
  if (!Number.isInteger(chunkSize) || chunkSize <= 0 || !Number.isInteger(splitSize) || splitSize <= 0) {
    syncError.value = '父片段长度和子片段长度必须是正整数'
    return
  }
  if (syncForm.overlap === '' || !Number.isInteger(overlap) || overlap < 0 || overlap >= splitSize) {
    syncError.value = '重叠长度必须是非负整数，且小于子片段长度'
    return
  }
  if (syncForm.temperature === '' || !Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
    syncError.value = '温度必须在 0 到 2 之间'
    return
  }
  const file = syncTarget.value
  syncingId.value = file.id
  try {
    await createTask({
      name: `同步：${file.name}`,
      type: 'file.sync',
      data: {
        file_id: file.id,
        llm: syncForm.llm,
        vlm: syncForm.vlm,
        vector: 'kb',
        rebuild: Boolean(syncForm.rebuild),
        thinking: Boolean(syncForm.thinking),
        temperature,
        chunk_size: chunkSize,
        split_size: splitSize,
        overlap,
        type_: [...syncForm.type_],
      },
      remark: '知识管理列表手动触发',
    })
    syncOpen.value = false
    toast.success('已创建同步任务，可在任务管理中查看进度')
  } catch (error) {
    syncError.value = error.message || '创建同步任务失败'
    if (!syncOpen.value) toast.error(syncError.value)
  } finally {
    syncingId.value = 0
  }
}

const deleteTarget = ref(null)
const confirmOpen = ref(false)
const deleting = ref(false)

function openDelete(file) {
  deleteTarget.value = file
  confirmOpen.value = true
}

async function doDelete() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await deleteFileApi(deleteTarget.value.id)
    if (detailOpen.value && current.value?.id === deleteTarget.value.id) detailOpen.value = false
    toast.success('文档已删除')
    confirmOpen.value = false
    await Promise.all([loadFiles(), loadStats()])
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    deleting.value = false
  }
}

/* ---------------- 详情抽屉 ---------------- */

const detailOpen = ref(false)
const current = ref(null)
const downloading = ref(false)
const currentChunks = ref([])
const chunksLoading = ref(false)
const chunksError = ref('')
let chunksRequestId = 0

onBeforeUnmount(() => {
  syncOptionsRequestId += 1
  chunksRequestId += 1
})

function openDetail(file) {
  current.value = file
  detailOpen.value = true
  loadChunks()
}

async function doDownload() {
  if (!current.value || downloading.value) return
  downloading.value = true
  try {
    await downloadFileApi(current.value)
  } catch (error) {
    toast.error(error.message || '下载失败')
  } finally {
    downloading.value = false
  }
}

async function loadChunks() {
  if (!current.value || !detailOpen.value) return
  const requestId = ++chunksRequestId
  const fileId = current.value.id
  currentChunks.value = []
  chunksError.value = ''
  chunksLoading.value = true
  try {
    const data = await listFileChunks(fileId)
    if (requestId !== chunksRequestId || !detailOpen.value) return
    currentChunks.value = (data?.list || []).map((row, index) => ({
      id: String(row.chunk_id),
      index: index + 1,
      keyword: Array.isArray(row.keyword) ? row.keyword.join('、') : String(row.keyword || ''),
      text: String(row.text || ''),
    }))
  } catch (error) {
    if (requestId !== chunksRequestId || !detailOpen.value) return
    chunksError.value = error.message || '未知错误'
  } finally {
    if (requestId === chunksRequestId) chunksLoading.value = false
  }
}

watch(detailOpen, (open) => {
  if (!open) {
    chunksRequestId += 1
    chunksLoading.value = false
  }
})

/* ---------------- 上传 ---------------- */

const uploadOpen = ref(false)
const uploadInput = ref(null)
const dragOver = ref(false)
const uploading = ref(false)
const selectedFile = ref(null)
const upload = reactive({ name: '', ext: '', remark: '', progress: 0 })
const acceptedExtensions = ['pdf', 'docx', 'xlsx', 'pptx', 'md', 'markdown', 'txt', 'jpg', 'jpeg', 'png']

function openUpload() {
  Object.assign(upload, { name: '', ext: '', remark: '', progress: 0 })
  selectedFile.value = null
  dragOver.value = false
  uploadOpen.value = true
}

function pickFile(files_) {
  const file = files_?.[0]
  if (!file) return
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  if (!acceptedExtensions.includes(ext)) {
    toast.error(ext === 'csv' ? '暂不支持 CSV 文件' : '不支持该文件格式，请选择下方列出的格式')
    return
  }
  if (file.size > 50 * 1024 * 1024) {
    toast.error('单个文件不能超过 50 MB')
    return
  }
  selectedFile.value = file
  upload.name = file.name
  upload.ext = ext
  dragOver.value = false
}

function onDrop(event) {
  dragOver.value = false
  pickFile(event.dataTransfer?.files)
}

async function doUpload() {
  if (!selectedFile.value) {
    toast.error('请先选择文件')
    return
  }
  uploading.value = true
  upload.progress = 6
  const timer = setInterval(() => {
    if (upload.progress < 92) upload.progress = Math.min(92, upload.progress + Math.random() * 14)
  }, 140)
  try {
    const baseName = upload.name
      .trim()
      .replace(/\.(pdf|docx|xlsx|pptx|md|markdown|txt|jpe?g|png)$/i, '')
    await uploadFileApi({
      file: selectedFile.value,
      name: baseName,
      remark: upload.remark.trim(),
    })
    clearInterval(timer)
    upload.progress = 100
    toast.success('文档上传成功，可点击“同步”处理文档')
    uploadOpen.value = false
    await Promise.all([loadFiles(), loadStats()])
  } catch (error) {
    clearInterval(timer)
    toast.error(error.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function refresh() {
  await Promise.all([loadFiles(), loadStats()])
  toast.info('已刷新文档列表')
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">知识管理</h1>
        <p class="page-desc">上传业务文档，同步完成后即可用于知识问答。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" @click="refresh">
          <AppIcon name="refresh" :size="15" />
          刷新
        </button>
        <button class="btn btn-primary" type="button" @click="openUpload">
          <AppIcon name="upload" :size="15" />
          上传文档
        </button>
      </div>
    </div>

    <div class="stat-grid stat-grid-three">
      <StatCard label="文档总数" :value="stats.total" unit="份" :hint="`待处理 ${stats.pending} 份`" icon="file" />
      <StatCard
        label="已解析"
        :value="stats.parsed"
        unit="份"
        :hint="`覆盖率 ${Math.round((stats.parsed / Math.max(1, stats.total)) * 100)}%`"
        icon="checkCircle"
        tone="blue"
      />
      <StatCard label="知识片段" :value="stats.chunks.toLocaleString()" unit="个" hint="用于知识召回" icon="database" tone="violet" />
    </div>

    <div class="card knowledge-card">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="keyword" class="input search-input" type="search" placeholder="搜索文档名" />
        </div>
        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ total }} 份文档</span>
      </div>

      <div class="table-wrap">
        <table class="data-table knowledge-table">
          <thead>
            <tr>
              <th>名称</th>
              <th class="hide-sm">创建者</th>
              <th class="col-time">创建时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="file in pageItems" :key="file.id">
              <td>
                <div class="file-cell">
                  <span class="file-badge" :class="file.ext">{{ (file.ext || 'doc').toUpperCase() }}</span>
                  <button class="file-name" type="button" :title="file.name" @click="openDetail(file)">
                    {{ file.name }}
                  </button>
                </div>
              </td>
              <td class="hide-sm">
                <span class="owner-cell">
                  <span class="owner-avatar">{{ (file.owner || '?').slice(0, 1) }}</span>
                  <span class="owner-name">{{ file.owner || '—' }}</span>
                </span>
              </td>
              <td class="col-time muted">{{ formatDateTime(file.createdAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button
                    class="row-btn"
                    type="button"
                    :title="syncingId === file.id ? '同步中…' : '同步'"
                    :aria-label="`同步 ${file.name}`"
                    :disabled="Boolean(syncingId)"
                    @click="openSync(file)"
                  >
                    {{ syncingId === file.id ? '同步中…' : '同步' }}
                  </button>
                  <button
                    class="row-btn danger"
                    type="button"
                    title="删除文档"
                    :aria-label="`删除 ${file.name}`"
                    @click="openDelete(file)"
                  >
                    删除
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!pageItems.length">
              <td colspan="4">
                <EmptyState title="没有找到文档" desc="调整筛选条件，或上传一份新的业务文档。" icon="folder">
                  <button class="btn btn-ghost btn-sm" type="button" @click="openUpload">上传文档</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar v-model:page="page" v-model:page-size="pageSize" :total="total" />
    </div>

    <BaseModal
      v-model:open="syncOpen"
      title="同步选项"
      :subtitle="syncTarget ? `文件：${syncTarget.name}` : ''"
      :close-on-mask="!syncingId"
      width="660px"
    >
      <div class="form-stack">
        <p v-if="syncLoading" class="field-hint" role="status">正在读取模型配置…</p>
        <div v-if="syncOptionsError" class="sync-options-error" role="alert">
          <span class="field-error">{{ syncOptionsError }}</span>
          <button class="btn btn-ghost btn-sm" type="button" :disabled="syncLoading" @click="loadSyncOptions">重试</button>
        </div>
        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="sync-llm">内容提取模型<span class="req">*</span></label>
            <select id="sync-llm" v-model="syncForm.llm" class="select" :disabled="syncLoading || Boolean(syncingId)">
              <option value="" disabled>请选择模型</option>
              <option v-for="item in syncModels.llm_models" :key="item.name" :value="item.name">{{ item.model || item.name }}</option>
            </select>
            <span class="field-hint">用于提取 Wiki、图片和表格名称。</span>
          </div>
          <div class="field">
            <label class="field-label" for="sync-vlm">图片识别模型</label>
            <select id="sync-vlm" v-model="syncForm.vlm" class="select" :disabled="syncLoading || Boolean(syncingId)">
              <option value="">不识别图片内容</option>
              <option v-for="item in syncModels.vlm_models" :key="item.name" :value="item.name">{{ item.model || item.name }}</option>
            </select>
            <span class="field-hint">用于识别图片中的文字和内容。</span>
          </div>
        </div>
        <fieldset class="sync-extract-types" :disabled="Boolean(syncingId)">
          <legend class="field-label">提取内容</legend>
          <div class="sync-type-options">
            <label v-for="item in syncTypes" :key="item.value" class="sync-type-option">
              <input v-model="syncForm.type_" type="checkbox" :value="item.value" />{{ item.label }}
            </label>
          </div>
        </fieldset>
        <div class="field">
          <label class="switch">
            <input v-model="syncForm.rebuild" type="checkbox" :disabled="Boolean(syncingId)" />
            <span class="switch-track"></span>重新解析文件
          </label>
          <span class="field-hint">开启后重新读取原文件。更换图片识别模型时，请同时开启此选项。</span>
        </div>
        <details class="sync-advanced">
          <summary>高级选项</summary>
          <div class="form-stack">
            <div class="form-grid">
              <div class="field"><label class="field-label" for="sync-chunk-size">父片段长度（字符）</label><input id="sync-chunk-size" v-model.number="syncForm.chunk_size" class="input" type="number" min="1" step="1" :disabled="Boolean(syncingId)" /></div>
              <div class="field"><label class="field-label" for="sync-split-size">子片段长度（字符）</label><input id="sync-split-size" v-model.number="syncForm.split_size" class="input" type="number" min="1" step="1" :disabled="Boolean(syncingId)" /></div>
              <div class="field"><label class="field-label" for="sync-overlap">重叠长度（字符）</label><input id="sync-overlap" v-model.number="syncForm.overlap" class="input" type="number" min="0" :max="Math.max(0, Number(syncForm.split_size) - 1)" step="1" :disabled="Boolean(syncingId)" /></div>
              <div class="field"><label class="field-label" for="sync-temperature">温度</label><input id="sync-temperature" v-model.number="syncForm.temperature" class="input" type="number" min="0" max="2" step="0.1" :disabled="Boolean(syncingId)" /></div>
            </div>
            <label class="switch"><input v-model="syncForm.thinking" type="checkbox" :disabled="Boolean(syncingId)" /><span class="switch-track"></span>启用思考模式</label>
          </div>
        </details>
        <p v-if="syncError" class="field-error" role="alert">{{ syncError }}</p>
      </div>
      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="Boolean(syncingId)" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="Boolean(syncingId) || syncLoading || Boolean(syncOptionsError)" @click="doSync">{{ syncingId ? '提交中…' : '开始同步' }}</button>
      </template>
    </BaseModal>

    <!-- 上传 -->
    <BaseModal
      v-model:open="uploadOpen"
      title="上传文档"
      subtitle="支持 PDF、DOCX、XLSX、PPTX、Markdown、TXT 和图片，单个文件不超过 50 MB。"
      width="560px"
    >
      <div class="form-stack">
        <div
          class="dropzone"
          :class="{ over: dragOver, filled: upload.name }"
          @dragenter.prevent="dragOver = true"
          @dragover.prevent="dragOver = true"
          @dragleave.prevent="dragOver = false"
          @drop.prevent="onDrop"
          @click="uploadInput?.click()"
        >
          <input ref="uploadInput" class="sr-only" type="file" :accept="acceptedExtensions.map(ext => `.${ext}`).join(',')" @change="pickFile($event.target.files)" />
          <template v-if="upload.name">
            <span class="file-mark" :class="upload.ext">{{ upload.ext }}</span>
            <div class="dropzone-text">
              <strong>{{ upload.name }}</strong>
              <span>已选择文件 · 点击可重新选择</span>
            </div>
            <AppIcon name="checkCircle" :size="18" class="dropzone-check" />
          </template>
          <template v-else>
            <span class="dropzone-icon">
              <AppIcon name="cloudUpload" :size="22" />
            </span>
            <div class="dropzone-hint">
              <strong>拖拽文件到此处，或点击选择</strong>
              <span class="muted">支持 PDF / DOCX / XLSX / PPTX / MD / TXT / JPG / PNG</span>
            </div>
          </template>
        </div>

        <div class="field">
          <label class="field-label" for="file-name">文档名称</label>
          <input id="file-name" v-model="upload.name" class="input" type="text" placeholder="默认使用文件名" />
        </div>

        <div class="field">
          <label class="field-label" for="file-remark">备注</label>
          <textarea id="file-remark" v-model="upload.remark" class="textarea" rows="2" placeholder="来源、用途或负责人"></textarea>
        </div>

        <div v-if="uploading" class="upload-progress">
          <div class="progress">
            <span :style="{ width: `${upload.progress}%` }"></span>
          </div>
          <span class="mono">{{ Math.round(upload.progress) }}%</span>
        </div>
      </div>

      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="uploading" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="uploading || !upload.name" @click="doUpload">
          {{ uploading ? '上传中…' : '上传并入库' }}
        </button>
      </template>
    </BaseModal>

    <!-- 详情 -->
    <BaseDrawer v-model:open="detailOpen" :title="current?.name || ''" :subtitle="current ? `#${current.id} · ${current.owner}` : ''" width="580px">
      <template v-if="current">
        <div class="detail-section">
          <div class="detail-heading">基础信息</div>
          <dl class="detail-grid">
            <dt>文件 ID</dt>
            <dd class="mono">{{ current.id }}</dd>
            <dt>MD5</dt>
            <dd class="mono">{{ current.md5 }}</dd>
            <dt>格式 / 类别</dt>
            <dd>{{ current.ext.toUpperCase() }} · {{ current.type === 'kb' ? '知识库' : '对话附件' }}</dd>
            <dt>解析状态</dt>
            <dd><StatusBadge :tone="PARSE_STATUS[current.parseStatus].tone">{{ PARSE_STATUS[current.parseStatus].label }}</StatusBadge></dd>
            <dt>片段数量</dt>
            <dd>{{ current.chunks || 0 }} 个</dd>
            <dt>上传时间</dt>
            <dd>{{ formatDateTime(current.createdAt) }}</dd>
            <dt>更新时间</dt>
            <dd>{{ formatDateTime(current.updatedAt) }}</dd>
            <dt>备注</dt>
            <dd>{{ current.remark || '—' }}</dd>
          </dl>
        </div>

        <div v-if="current.wiki" class="detail-section">
          <div class="detail-heading">Wiki 摘要</div>
          <div class="wiki-box">{{ current.wiki }}</div>
        </div>

        <div class="detail-section">
          <div class="detail-heading">
            父级片段
            <span v-if="!chunksLoading && !chunksError" class="muted">共 {{ currentChunks.length }} 个</span>
          </div>
          <div v-if="chunksLoading" class="chunk-state" role="status">正在加载片段…</div>
          <EmptyState v-else-if="chunksError" title="片段加载失败" :desc="chunksError" icon="file">
            <button class="btn btn-ghost btn-sm" type="button" @click="loadChunks">重试</button>
          </EmptyState>
          <EmptyState v-else-if="!currentChunks.length" title="暂无片段" desc="文档尚未生成片段，请同步完成后重新查看。" icon="file" />
          <div v-else class="chunk-list">
            <article v-for="chunk in currentChunks" :key="chunk.id" class="chunk-item">
              <div class="chunk-top">
                <span class="chunk-index">#{{ chunk.index }}</span>
                <span class="chunk-keyword" :title="chunk.keyword">{{ chunk.keyword || '正文片段' }}</span>
              </div>
              <FileMarkdown class="chunk-text" :text="chunk.text || '此片段没有正文内容。'" />
            </article>
          </div>
        </div>
      </template>

      <template #footer>
        <button class="btn btn-quiet btn-sm" type="button" :disabled="!current || downloading" @click="doDownload">
          <AppIcon name="download" :size="14" />
          {{ downloading ? '下载中…' : '下载' }}
        </button>
      </template>
    </BaseDrawer>

    <ConfirmDialog
      v-model:open="confirmOpen"
      title="删除文档"
      :message="`确定删除《${deleteTarget?.name || ''}》吗？关联的 ${deleteTarget?.chunks || 0} 个片段与向量数据将一并清理。`"
      confirm-text="删除"
      :loading="deleting"
      @confirm="doDelete"
    />
  </div>
</template>

<style scoped>
.sync-extract-types {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.sync-type-options {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 20px;
  margin-top: 8px;
}

.sync-type-option {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sync-advanced summary {
  color: var(--ink-500);
  cursor: pointer;
}

.sync-advanced > .form-stack {
  margin-top: 14px;
}

.sync-options-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.knowledge-card {
  margin-top: 16px;
  overflow: hidden;
  border-radius: 16px;
  box-shadow: 0 14px 34px rgba(23, 43, 77, 0.06);
}

.knowledge-card .toolbar {
  padding: 16px 18px;
  border-bottom: 1px solid var(--line);
  background: linear-gradient(180deg, #ffffff 0%, #fbfcfe 100%);
}

.knowledge-table thead th {
  padding: 8px 16px;
  background: #f7f9fc;
  color: var(--ink-400);
  font-size: 11px;
  letter-spacing: 0.06em;
  text-align: left;
  text-transform: uppercase;
}

.knowledge-table tbody td {
  padding: 7px 16px;
  vertical-align: middle;
  border-bottom: 1px dashed #e8eef7;
}

.knowledge-table tbody tr {
  transition: background 0.16s ease;
}

.knowledge-table tbody tr:hover {
  background: #f7faff;
}

.knowledge-table tbody tr:last-child td {
  border-bottom: 0;
}

.col-time {
  width: 176px;
  text-align: left;
}

.knowledge-table .col-actions {
  width: 136px;
}

.file-cell {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.file-badge {
  display: grid;
  width: 30px;
  height: 30px;
  flex: none;
  place-items: center;
  border-radius: 8px;
  background: linear-gradient(135deg, #8aa4c8, #5f7ea8);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.18);
  color: #fff;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.02em;
}

.file-badge.docx {
  background: linear-gradient(135deg, #5b8def, #3564c7);
}

.file-badge.pdf {
  background: linear-gradient(135deg, #f07575, #d64545);
}

.file-badge.xlsx {
  background: linear-gradient(135deg, #4cbf8b, #2b9c69);
}

.file-badge.pptx {
  background: linear-gradient(135deg, #f0a35e, #d97d2b);
}

.file-badge.md,
.file-badge.txt {
  background: linear-gradient(135deg, #8b9bb4, #66788f);
}

.file-name {
  overflow: hidden;
  max-width: 100%;
  color: var(--ink-800);
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-name:hover {
  color: #2f6fd0;
}

.owner-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.owner-avatar {
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  border-radius: 50%;
  background: linear-gradient(135deg, #e6efff, #cfdefa);
  color: #3b5bdb;
  font-size: 11px;
  font-weight: 700;
}

.owner-name {
  color: var(--ink-500);
}

.row-actions {
  display: flex;
  justify-content: flex-start;
  gap: 6px;
}

.row-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  height: 24px;
  padding: 0 7px;
  border: 1px solid var(--teal-700);
  border-radius: 4px;
  background: var(--teal-700);
  box-shadow: 0 2px 4px rgba(9, 88, 217, 0.16);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.row-btn:hover:not(:disabled) {
  border-color: #003eb3;
  background: #003eb3;
  box-shadow: 0 3px 6px rgba(9, 88, 217, 0.24);
}

.row-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.row-btn.danger:hover:not(:disabled) {
  border-color: var(--red-500);
  background: var(--red-100);
  box-shadow: 0 2px 4px rgba(169, 75, 67, 0.12);
}

.row-btn.danger {
  border-color: #e7b7b2;
  background: #fff4f2;
  box-shadow: none;
  color: var(--red-600);
}

.filter-select {
  width: 122px;
  height: 34px;
  font-size: 12.5px;
}

.col-check {
  width: 44px;
  padding-right: 0 !important;
}

.checkbox {
  width: 14px;
  height: 14px;
  accent-color: var(--teal-600);
  cursor: pointer;
}

.selection-tip {
  color: var(--teal-700);
  font-size: 12px;
  font-weight: 600;
}

.file-name {
  overflow: hidden;
  max-width: 340px;
  color: var(--ink-900);
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-name:hover {
  color: var(--teal-700);
}

/* 上传 */
.dropzone {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px;
  border: 1.5px dashed var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface-2);
  cursor: pointer;
  transition: border-color 0.16s var(--ease), background 0.16s var(--ease);
}

.dropzone:hover,
.dropzone.over {
  border-color: var(--teal-500);
  background: var(--teal-050);
}

.dropzone.filled {
  border-style: solid;
  border-color: #cfe4df;
  background: #fff;
}

.dropzone-icon {
  display: grid;
  width: 40px;
  height: 40px;
  flex: none;
  place-items: center;
  border-radius: 12px;
  color: var(--teal-600);
  background: var(--teal-100);
}

.dropzone-hint {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.dropzone-hint strong {
  display: block;
  font-size: 12.5px;
  color: var(--ink-900);
}

.dropzone-hint span {
  font-size: 11.5px;
}

.dropzone-text span {
  color: var(--ink-400);
  font-size: 11.5px;
}

.dropzone-check {
  margin-left: auto;
  color: var(--green-500);
}

.upload-progress {
  display: flex;
  align-items: center;
  gap: 10px;
}

.upload-progress .progress {
  flex: 1;
}

.upload-progress .mono {
  color: var(--ink-400);
  font-size: 11px;
}

/* 详情 */
.detail-section + .detail-section {
  margin-top: 22px;
}

.detail-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  color: var(--ink-900);
  font-size: 12.5px;
  font-weight: 700;
}

.detail-heading .muted {
  font-weight: 500;
  font-size: 11px;
}

.wiki-box {
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
  color: var(--ink-500);
  font-size: 12px;
  line-height: 1.85;
  white-space: pre-wrap;
}

.chunk-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.chunk-item {
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fff;
}

.chunk-top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}

.chunk-index {
  color: var(--teal-600);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.chunk-keyword {
  overflow: hidden;
  flex: 1;
  color: var(--ink-700);
  font-size: 11.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chunk-state {
  padding: 24px 12px;
  color: var(--ink-400);
  text-align: center;
  font-size: 12px;
}

.chunk-text {
  color: var(--ink-700);
  font-size: 12px;
  line-height: 1.85;
  overflow-wrap: anywhere;
}

.chunk-text :deep(h1),
.chunk-text :deep(h2),
.chunk-text :deep(h3),
.chunk-text :deep(h4),
.chunk-text :deep(h5),
.chunk-text :deep(h6) {
  margin: 16px 0 8px;
  color: var(--ink-900);
  line-height: 1.5;
}

.chunk-text :deep(h1) { font-size: 1.5em; }
.chunk-text :deep(h2) { font-size: 1.3em; }
.chunk-text :deep(h3) { font-size: 1.15em; }
.chunk-text :deep(h4),
.chunk-text :deep(h5),
.chunk-text :deep(h6) { font-size: 1em; }

.chunk-text :deep(p),
.chunk-text :deep(ul),
.chunk-text :deep(ol) {
  margin: 0 0 10px;
}

.chunk-text :deep(ul),
.chunk-text :deep(ol) {
  padding-left: 22px;
}

.chunk-text :deep(ul) { list-style: disc; }
.chunk-text :deep(ol) { list-style: decimal; }

.chunk-text :deep(blockquote) {
  margin: 10px 0;
  padding: 8px 12px;
  border-left: 3px solid var(--line);
  color: var(--ink-500);
  background: var(--surface-2);
}

.chunk-text :deep(code) {
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--surface-3);
  font-family: var(--font-mono);
  font-size: 0.9em;
}

.chunk-text :deep(pre) {
  margin: 10px 0;
  padding: 10px 12px;
  overflow-x: auto;
  border-radius: 8px;
  background: var(--surface-2);
  white-space: pre;
  overflow-wrap: normal;
}

.chunk-text :deep(pre code) {
  padding: 0;
  background: none;
}

.chunk-text :deep(table) {
  display: block;
  margin: 10px 0;
  overflow-x: auto;
}

.chunk-text :deep(th),
.chunk-text :deep(td) {
  padding: 6px 10px;
  border: 1px solid var(--line);
  text-align: left;
}

.chunk-text :deep(th) { background: var(--surface-2); }
.chunk-text :deep(a) { text-decoration: underline; }

.chunk-text :deep(img) {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 10px 0;
}

.chunk-text :deep(hr) {
  margin: 14px 0;
  border: 0;
  border-top: 1px solid var(--line);
}

.chunk-text :deep(> :first-child) { margin-top: 0; }
.chunk-text :deep(> :last-child) { margin-bottom: 0; }

@media (max-width: 760px) {
  .filter-select {
    width: 100%;
  }
}
</style>
