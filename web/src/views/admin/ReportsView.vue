<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'

import AppIcon from '@/components/AppIcon.vue'
import BaseDrawer from '@/components/BaseDrawer.vue'
import BaseModal from '@/components/BaseModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useToast } from '@/composables/useToast'
import {
  deleteReport,
  deleteTemplate,
  downloadReport,
  getReport,
  getTemplate,
  listReports,
  listTemplates,
  uploadTemplate,
} from '@/api/report'
import { createTask } from '@/api/task'
import { formatDateTime } from '@/utils/format'
import { renderMarkdown } from '@/utils/markdown'

const toast = useToast()

const activeTab = ref('template')

/* ---------------- 通用映射 ---------------- */

const TYPE_LABELS = {
  single: '单井',
  group: '井组',
  block: '区块',
}

const TYPE_TONES = {
  single: 'blue',
  group: 'teal',
  block: 'violet',
}

const STATUS_META = {
  draft: { label: '草稿', tone: 'amber' },
  finished: { label: '已完成', tone: 'green' },
}

function mapReport(row) {
  return {
    id: Number(row.report_id),
    name: String(row.report_name || ''),
    type: String(row.report_type || ''),
    status: String(row.report_status || 'draft'),
    remark: String(row.report_remark || ''),
    path: String(row.report_path || ''),
    taskId: Number(row.task_id || 0),
    createdAt: Number(row.datetime || 0) * 1000,
  }
}

function mapTemplate(row) {
  return {
    id: Number(row.template_id),
    name: String(row.template_name || ''),
    type: String(row.template_type || ''),
    ext: String(row.template_ext || ''),
    remark: String(row.template_remark || ''),
    createdAt: Number(row.datetime || 0) * 1000,
  }
}

/* ---------------- 正文管理 ---------------- */

const reports = ref([])
const reportTotal = ref(0)
const reportKeyword = ref('')
const reportPage = ref(1)
const reportPageSize = ref(10)
const reportLoading = ref(false)

async function loadReports() {
  reportLoading.value = true
  try {
    const data = await listReports({
      name: reportKeyword.value.trim(),
      pageNo: reportPage.value,
      pageSize: reportPageSize.value,
    })
    reports.value = (data?.list || []).map(mapReport)
    reportTotal.value = Number(data?.total || 0)
  } catch (error) {
    toast.error(`报告列表加载失败：${error.message || '未知错误'}`)
  } finally {
    reportLoading.value = false
  }
}

watch(reportKeyword, () => {
  reportPage.value = 1
  loadReports()
})

watch([reportPage, reportPageSize], loadReports)

/* ---------------- 模板管理 ---------------- */

const templates = ref([])
const templateTotal = ref(0)
const templateKeyword = ref('')
const templatePage = ref(1)
const templatePageSize = ref(10)
const templateLoading = ref(false)

async function loadTemplates() {
  templateLoading.value = true
  try {
    const data = await listTemplates({
      name: templateKeyword.value.trim(),
      pageNo: templatePage.value,
      pageSize: templatePageSize.value,
    })
    templates.value = (data?.list || []).map(mapTemplate)
    templateTotal.value = Number(data?.total || 0)
  } catch (error) {
    toast.error(`模板列表加载失败：${error.message || '未知错误'}`)
  } finally {
    templateLoading.value = false
  }
}

watch(templateKeyword, () => {
  templatePage.value = 1
  loadTemplates()
})

watch([templatePage, templatePageSize], loadTemplates)

onMounted(() => {
  loadReports()
  loadTemplates()
  loadTemplateOptions()
})

/* ---------------- 正文详情 / 删除 ---------------- */

const reportDetailOpen = ref(false)
const currentReport = ref(null)
const reportContent = ref('')
const reportDetailLoading = ref(false)

async function openReport(report) {
  currentReport.value = report
  reportContent.value = ''
  reportDetailOpen.value = true
  reportDetailLoading.value = true
  try {
    const data = await getReport(report.id)
    const row = (data?.list || [])[0] || {}
    reportContent.value = String(row.content || '')
  } catch (error) {
    toast.error(error.message || '报告内容加载失败')
  } finally {
    reportDetailLoading.value = false
  }
}

const reportDeleteTarget = ref(null)
const reportConfirmOpen = ref(false)
const reportDeleting = ref(false)

