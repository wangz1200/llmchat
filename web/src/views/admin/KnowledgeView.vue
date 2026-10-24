<script setup>
import { computed, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseDrawer from '@/components/BaseDrawer.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useToast } from '@/composables/useToast'
import {
  chunksOf,
  createFile,
  deleteFile,
  fileStats,
  files,
  parseFile,
  PARSE_STATUS,
  syncFile,
  syncFiles,
  VECTOR_STATUS,
} from '@/mock/db'
import { formatBytes, formatDateTime, relativeTime } from '@/utils/format'

const toast = useToast()

const keyword = ref('')
const ext = ref('all')
const status = ref('all')
const page = ref(1)
const pageSize = ref(10)
const selected = ref([])

const stats = computed(() => fileStats())

const filtered = computed(() => {
  const word = keyword.value.trim().toLowerCase()
  return files.filter((item) => {
    if (ext.value !== 'all' && item.ext !== ext.value) return false
    if (status.value !== 'all' && item.parseStatus !== status.value) return false
    if (!word) return true
    return [item.name, item.owner].some((field) => String(field).toLowerCase().includes(word))
  })
})

const pageItems = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

const allSelected = computed(
  () => pageItems.value.length > 0 && pageItems.value.every((item) => selected.value.includes(item.id))
)

watch([keyword, ext, status], () => {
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

function toggleAll() {
  const ids = pageItems.value.map((item) => item.id)
  if (allSelected.value) {
    selected.value = selected.value.filter((id) => !ids.includes(id))
  } else {
    selected.value = [...new Set([...selected.value, ...ids])]
  }
}

function toggleOne(id) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((item) => item !== id)
    : [...selected.value, id]
}

/* ---------------- 行内操作 ---------------- */

const parsingId = ref(0)
const syncingId = ref(0)

async function doParse(file) {
  parsingId.value = file.id
  try {
    await parseFile(file.id)
    toast.success(`《${file.base}》解析完成，共生成 ${file.chunks} 个片段`)
  } catch (error) {
    toast.error(error.message || '解析失败')
  } finally {
    parsingId.value = 0
  }
}

async function doSync(file) {
  syncingId.value = file.id
  try {
    await syncFile(file.id)
    toast.success('已创建向量同步任务，可在任务管理中查看进度')
  } catch (error) {
    toast.error(error.message || '同步失败')
  } finally {
    syncingId.value = 0
  }
}

async function doBatchSync() {
  if (!selected.value.length) return
  try {
    await syncFiles(selected.value)
    toast.success(`已为 ${selected.value.length} 个文档创建同步任务`)
    selected.value = []
  } catch (error) {
    toast.error(error.message || '批量同步失败')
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
    await deleteFile(deleteTarget.value.id)
    if (detailOpen.value && current.value?.id === deleteTarget.value.id) detailOpen.value = false
    selected.value = selected.value.filter((id) => id !== deleteTarget.value.id)
    toast.success('文档已删除')
    confirmOpen.value = false
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    deleting.value = false
  }
}

/* ---------------- 详情抽屉 ---------------- */

const detailOpen = ref(false)
const current = ref(null)

function openDetail(file) {
  current.value = file
  detailOpen.value = true
}

const currentChunks = computed(() => (current.value ? chunksOf(current.value) : []))

/* ---------------- 上传 ---------------- */

const uploadOpen = ref(false)
const uploadInput = ref(null)
const dragOver = ref(false)
const uploading = ref(false)
const upload = reactive({ name: '', ext: '', size: 0, type: 'kb', remark: '', progress: 0 })

function openUpload() {
  Object.assign(upload, { name: '', ext: '', size: 0, type: 'kb', remark: '', progress: 0 })
  dragOver.value = false
  uploadOpen.value = true
}

function pickFile(files_) {
  const file = files_?.[0]
  if (!file) return
  if (file.size > 50 * 1024 * 1024) {
    toast.error('单个文件不能超过 50 MB')
    return
  }
  upload.name = file.name
  upload.size = file.size
  upload.ext = (file.name.split('.').pop() || '').toLowerCase()
  dragOver.value = false
}

function onDrop(event) {
  dragOver.value = false
  pickFile(event.dataTransfer?.files)
}

async function doUpload() {
  if (!upload.name.trim()) {
    toast.error('请先选择文件')
    return
  }
  uploading.value = true
  upload.progress = 6
  const timer = setInterval(() => {
    if (upload.progress < 92) upload.progress = Math.min(92, upload.progress + Math.random() * 14)
  }, 140)
  try {
    await createFile({
      name: upload.name.trim(),
      ext: upload.ext,
      size: upload.size,
      type: upload.type,
      remark: upload.remark.trim(),
    })
    clearInterval(timer)
    upload.progress = 100
    await new Promise((resolve) => setTimeout(resolve, 320))
    toast.success('文档上传成功，等待解析')
    uploadOpen.value = false
  } catch (error) {
    clearInterval(timer)
    toast.error(error.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

function refresh() {
  toast.info('已刷新文档列表')
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">知识管理</h1>
        <p class="page-desc">上传业务文档，完成解析与向量化后即可被问答检索。字段与后端 file / file_chunk 表对齐。</p>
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

    <div class="stat-grid">
      <StatCard label="文档总数" :value="stats.total" unit="份" :hint="`待处理 ${stats.pending} 份`" icon="file" />
      <StatCard
        label="已解析"
        :value="stats.parsed"
        unit="份"
        :hint="`覆盖率 ${Math.round((stats.parsed / Math.max(1, stats.total)) * 100)}%`"
        icon="checkCircle"
        tone="blue"
      />
      <StatCard label="知识片段" :value="stats.chunks.toLocaleString()" unit="个" hint="用于向量召回" icon="database" tone="violet" />
      <StatCard label="存储占用" :value="formatBytes(stats.size)" :hint="`已向量化 ${stats.synced} 份`" icon="folder" tone="amber" />
    </div>

    <div class="card knowledge-card">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="keyword" class="input search-input" type="search" placeholder="搜索文档名 / 上传人" />
        </div>
        <select v-model="ext" class="select filter-select" aria-label="按格式筛选">
          <option value="all">全部格式</option>
          <option value="pdf">PDF</option>
          <option value="docx">Word</option>
          <option value="xlsx">Excel</option>
          <option value="md">Markdown</option>
          <option value="txt">TXT</option>
          <option value="csv">CSV</option>
        </select>
        <select v-model="status" class="select filter-select" aria-label="按解析状态筛选">
          <option value="all">全部状态</option>
          <option value="parsed">已解析</option>
          <option value="parsing">解析中</option>
          <option value="pending">待解析</option>
          <option value="failed">解析失败</option>
        </select>

        <template v-if="selected.length">
          <span class="selection-tip">已选 {{ selected.length }} 项</span>
          <button class="btn btn-accent btn-sm" type="button" @click="doBatchSync">
            <AppIcon name="refresh" :size="14" />
            批量同步
          </button>
          <button class="btn btn-quiet btn-sm" type="button" @click="selected = []">取消选择</button>
        </template>

        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ filtered.length }} 份文档</span>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th class="col-check">
                <input class="checkbox" type="checkbox" :checked="allSelected" aria-label="全选" @change="toggleAll" />
              </th>
              <th>文档</th>
              <th class="hide-sm">类别</th>
              <th class="num">片段</th>
              <th>解析</th>
              <th>向量</th>
              <th class="num hide-sm">大小</th>
              <th class="hide-sm">上传人</th>
              <th class="hide-sm">更新时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="file in pageItems" :key="file.id">
              <td class="col-check">
                <input
                  class="checkbox"
                  type="checkbox"
                  :checked="selected.includes(file.id)"
                  :aria-label="`选择 ${file.name}`"
                  @change="toggleOne(file.id)"
                />
              </td>
              <td>
                <div class="cell-file">
                  <span class="file-mark" :class="file.ext">{{ file.ext }}</span>
                  <div class="cell-stack">
                    <button class="file-name" type="button" @click="openDetail(file)">{{ file.name }}</button>
                    <span class="cell-sub mono">#{{ file.id }} · {{ file.md5.slice(0, 8) }}</span>
                  </div>
                </div>
              </td>
              <td class="hide-sm">
                <StatusBadge :tone="file.type === 'kb' ? 'teal' : 'gray'" :dot="false">
                  {{ file.type === 'kb' ? '知识库' : '对话附件' }}
                </StatusBadge>
              </td>
              <td class="num">{{ file.chunks || '—' }}</td>
              <td>
                <StatusBadge :tone="PARSE_STATUS[file.parseStatus].tone">
                  {{ PARSE_STATUS[file.parseStatus].label }}
                </StatusBadge>
              </td>
              <td>
                <StatusBadge :tone="VECTOR_STATUS[file.vectorStatus].tone">
                  {{ VECTOR_STATUS[file.vectorStatus].label }}
                </StatusBadge>
              </td>
              <td class="num muted hide-sm">{{ formatBytes(file.size) }}</td>
              <td class="muted hide-sm">{{ file.owner }}</td>
              <td class="muted hide-sm" :title="formatDateTime(file.updatedAt)">{{ relativeTime(file.updatedAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button
                    class="icon-btn"
                    type="button"
                    title="解析文档"
                    :disabled="parsingId === file.id"
                    @click="doParse(file)"
                  >
                    <AppIcon name="play" :size="14" />
                  </button>
                  <button
                    class="icon-btn"
                    type="button"
                    title="同步向量"
                    :disabled="syncingId === file.id"
                    @click="doSync(file)"
                  >
                    <AppIcon name="refresh" :size="14" />
                  </button>
                  <button class="icon-btn" type="button" title="查看详情" @click="openDetail(file)">
                    <AppIcon name="eye" :size="15" />
                  </button>
                  <button class="icon-btn danger" type="button" title="删除" @click="openDelete(file)">
                    <AppIcon name="trash" :size="15" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!pageItems.length">
              <td colspan="10">
                <EmptyState title="没有找到文档" desc="调整筛选条件，或上传一份新的业务文档。" icon="folder">
                  <button class="btn btn-ghost btn-sm" type="button" @click="openUpload">上传文档</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar v-model:page="page" v-model:page-size="pageSize" :total="filtered.length" />
    </div>

    <!-- 上传 -->
    <BaseModal
      v-model:open="uploadOpen"
      title="上传文档"
      subtitle="支持 PDF、Word、Excel、Markdown、TXT，单个文件不超过 50 MB。"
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
          <input ref="uploadInput" class="sr-only" type="file" @change="pickFile($event.target.files)" />
          <template v-if="upload.name">
            <span class="file-mark" :class="upload.ext">{{ upload.ext }}</span>
            <div class="dropzone-text">
              <strong>{{ upload.name }}</strong>
              <span>{{ upload.size ? formatBytes(upload.size) : '已选择文件' }} · 点击可重新选择</span>
            </div>
            <AppIcon name="checkCircle" :size="18" class="dropzone-check" />
          </template>
          <template v-else>
            <span class="dropzone-icon">
              <AppIcon name="cloudUpload" :size="22" />
            </span>
            <div class="dropzone-hint">
              <strong>拖拽文件到此处，或点击选择</strong>
              <span class="muted">支持 PDF / DOCX / XLSX / MD / TXT / CSV</span>
            </div>
          </template>
        </div>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="file-type">类别</label>
            <select id="file-type" v-model="upload.type" class="select">
              <option value="kb">知识库</option>
              <option value="chat">对话附件</option>
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="file-name">文档名称</label>
            <input id="file-name" v-model="upload.name" class="input" type="text" placeholder="默认使用文件名" />
          </div>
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
    <BaseDrawer v-model:open="detailOpen" :title="current?.name || ''" :subtitle="current ? `#${current.id} · ${formatBytes(current.size)} · ${current.owner}` : ''" width="580px">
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
            <dt>向量状态</dt>
            <dd><StatusBadge :tone="VECTOR_STATUS[current.vectorStatus].tone">{{ VECTOR_STATUS[current.vectorStatus].label }}</StatusBadge></dd>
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

        <div class="detail-section">
          <div class="detail-heading">Wiki 摘要</div>
          <div class="wiki-box">{{ current.wiki }}</div>
        </div>

        <div class="detail-section">
          <div class="detail-heading">
            片段预览
            <span class="muted">前 {{ currentChunks.length }} 个</span>
          </div>
          <div class="chunk-list">
            <article v-for="chunk in currentChunks" :key="chunk.id" class="chunk-item">
              <div class="chunk-top">
                <span class="chunk-index">#{{ chunk.index }}</span>
                <span class="chunk-keyword">{{ chunk.keyword }}</span>
                <span class="chunk-score">{{ chunk.score }}</span>
              </div>
              <p class="chunk-text">{{ chunk.text }}</p>
            </article>
          </div>
        </div>
      </template>

      <template #footer>
        <button class="btn btn-quiet btn-sm" type="button" @click="toast.info('演示模式暂不支持下载')">
          <AppIcon name="download" :size="14" />
          下载
        </button>
        <div style="flex: 1"></div>
        <button class="btn btn-ghost btn-sm" type="button" :disabled="parsingId === current?.id" @click="current && doParse(current)">
          <AppIcon name="play" :size="14" />
          重新解析
        </button>
        <button class="btn btn-primary btn-sm" type="button" :disabled="syncingId === current?.id" @click="current && doSync(current)">
          <AppIcon name="refresh" :size="14" />
          同步向量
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
.knowledge-card {
  margin-top: 16px;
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

.chunk-score {
  color: var(--ink-300);
  font-family: var(--font-mono);
  font-size: 10px;
}

.chunk-text {
  color: var(--ink-400);
  font-size: 11.5px;
  line-height: 1.7;
}

@media (max-width: 760px) {
  .filter-select {
    width: 100%;
  }
}
</style>