function askDeleteReport(report) {
  reportDeleteTarget.value = report
  reportConfirmOpen.value = true
}

async function doDeleteReport() {
  if (!reportDeleteTarget.value) return
  reportDeleting.value = true
  try {
    await deleteReport(reportDeleteTarget.value.id)
    toast.success('报告已删除')
    reportConfirmOpen.value = false
    if (reportDetailOpen.value && currentReport.value?.id === reportDeleteTarget.value.id) {
      reportDetailOpen.value = false
    }
    if (reports.value.length === 1 && reportPage.value > 1) reportPage.value -= 1
    await loadReports()
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    reportDeleting.value = false
  }
}

const downloadingId = ref(0)

async function doDownload(report) {
  downloadingId.value = report.id
  try {
    await downloadReport(report)
  } catch (error) {
    toast.error(error.message || '下载失败')
  } finally {
    downloadingId.value = 0
  }
}

const reportDrawerSubtitle = computed(() => {
  if (!currentReport.value) return ''
  return `${TYPE_LABELS[currentReport.value.type] || currentReport.value.type || '报告'} · ${formatDateTime(currentReport.value.createdAt)}`
})

/* ---------------- 模板上传 ---------------- */

const uploadOpen = ref(false)
const uploadInput = ref(null)
const uploading = ref(false)
const uploadForm = reactive({ file: null, name: '', type: '', remark: '' })

function openUpload() {
  uploadForm.file = null
  uploadForm.name = ''
  uploadForm.type = ''
  uploadForm.remark = ''
  uploadOpen.value = true
}

function pickTemplate(files) {
  const file = files?.[0]
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.md')) {
    toast.error('报告模板仅支持 Markdown（.md）文件')
    return
  }
  uploadForm.file = file
  if (!uploadForm.name) {
    uploadForm.name = file.name.replace(/\.md$/i, '')
  }
}

async function submitUpload() {
  if (!uploadForm.file) {
    toast.error('请先选择模板文件')
    return
  }
  if (!uploadForm.name.trim()) {
    toast.error('请填写模板名称')
    return
  }
  uploading.value = true
  try {
    await uploadTemplate({
      file: uploadForm.file,
      name: uploadForm.name.trim(),
      type: uploadForm.type,
      remark: uploadForm.remark.trim(),
    })
    toast.success('模板上传成功，可在生成报告时选用')
    uploadOpen.value = false
    await loadTemplates()
  } catch (error) {
    toast.error(error.message || '模板上传失败')
  } finally {
    uploading.value = false
  }
}

/* ---------------- 模板详情 / 删除 ---------------- */

const templateDetailOpen = ref(false)
const currentTemplate = ref(null)
const templateContent = ref('')
const templateDetailLoading = ref(false)

async function openTemplate(template) {
  currentTemplate.value = template
  templateContent.value = ''
  templateDetailOpen.value = true
  templateDetailLoading.value = true
  try {
    const data = await getTemplate(template.id)
    const row = (data?.list || [])[0] || {}
    templateContent.value = String(row.content || '')
  } catch (error) {
    toast.error(error.message || '模板内容加载失败')
  } finally {
    templateDetailLoading.value = false
  }
}

const templateDeleteTarget = ref(null)
const templateConfirmOpen = ref(false)
const templateDeleting = ref(false)

function askDeleteTemplate(template) {
  templateDeleteTarget.value = template
  templateConfirmOpen.value = true
}

async function doDeleteTemplate() {
  if (!templateDeleteTarget.value) return
  templateDeleting.value = true
  try {
    await deleteTemplate(templateDeleteTarget.value.id)
    toast.success('模板已删除')
    templateConfirmOpen.value = false
    if (templateDetailOpen.value && currentTemplate.value?.id === templateDeleteTarget.value.id) {
      templateDetailOpen.value = false
    }
    if (templates.value.length === 1 && templatePage.value > 1) templatePage.value -= 1
    await loadTemplates()
  } catch (error) {
    toast.error(error.message || '删除失败')
  } finally {
    templateDeleting.value = false
  }
}

const templateDrawerSubtitle = computed(() => {
  if (!currentTemplate.value) return ''
  return `${TYPE_LABELS[currentTemplate.value.type] || '通用'} · ${formatDateTime(currentTemplate.value.createdAt)}`
})

/* ---------------- 新建报告 ---------------- */

const LLM_OPTIONS = [
  { value: 'qwen3_5-122b-a10b-ali', label: 'Qwen3.5 122B' },
  { value: 'deepseek-flash', label: 'DeepSeek Flash' },
]

const templateOptions = ref([])

async function loadTemplateOptions() {
  try {
    const data = await listTemplates({ pageNo: 1, pageSize: 200 })
    templateOptions.value = (data?.list || []).map(mapTemplate)
  } catch {
    templateOptions.value = []
  }
}

const createOpen = ref(false)
const creating = ref(false)
const createError = ref('')
const createForm = reactive({
  name: '',
  content: '',
  llm: 'qwen3_5-122b-a10b-ali',
  template_id: 0,
  thinking: false,
  remark: '',
})

function openCreate() {
  Object.assign(createForm, {
    name: '',
    content: '',
    llm: 'qwen3_5-122b-a10b-ali',
    template_id: 0,
    thinking: false,
    remark: '',
  })
  createError.value = ''
  loadTemplateOptions()
  createOpen.value = true
}

async function submitCreate() {
  const name = createForm.name.trim()
  if (!name) {
    createError.value = '请填写报告名称'
    return
  }
  const content = createForm.content.trim()
  if (!content) {
    createError.value = '请填写内容要求'
    return
  }
  createError.value = ''
  creating.value = true
  try {
    await createTask({
      name: `生成报告：${name}`,
      type: 'report.generate',
      data: {
        name,
        content,
        llm: createForm.llm,
        template_id: Number(createForm.template_id) || 0,
        thinking: Boolean(createForm.thinking),
        report_id: 0,
      },
      remark: createForm.remark.trim(),
    })
    toast.success('已创建报告生成任务，可在任务管理中查看进度')
    createOpen.value = false
  } catch (error) {
    createError.value = error.message || '创建任务失败'
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1 class="page-title">报告管理</h1>
        <p class="page-desc">
          模板作为报告生成的前期加载项，正文为报告生成任务产出的草稿。
        </p>
      </div>
      <div v-if="activeTab === 'template'" class="page-actions">
        <button class="btn btn-primary" type="button" @click="openUpload">
          <AppIcon name="plus" :size="15" />
          上传模板
        </button>
      </div>
    </div>

    <div class="tabs">
      <button
        class="tab"
        :class="{ active: activeTab === 'template' }"
        type="button"
        @click="activeTab = 'template'"
      >
        模板管理
        <span class="tab-count">{{ templateTotal }}</span>
      </button>
      <button
        class="tab"
        :class="{ active: activeTab === 'content' }"
        type="button"
        @click="activeTab = 'content'"
      >
        正文管理
        <span class="tab-count">{{ reportTotal }}</span>
      </button>
    </div>

    <!-- 正文管理 -->
    <div v-show="activeTab === 'content'" class="card report-card">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="reportKeyword" class="input search-input" type="search" placeholder="搜索报告名称" />
        </div>
        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ reportTotal }} 份报告</span>
        <button class="btn btn-primary btn-sm" type="button" @click="openCreate">
          <AppIcon name="plus" :size="14" />
          新建报告
        </button>
      </div>

      <div class="table-wrap">
        <table class="data-table report-table">
          <thead>
            <tr>
              <th>报告名称</th>
              <th class="hide-sm">类型</th>
              <th>状态</th>
              <th class="col-time">创建时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="report in reports" :key="report.id">
              <td>
                <button class="report-name" type="button" :title="report.name" @click="openReport(report)">
                  {{ report.name || '未命名报告' }}
                </button>
              </td>
              <td class="hide-sm">
                <StatusBadge :tone="TYPE_TONES[report.type] || 'gray'" :dot="false">
                  {{ TYPE_LABELS[report.type] || report.type || '—' }}
                </StatusBadge>
              </td>
              <td>
                <StatusBadge :tone="(STATUS_META[report.status] || STATUS_META.draft).tone">
                  {{ (STATUS_META[report.status] || STATUS_META.draft).label }}
                </StatusBadge>
              </td>
              <td class="muted col-time">{{ formatDateTime(report.createdAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button class="row-btn" type="button" title="查看内容" @click="openReport(report)">
                    <AppIcon name="eye" :size="15" />
                  </button>
                  <button
                    class="row-btn"
                    type="button"
                    title="下载 Word"
                    :disabled="downloadingId === report.id"
                    @click="doDownload(report)"
                  >
                    <AppIcon name="download" :size="15" />
                  </button>
                  <button class="row-btn danger" type="button" title="删除报告" @click="askDeleteReport(report)">
                    <AppIcon name="trash" :size="15" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!reports.length && !reportLoading">
              <td colspan="5">
                <EmptyState title="还没有报告" desc="报告生成任务完成后，草稿会出现在这里。" icon="file">
                  <button class="btn btn-ghost btn-sm" type="button" @click="loadReports">刷新</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar v-model:page="reportPage" v-model:page-size="reportPageSize" :total="reportTotal" />
    </div>

    <!-- 模板管理 -->
    <div v-show="activeTab === 'template'" class="card report-card">
      <div class="toolbar">
        <div class="input-wrap">
          <AppIcon class="input-icon" name="search" :size="15" />
          <input v-model="templateKeyword" class="input search-input" type="search" placeholder="搜索模板名称" />
        </div>
        <span class="spacer"></span>
        <span class="toolbar-count">共 {{ templateTotal }} 个模板</span>
      </div>

      <div class="table-wrap">
        <table class="data-table report-table">
          <thead>
            <tr>
              <th>模板名称</th>
              <th class="hide-sm">适用类型</th>
              <th class="hide-sm">文件</th>
              <th class="col-time">创建时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="template in templates" :key="template.id">
              <td>
                <button class="report-name" type="button" :title="template.name" @click="openTemplate(template)">
                  {{ template.name || '未命名模板' }}
                </button>
              </td>
              <td class="hide-sm">
                <StatusBadge :tone="TYPE_TONES[template.type] || 'gray'" :dot="false">
                  {{ TYPE_LABELS[template.type] || '通用' }}
                </StatusBadge>
              </td>
              <td class="hide-sm muted">{{ (template.ext || '.md').toUpperCase() }}</td>
              <td class="muted col-time">{{ formatDateTime(template.createdAt) }}</td>
              <td class="col-actions">
                <div class="row-actions">
                  <button class="row-btn" type="button" title="查看模板" @click="openTemplate(template)">
                    <AppIcon name="eye" :size="15" />
                  </button>
                  <button class="row-btn danger" type="button" title="删除模板" @click="askDeleteTemplate(template)">
                    <AppIcon name="trash" :size="15" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!templates.length && !templateLoading">
              <td colspan="5">
                <EmptyState title="还没有报告模板" desc="上传 Markdown 模板，生成报告时会按模板的章节结构填充正文。" icon="folder">
                  <button class="btn btn-primary btn-sm" type="button" @click="openUpload">上传模板</button>
                </EmptyState>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar v-model:page="templatePage" v-model:page-size="templatePageSize" :total="templateTotal" />
    </div>

    <BaseDrawer
      v-model:open="reportDetailOpen"
      :title="currentReport?.name || '报告内容'"
      :subtitle="reportDrawerSubtitle"
      width="720px"
    >
      <div v-if="reportDetailLoading" class="muted">加载中…</div>
      <div v-else-if="reportContent" class="report-content" v-html="renderMarkdown(reportContent)"></div>
      <EmptyState v-else title="暂无正文" desc="该报告还没有生成正文内容。" icon="file" />
    </BaseDrawer>

    <BaseDrawer
      v-model:open="templateDetailOpen"
      :title="currentTemplate?.name || '模板内容'"
      :subtitle="templateDrawerSubtitle"
      width="720px"
    >
      <div v-if="templateDetailLoading" class="muted">加载中…</div>
      <div v-else-if="templateContent" class="report-content" v-html="renderMarkdown(templateContent)"></div>
      <EmptyState v-else title="暂无模板内容" desc="模板内容为空。" icon="file" />
    </BaseDrawer>

    <BaseModal
      v-model:open="uploadOpen"
      title="上传报告模板"
      subtitle="仅支持 Markdown（.md）文件，模板的章节结构会用于生成报告正文。"
      width="560px"
    >
      <div class="form-stack">
        <div class="template-picker" @click="uploadInput?.click()">
          <input ref="uploadInput" class="sr-only" type="file" accept=".md,text/markdown" @change="pickTemplate($event.target.files)" />
          <template v-if="uploadForm.file">
            <span class="file-mark md">MD</span>
            <div class="dropzone-text">
              <strong>{{ uploadForm.file.name }}</strong>
              <span>{{ Math.max(1, Math.round(uploadForm.file.size / 1024)) }} KB · 点击可重新选择</span>
            </div>
            <AppIcon name="checkCircle" :size="18" class="dropzone-check" />
          </template>
          <template v-else>
            <span class="dropzone-icon">
              <AppIcon name="cloudUpload" :size="22" />
            </span>
            <div class="dropzone-hint">
              <strong>点击选择 Markdown 模板文件</strong>
              <span class="muted">支持 .md，UTF-8 编码</span>
            </div>
          </template>
        </div>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="template-name">模板名称</label>
            <input id="template-name" v-model="uploadForm.name" class="input" type="text" placeholder="默认使用文件名" />
          </div>
          <div class="field">
            <label class="field-label" for="template-type">适用类型</label>
            <select id="template-type" v-model="uploadForm.type" class="select">
              <option value="">通用</option>
              <option value="single">单井</option>
              <option value="group">井组</option>
              <option value="block">区块</option>
            </select>
          </div>
        </div>

        <div class="field">
          <label class="field-label" for="template-remark">备注</label>
          <textarea id="template-remark" v-model="uploadForm.remark" class="textarea" rows="2" placeholder="来源、适用场景或负责人"></textarea>
        </div>
      </div>

      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="uploading" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="uploading || !uploadForm.file" @click="submitUpload">
          {{ uploading ? '上传中…' : '上传模板' }}
        </button>
      </template>
    </BaseModal>

    <BaseModal
      v-model:open="createOpen"
      title="新建报告"
      subtitle="填写报告参数后进入任务队列，由 ReportGraph 生成正文草稿。"
      width="620px"
    >
      <div class="form-stack">
        <div class="field">
          <label class="field-label" for="report-name">报告名称<span class="req">*</span></label>
          <input id="report-name" v-model="createForm.name" class="input" type="text" placeholder="例如 KKM 油田开发形势分析" />
        </div>

        <div class="field">
          <label class="field-label" for="report-content">内容要求<span class="req">*</span></label>
          <textarea
            id="report-content"
            v-model="createForm.content"
            class="textarea"
            rows="4"
            placeholder="重点分析什么、需要哪些章节、字数要求等"
          ></textarea>
        </div>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="report-template">报告模板</label>
            <select id="report-template" v-model="createForm.template_id" class="select">
              <option :value="0">不使用模板</option>
              <option v-for="item in templateOptions" :key="item.id" :value="item.id">
                {{ item.name }}{{ item.type ? `（${TYPE_LABELS[item.type] || item.type}）` : '' }}
              </option>
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="report-llm">生成模型</label>
            <select id="report-llm" v-model="createForm.llm" class="select">
              <option v-for="item in LLM_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </div>
        </div>

        <label class="thinking-toggle">
          <input v-model="createForm.thinking" type="checkbox" />
          <span>
            <strong>思考模式</strong>
            <em>开启后先推理再写作，质量更高但耗时更长</em>
          </span>
        </label>

        <div class="field">
          <label class="field-label" for="report-remark">备注</label>
          <input id="report-remark" v-model="createForm.remark" class="input" type="text" placeholder="可选" />
        </div>

        <p v-if="createError" class="field-error">{{ createError }}</p>
      </div>

      <template #footer="{ close }">
        <button class="btn btn-ghost" type="button" :disabled="creating" @click="close">取消</button>
        <button class="btn btn-primary" type="button" :disabled="creating" @click="submitCreate">
          {{ creating ? '创建中…' : '创建任务' }}
        </button>
      </template>
    </BaseModal>

    <ConfirmDialog
      v-model:open="reportConfirmOpen"
      title="删除报告"
      :message="`确定删除报告「${reportDeleteTarget?.name || ''}」吗？删除后无法恢复。`"
      confirm-text="删除"
      :loading="reportDeleting"
      @confirm="doDeleteReport"
    />

    <ConfirmDialog
      v-model:open="templateConfirmOpen"
      title="删除模板"
      :message="`确定删除模板「${templateDeleteTarget?.name || ''}」吗？`"
      confirm-text="删除"
      :loading="templateDeleting"
      @confirm="doDeleteTemplate"
    />
  </div>
</template>

<style scoped>
.tabs {
  display: inline-flex;
  gap: 4px;
  margin-top: 14px;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fff;
}

.tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 7px;
  color: var(--ink-500);
  font-size: 13px;
  font-weight: 600;
  transition: background 0.15s ease, color 0.15s ease;
}

.tab:hover {
  color: var(--ink-800);
}

.tab.active {
  background: var(--ink-900, #16233a);
  color: #fff;
}

.tab-count {
  padding: 0 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  font-size: 11px;
  line-height: 18px;
}

.tab:not(.active) .tab-count {
  background: var(--surface-3, #eef2f7);
  color: var(--ink-500);
}

.filter-select {
  width: 122px;
  height: 34px;
  flex: none;
  font-size: 12.5px;
}

.report-card {
  margin-top: 14px;
  overflow: hidden;
  border-radius: 16px;
  box-shadow: 0 14px 34px rgba(23, 43, 77, 0.06);
}

.report-card .toolbar {
  padding: 16px 18px;
  border-bottom: 1px solid var(--line);
  background: linear-gradient(180deg, #ffffff 0%, #fbfcfe 100%);
}

.report-table thead th {
  padding: 8px 16px;
  background: #f7f9fc;
  color: var(--ink-400);
  font-size: 11px;
  letter-spacing: 0.06em;
  text-align: left;
  text-transform: uppercase;
}

.report-table tbody td {
  padding: 8px 16px;
  vertical-align: middle;
  border-bottom: 1px dashed #e8eef7;
}

.report-table tbody tr {
  transition: background 0.16s ease;
}

.report-table tbody tr:hover {
  background: #f7faff;
}

.report-table tbody tr:last-child td {
  border-bottom: 0;
}

.col-time {
  width: 180px;
  text-align: left;
}

.col-actions {
  width: 112px;
}

.report-name {
  overflow: hidden;
  max-width: 100%;
  color: var(--ink-800);
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.report-name:hover {
  color: #2f6fd0;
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
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--ink-400);
  transition: background 0.15s ease, color 0.15s ease;
}

.row-btn:hover:not(:disabled) {
  background: #eef4ff;
  color: #2f6fd0;
}

.row-btn.danger:hover {
  background: #fdf1f1;
  color: #d64545;
}

.report-content {
  overflow-x: auto;
  color: var(--ink-700);
  font-size: 13px;
  line-height: 1.9;
}

.report-content :deep(h1) {
  margin: 4px 0 16px;
  font-size: 20px;
}

.report-content :deep(h2) {
  margin: 22px 0 10px;
  font-size: 16px;
}

.report-content :deep(h3) {
  margin: 18px 0 8px;
  font-size: 14px;
}

.report-content :deep(table) {
  width: 100%;
  margin: 10px 0;
  border-collapse: collapse;
  font-size: 12px;
}

.report-content :deep(tbody tr:nth-child(even)) {
  background: #fafcff;
}

.report-content :deep(th),
.report-content :deep(td) {
  padding: 7px 9px;
  border: 1px solid var(--line);
  text-align: left;
  vertical-align: top;
}

.report-content :deep(th) {
  background: #f2f6fb;
  color: var(--ink-800);
  font-weight: 700;
}

.thinking-toggle {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface-2);
  cursor: pointer;
}

.thinking-toggle input {
  margin-top: 3px;
}

.thinking-toggle span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.thinking-toggle strong {
  color: var(--ink-800);
  font-size: 12.5px;
}

.thinking-toggle em {
  color: var(--ink-400);
  font-size: 11.5px;
  font-style: normal;
}

.template-picker {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  background: var(--surface-2);
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.template-picker:hover {
  border-color: #9db9e8;
  background: #f7faff;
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

.dropzone-hint,
.dropzone-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.dropzone-hint strong,
.dropzone-text strong {
  display: block;
  color: var(--ink-900);
  font-size: 12.5px;
}

.dropzone-hint span,
.dropzone-text span {
  color: var(--ink-400);
  font-size: 11.5px;
}

.dropzone-check {
  margin-left: auto;
  color: var(--green-500);
}
</style>
