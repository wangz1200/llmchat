<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import AppIcon from '@/components/AppIcon.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { useToast } from '@/composables/useToast'
import { API_BASE } from '@/api/http'
import { listModels } from '@/api/model'
import { createSession, deleteSession as deleteSessionLocal, sessions, touchSession } from '@/mock/db'
import {
  deleteSession as deleteSessionApi,
  listLogs,
  listSessions,
  newSessionId,
  streamChat,
} from '@/api/chat'
import { currentUser } from '@/utils/auth'
import { formatTime, truncate } from '@/utils/format'
import { plainText, renderMarkdown } from '@/utils/markdown'

const props = defineProps({
  dataMode: { type: Boolean, default: false },
})

const router = useRouter()
const toast = useToast()
const user = currentUser()

const activeId = ref(sessions[0]?.id || 0)
const activeSession = computed(() => sessions.find((item) => item.id === activeId.value) || sessions[0])
const messages = computed(() => activeSession.value?.messages || [])

const input = ref('')
const models = ref([])
const modelsLoading = ref(true)
const modelsError = ref('')
const model = ref('')
const useKb = ref(true)
const deepThinking = ref(false)
const wikiScore = ref(0.2)
const chunkScore = ref(0.55)
const maxPageChars = ref(8000)
const filterChunk = ref(false)
const streaming = ref(false)
const signal = ref(null)
const search = ref('')
const listRef = ref(null)
const composerRef = ref(null)
const sidebarOpen = ref(false)
const feedback = ref({})
const deleteTarget = ref(null)
const confirmOpen = ref(false)

const toolLabels = {
  prepare: '分析问题意图',
  analyze: '分析问题意图',
  wiki: '检索 Wiki',
  search: '检索知识库',
  catalog: '读取数据表目录',
  select: '确定查询范围',
  execute: '执行数据查询',
  review: '审阅结果',
  answer: '生成回答',
}

const hasMessages = computed(() => messages.value.length > 0)
const validPageChars = computed(() => Number.isSafeInteger(maxPageChars.value) && maxPageChars.value > 0)
const canSend = computed(() =>
  input.value.trim().length > 0 && Boolean(model.value) && !streaming.value &&
  (!props.dataMode || validPageChars.value),
)
const lastAssistantId = computed(() => {
  const last = [...messages.value].reverse().find((item) => item.role === 'assistant')
  return last?.id || ''
})

const refsOpen = ref(false)
const referenceOpen = ref(false)
const selectedReference = ref(null)
const refsMessage = computed(() => {
  return [...messages.value].reverse().find((item) => item.role === 'assistant') || null
})
const refs = computed(() => refsMessage.value?.refs || [])

function openReference(item) {
  selectedReference.value = item
  referenceOpen.value = true
}

function closeReference() {
  referenceOpen.value = false
  selectedReference.value = null
}

function switchMode(dataMode) {
  if (streaming.value || dataMode === props.dataMode) return
  closeReference()
  refsOpen.value = false
  router.push({ name: dataMode ? 'data-chat' : 'chat' })
}

function refHref(ref) {
  if (ref?.url) {
    return ref.url.startsWith('http') ? ref.url : `${API_BASE}${ref.url}`
  }
  if (ref?.file_id) {
    return `${API_BASE}/file/download?file_id=${encodeURIComponent(ref.file_id)}`
  }
  return ''
}

function normalizeMarkdownUrl(url) {
  const value = String(url || '').trim()
  const serverBase = 'http://<#|SERVER_BASE_URL|#>'
  if (value.startsWith(serverBase)) {
    return `${API_BASE}${value.slice(serverBase.length)}`
  }
  if (/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/file\//i.test(value)) {
    return `${API_BASE}${value.replace(/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i, '')}`
  }
  if (value.startsWith('/file/')) return `${API_BASE}${value}`
  return value
}

function renderReferenceMarkdown(markdown = '') {
  const text = String(markdown || '')
    .replace(
      /!\[([\s\S]*?)\]\(((?:https?:\/\/[^\s)]+)?\/file\/[^\s)]*\/media\/[^\s)]+)\)/g,
      (_, description, url) => {
        const alt = plainText(description, 160)
          .replace(/&/g, '&amp;')
          .replace(/"/g, '&quot;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
        const src = normalizeMarkdownUrl(url).replace(/&/g, '&amp;').replace(/"/g, '&quot;')
        return `<img src="${src}" alt="${alt}">`
      },
    )
    .replace(
      /^(https?:\/\/[^\s]+\/file\/\d+\/table\/[^\s]+)$/gm,
      (_, url) => `[查看表格](${normalizeMarkdownUrl(url)})`,
    )
    .replace(
      /\]\((https?:\/\/[^\s)]+|\/file\/[^\s)]+)\)/g,
      (_, url) => `](${normalizeMarkdownUrl(url)})`,
    )
  return renderMarkdown(text)
}

function renderAnswer(markdown = '') {
  const text = String(markdown || '')
    .replace(
      /\[(\s*\d+[、.．]\s*)([^\]]+)\]\((\/file\/download\?[^)\s]+)\)/g,
      '[$2]($3)',
    )
    .replace(
      /\]\((\/file\/download\?[^)\s]+)\)/g,
      `](${API_BASE}$1)`,
    )
    .replace(
      /(!?\[[^\]]*\]\()([^\s)]+)(\))/g,
      (_, prefix, url, suffix) => `${prefix}${normalizeMarkdownUrl(url)}${suffix}`,
    )
  return renderMarkdown(text)
}

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`

/* ---------------- 会话分组 ---------------- */

function groupLabel(timestamp) {
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  const startOfDay = new Date(timestamp)
  startOfDay.setHours(0, 0, 0, 0)
  const days = Math.round((startOfToday - startOfDay) / 86400000)
  if (days <= 0) return '今天'
  if (days === 1) return '昨天'
  if (days < 7) return '最近 7 天'
  return '更早'
}

const groups = computed(() => {
  const keyword = search.value.trim().toLowerCase()
  const filtered = sessions.filter((session) => {
    if (!keyword) return true
    if (session.title.toLowerCase().includes(keyword)) return true
    return session.messages.some((message) => String(message.content || '').toLowerCase().includes(keyword))
  })
  const ordered = [...filtered].sort((a, b) => b.updatedAt - a.updatedAt)
  const map = new Map()
  ordered.forEach((session) => {
    const label = groupLabel(session.updatedAt)
    if (!map.has(label)) map.set(label, [])
    map.get(label).push(session)
  })
  return [...map.entries()].map(([label, items]) => ({ label, items }))
})

function previewOf(session) {
  const last = [...session.messages].reverse().find((message) => message.content)
  if (!last) return '还没有消息'
  return plainText(last.content, 36)
}

/* ---------------- 会话操作 ---------------- */

function resolveModel(value) {
  return models.value.find((item) => item.name === value)?.name || models.value[0]?.name || ''
}

async function loadChatModels() {
  modelsLoading.value = true
  modelsError.value = ''
  try {
    models.value = (await listModels()).filter((item) => item.type === 'llm')
    model.value = resolveModel(activeSession.value?.model)
    if (!model.value) modelsError.value = '当前服务未提供对话模型'
  } catch (error) {
    modelsError.value = error.message || '模型列表加载失败'
  } finally {
    modelsLoading.value = false
  }
}

async function openSession(session) {
  if (streaming.value) {
    toast.info('请先停止当前回答')
    return
  }
  activeId.value = session.id
  model.value = resolveModel(session.model)
  sidebarOpen.value = false
  await loadHistory(session)
}

async function createRemoteSession(selectedModel = resolveModel()) {
  let sid = 0
  try {
    sid = await newSessionId()
  } catch {
    sid = 0
  }
  const session = createSession('新的对话', sid, selectedModel)
  session.loaded = true
  return session
}

function toMessage(row) {
  const role = String(row.role || '')
  if (role !== 'user' && role !== 'assistant') return null
  const extra = row.extra || {}
  const createdAt = Number(row.datetime || 0) * 1000
  const id = `log-${row.log_id}`
  if (role === 'user') {
    return { id, role: 'user', content: String(row.content || ''), createdAt }
  }
  const refs = Array.isArray(extra.references)
    ? extra.references
        .filter(Boolean)
        .map((item) => {
          if (typeof item === 'string') {
            return { name: item, url: '', chunk_ids: [], chunks: [] }
          }
          return {
            file_id: String(item.file_id || ''),
            name: String(item.name || ''),
            url: String(item.url || ''),
            chunk_ids: Array.isArray(item.chunk_ids) ? item.chunk_ids.map(String) : [],
            chunks: Array.isArray(item.chunks)
              ? item.chunks.map((chunk) => ({
                  id: String(chunk?.id || ''),
                  text: String(chunk?.text || ''),
                }))
              : [],
          }
        })
        .filter((item) => item.name)
    : []
  const calls = Array.isArray(extra.tools?.calls) ? extra.tools.calls : []
  return {
    id,
    role: 'assistant',
    content: String(row.content || ''),
    thinking: '',
    thinkingOpen: false,
    tools: calls.map((item) => ({
      name: String(item.name || 'tool'),
      detail: '',
      status: 'done',
    })),
    refs,
    createdAt,
    status: 'done',
  }
}

async function loadHistory(session) {
  if (!session || session.loaded) return
  try {
    const data = await listLogs(session.id)
    const rows = data?.list || []
    session.messages = rows.map(toMessage).filter(Boolean)
  } catch {
    session.messages = []
  }
  session.loaded = true
}

async function loadSessions() {
  try {
    const data = await listSessions()
    const rows = data?.list || []
    const mapped = rows.map((row) => ({
      id: Number(row.session_id),
      title: String(row.session_name || '新的对话'),
      model: resolveModel(row.model),
      updatedAt: Number(row.datetime || 0) * 1000,
      messages: [],
      loaded: false,
    }))
    sessions.splice(0, sessions.length, ...mapped)
    activeId.value = sessions[0]?.id || 0
    if (sessions[0]) await openSession(sessions[0])
  } catch (error) {
    toast.info(`会话列表加载失败：${error.message || '未知错误'}`)
  }
}

async function newChat() {
  if (streaming.value) {
    toast.info('请先停止当前回答')
    return
  }
  const session = await createRemoteSession()
  activeId.value = session.id
  model.value = session.model
  sidebarOpen.value = false
  nextTick(() => composerRef.value?.focus())
}

function askDelete(session) {
  deleteTarget.value = session
  confirmOpen.value = true
}

async function doDelete() {
  const target = deleteTarget.value
  if (!target) return
  try {
    await deleteSessionApi(target.id)
  } catch {
    /* 后端删除失败也继续清理本地列表 */
  }
  await deleteSessionLocal(target.id)
  if (activeId.value === target.id) {
    activeId.value = sessions[0]?.id || 0
  }
  confirmOpen.value = false
  deleteTarget.value = null
  toast.success('会话已删除')
}

/* ---------------- 发送与流式渲染 ---------------- */

function scrollToBottom(force = false) {
  nextTick(() => {
    const element = listRef.value
    if (!element) return
    const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < 160
    if (force || nearBottom) element.scrollTop = element.scrollHeight
  })
}

function applyEvent(event, reply) {
  switch (event.type) {
    case 'thinking-start':
      reply.thinkingOpen = true
      break
    case 'thinking':
      reply.thinking += event.text
      nextTick(() => {
        const nodes = listRef.value?.querySelectorAll('.thinking-body')
        const body = nodes?.[nodes.length - 1]
        if (body) body.scrollTop = body.scrollHeight
      })
      break
    case 'thinking-end':
      break
    case 'content':
      reply.content += event.text
      break
    case 'tool': {
      const existing = reply.tools.find((item) => item.name === event.name)
      if (existing) {
        existing.status = event.status
        existing.detail = event.detail
      } else {
        reply.tools.push({ name: event.name, detail: event.detail, status: event.status })
      }
      break
    }
    case 'reference':
      reply.refs = event.refs
      break
    case 'done':
      reply.status = 'done'
      break
    default:
      break
  }
}

async function sendMessage(override, options = {}) {
  const content = String(override ?? input.value).trim()
  const selectedModel = model.value
  const dataMode = props.dataMode
  if (!content || !selectedModel || streaming.value || (dataMode && !validPageChars.value)) return

  let session = activeSession.value
  if (!session) {
    const created = await createRemoteSession(selectedModel)
    activeId.value = created.id
    // createSession 返回的是原始对象；这里要拿 reactive 数组里的代理，
    // 否则后续流式更新不会触发视图刷新（只有新建的会话会复现）。
    session = activeSession.value || created
  }

  if (options.withUser !== false) {
    session.messages.push({ id: uid(), role: 'user', content, createdAt: Date.now() })
  }

  const draft = {
    id: uid(),
    role: 'assistant',
    content: '',
    thinking: '',
    thinkingOpen: false,
    tools: [],
    refs: [],
    createdAt: Date.now(),
    status: 'streaming',
  }
  session.messages.push(draft)
  // 从 reactive 数组里读回代理对象，后续逐字追加才能触发视图更新。
  const reply = session.messages[session.messages.length - 1]

  if (session.messages.length <= 2) {
    session.title = truncate(content, 18)
  }
  session.model = selectedModel
  touchSession(session)

  input.value = ''
  autoGrow()
  streaming.value = true
  const requestController = new AbortController()
  signal.value = requestController
  scrollToBottom(true)

  try {
    const stream = streamChat({
      prompt: content,
      model: selectedModel,
      useKb: useKb.value,
      useDb: dataMode,
      maxPageChars: maxPageChars.value,
      deepThinking: deepThinking.value,
      wikiScore: wikiScore.value,
      chunkScore: chunkScore.value,
      filterChunk: filterChunk.value,
      sessionId: session.id,
      signal: requestController.signal,
    })
    for await (const event of stream) {
      if (requestController.signal.aborted) break
      applyEvent(event, reply)
      scrollToBottom()
    }
    if (!requestController.signal.aborted) {
      reply.status = 'done'
      if (!reply.content) reply.content = '服务已结束本次请求，但没有返回可展示的文本。'
    }
  } catch (error) {
    if (requestController.signal.aborted || error.name === 'AbortError') {
      reply.status = 'stopped'
    } else {
      reply.status = 'error'
      reply.content += `\n\n> 生成失败：${error.message || '未知错误'}`
    }
  } finally {
    if (reply.status === 'streaming') reply.status = 'stopped'
    reply.thinkingOpen = false
    session.updatedAt = Date.now()
    if (signal.value === requestController) {
      streaming.value = false
      signal.value = null
      scrollToBottom(true)
      nextTick(() => composerRef.value?.focus())
    }
  }
}

function stopGenerating() {
  if (!signal.value) return
  signal.value.abort()
  streaming.value = false
  const last = messages.value[messages.value.length - 1]
  if (last && last.status === 'streaming') last.status = 'stopped'
  toast.info('已停止生成')
}

function regenerate() {
  if (streaming.value || !model.value || (props.dataMode && !validPageChars.value)) return
  const list = messages.value
  const lastIndex = list.length - 1
  const last = list[lastIndex]
  if (!last || last.role !== 'assistant') return
  const userMessage = [...list].reverse().find((item) => item.role === 'user')
  list.splice(lastIndex, 1)
  if (userMessage) {
    sendMessage(userMessage.content, { withUser: false })
  }
}

async function copyMessage(message) {
  try {
    await navigator.clipboard.writeText(message.content || '')
    toast.success('已复制到剪贴板')
  } catch {
    toast.error('复制失败，请手动选择文本')
  }
}

function rate(message, value) {
  feedback.value[message.id] = feedback.value[message.id] === value ? '' : value
  if (feedback.value[message.id]) toast.success(value === 'up' ? '感谢反馈' : '已记录，我们会继续优化')
}

/* ---------------- 输入框 ---------------- */

function autoGrow() {
  const element = composerRef.value
  if (!element) return
  element.style.height = 'auto'
  element.style.height = `${Math.min(element.scrollHeight, 240)}px`
}

function handleKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    sendMessage()
  }
}

watch(activeId, () => {
  const session = activeSession.value
  if (session) model.value = resolveModel(session.model)
  scrollToBottom(true)
})

watch(model, (value) => {
  if (value && activeSession.value) activeSession.value.model = value
})

onMounted(() => {
  loadChatModels()
  loadSessions()
})

onBeforeUnmount(() => {
  signal.value?.abort()
})
</script>

<template>
  <div class="chat-shell">
    <!-- 会话侧栏 -->
    <aside class="chat-side" :class="{ open: sidebarOpen }">
      <div class="chat-side-head">
        <button class="brand brand-button" type="button" @click="router.push('/admin/overview')">
          <span class="brand-mark">成</span>
          <span class="brand-text">
            <span class="brand-name">成果报告AI助手</span>
            <span class="brand-sub">智能问答工作台</span>
          </span>
        </button>
        <button class="icon-btn side-close" type="button" aria-label="关闭会话列表" @click="sidebarOpen = false">
          <AppIcon name="close" :size="17" />
        </button>
      </div>

      <button class="btn btn-primary new-chat" type="button" @click="newChat">
        <AppIcon name="plus" :size="16" />
        新建对话
      </button>

      <div class="side-search input-wrap">
        <AppIcon class="input-icon" name="search" :size="15" />
        <input v-model="search" class="input search-input" type="search" placeholder="搜索历史会话" />
      </div>

      <div class="session-list">
        <template v-if="groups.length">
          <div v-for="group in groups" :key="group.label" class="session-group">
            <div class="session-group-label">{{ group.label }}</div>
            <div
              v-for="session in group.items"
              :key="session.id"
              class="session-item"
              :class="{ active: session.id === activeId }"
              role="button"
              tabindex="0"
              @click="openSession(session)"
              @keydown.enter="openSession(session)"
            >
              <span class="session-avatar">
                <AppIcon name="chat" :size="14" />
              </span>
              <span class="session-text">
                <span class="session-title">{{ session.title }}</span>
                <span class="session-preview">{{ previewOf(session) }}</span>
              </span>
              <span class="session-time">{{ formatTime(session.updatedAt) }}</span>
              <button class="icon-btn session-delete" type="button" title="删除会话" @click.stop="askDelete(session)">
                <AppIcon name="trash" :size="14" />
              </button>
            </div>
          </div>
        </template>
        <EmptyState v-else title="没有匹配的会话" desc="换个关键词，或新建一个对话开始提问。" icon="search" />
      </div>

      <div class="chat-side-foot">
        <button class="back-admin" type="button" @click="router.push('/admin/overview')">
          <AppIcon name="grid" :size="15" />
          进入管理后台
        </button>
        <div class="side-user">
          <UserAvatar :name="user.name" :size="28" round />
          <div class="side-user-text">
            <div class="strong">{{ user.name }}</div>
            <div class="muted">管理员</div>
          </div>
        </div>
      </div>
    </aside>

    <div v-if="sidebarOpen" class="chat-side-mask" @click="sidebarOpen = false"></div>

    <!-- 主区 -->
    <section class="chat-main">
      <header class="chat-top">
        <div class="chat-top-left">
          <button class="icon-btn chat-menu" type="button" aria-label="会话列表" @click="sidebarOpen = true">
            <AppIcon name="menu" :size="19" />
          </button>
          <div class="chat-title">
            <h1>{{ activeSession?.title || '新的对话' }}</h1>
            <div class="chat-sub">
              <span class="dot-live"></span>
              在线接口 · {{ models.find((item) => item.name === model)?.model || model || '未选择模型' }}
            </div>
          </div>
        </div>
        <div class="chat-top-actions">
          <nav class="chat-modes" aria-label="问答模式">
            <button
              class="opt-chip"
              :class="{ active: !dataMode }"
              type="button"
              :aria-pressed="!dataMode"
              :disabled="streaming"
              @click="switchMode(false)"
            >知识问答</button>
            <button
              class="opt-chip"
              :class="{ active: dataMode }"
              type="button"
              :aria-pressed="dataMode"
              :disabled="streaming"
              @click="switchMode(true)"
            >数据问答</button>
          </nav>
          <button
            v-if="!dataMode && refs.length"
            class="icon-btn refs-toggle"
            type="button"
            :title="refsOpen ? '收起引用' : '查看引用'"
            @click="refsOpen = !refsOpen"
          >
            <AppIcon name="link" :size="15" />
            <span class="refs-count">{{ refs.length }}</span>
          </button>
        </div>
      </header>

      <div ref="listRef" class="chat-scroll" :class="{ empty: !hasMessages }">
        <div v-if="!hasMessages" class="welcome">
          <div class="welcome-mark">
            <AppIcon :name="dataMode ? 'database' : 'sparkles'" :size="26" />
          </div>
          <p class="welcome-kicker">{{ dataMode ? 'DATA ASSISTANT' : 'KNOWLEDGE ASSISTANT' }}</p>
          <h2>{{ dataMode ? '你想查询什么数据？' : '今天想从知识库里了解什么？' }}</h2>
          <p class="welcome-desc">
            {{ dataMode ? '可以查询、筛选和汇总当前数据库中的数据。' : '基于知识库文档内容回答问题，展示检索片段与引用来源。' }}
          </p>
        </div>

        <div v-else class="message-list">
          <article
            v-for="message in messages"
            :key="message.id"
            class="message"
            :class="message.role"
          >
            <div v-if="message.role === 'assistant'" class="message-avatar assistant">
              <AppIcon name="sparkles" :size="16" />
            </div>

            <div class="message-main">
              <div v-if="message.role === 'assistant'" class="message-meta">
                <span class="strong">成果报告AI助手</span>
                <StatusBadge v-if="message.status === 'streaming'" tone="amber">生成中</StatusBadge>
                <StatusBadge v-else-if="message.status === 'stopped'" tone="gray">已停止</StatusBadge>
                <StatusBadge v-else-if="message.status === 'error'" tone="red">生成失败</StatusBadge>
              </div>

              <template v-if="message.role === 'user'">
                <div class="user-bubble">{{ message.content }}</div>
                <div class="message-meta user-meta">
                  <span>你 · {{ formatTime(message.createdAt) }}</span>
                </div>
              </template>

              <template v-else>
                <div v-if="message.thinking" class="thinking">
                  <button class="thinking-head" type="button" @click="message.thinkingOpen = !message.thinkingOpen">
                    <AppIcon name="sparkles" :size="13" />
                    <span>{{ message.status === 'streaming' ? '深度思考中…' : '深度思考过程' }}</span>
                    <AppIcon
                      class="thinking-arrow"
                      :class="{ open: message.thinkingOpen }"
                      name="chevronDown"
                      :size="13"
                    />
                  </button>
                  <pre v-if="message.thinkingOpen" class="thinking-body">{{ message.thinking }}</pre>
                </div>

                <div v-if="message.tools?.length" class="tool-row">
                  <span
                    v-for="tool in message.tools"
                    :key="tool.name"
                    class="tool-chip"
                    :class="{ running: tool.status === 'running' }"
                  >
                    <AppIcon :name="tool.status === 'running' ? 'refresh' : 'check'" :size="12" />
                    {{ toolLabels[tool.name] || tool.name }}
                    <em v-if="tool.detail">· {{ tool.detail }}</em>
                  </span>
                </div>

                <div class="markdown-body" v-html="renderAnswer(message.content)"></div>
                <div v-if="message.refs?.length" class="answer-references">
                  <div class="answer-references-head">
                    <span class="answer-references-label">引用资料</span>
                    <span class="answer-references-count">{{ message.refs.length }} 个文件</span>
                  </div>
                  <div class="answer-references-list">
                    <button
                      v-for="(ref, index) in message.refs"
                      :key="`${ref.name}-${index}`"
                      class="answer-reference"
                      type="button"
                      :title="ref.name || '未命名资料'"
                      @click="openReference(ref)"
                    >
                      <span class="answer-reference-index">{{ index + 1 }}</span>
                      <span class="answer-reference-name">{{ ref.name || '未命名资料' }}</span>
                    </button>
                  </div>
                </div>
                <span v-if="message.status === 'streaming' && message.id === lastAssistantId" class="typing-caret"></span>

                <div class="message-actions">
                  <button class="action-btn" type="button" @click="copyMessage(message)">
                    <AppIcon name="copy" :size="14" />
                    复制
                  </button>
                  <button
                    class="action-btn"
                    type="button"
                    :disabled="streaming || message.id !== lastAssistantId"
                    @click="regenerate"
                  >
                    <AppIcon name="refresh" :size="14" />
                    重新生成
                  </button>
                  <span class="spacer"></span>
                  <button
                    class="action-btn icon-only"
                    :class="{ active: feedback[message.id] === 'up' }"
                    type="button"
                    title="有帮助"
                    @click="rate(message, 'up')"
                  >
                    <AppIcon name="thumbUp" :size="14" />
                  </button>
                  <button
                    class="action-btn icon-only"
                    :class="{ active: feedback[message.id] === 'down' }"
                    type="button"
                    title="需要改进"
                    @click="rate(message, 'down')"
                  >
                    <AppIcon name="thumbDown" :size="14" />
                  </button>
                </div>
              </template>
            </div>

          </article>
        </div>
      </div>

      <footer class="composer-area">
        <div class="composer">
          <textarea
            ref="composerRef"
            v-model="input"
            class="composer-input"
            rows="1"
            placeholder="输入问题，Enter 发送，Shift + Enter 换行…"
            :disabled="streaming"
            @input="autoGrow"
            @keydown="handleKeydown"
          ></textarea>

          <div class="composer-bar">
            <div class="composer-opts">
              <div class="composer-opt-main">
                <label class="opt-select">
                  <AppIcon name="bot" :size="14" />
                  <select v-model="model" :disabled="streaming || modelsLoading || !models.length" aria-label="选择模型">
                    <option v-if="!models.length" value="">{{ modelsLoading ? '正在加载模型…' : '暂无可用模型' }}</option>
                    <option v-for="item in models" :key="item.name" :value="item.name">{{ item.model || item.name }}</option>
                  </select>
                </label>
                <button
                  v-if="!dataMode"
                  class="opt-chip"
                  :class="{ active: useKb }"
                  type="button"
                  :disabled="streaming"
                  @click="useKb = !useKb"
                >
                  <AppIcon name="book" :size="14" />
                  知识库
                </button>
                <button
                  class="opt-chip"
                  :class="{ active: deepThinking }"
                  type="button"
                  :disabled="streaming"
                  @click="deepThinking = !deepThinking"
                >
                  <AppIcon name="sparkles" :size="14" />
                  深度思考
                </button>
                <button
                  v-if="!dataMode"
                  class="opt-chip"
                  :class="{ active: filterChunk }"
                  type="button"
                  :disabled="streaming || !useKb"
                  :title="filterChunk ? '按相关片段筛选引用' : '按相关文件筛选引用，保留文件内全部检索片段'"
                  @click="filterChunk = !filterChunk"
                >
                  <AppIcon name="filter" :size="14" />
                  片段筛选
                </button>
              </div>
              <div v-if="!dataMode" class="opt-ranges">
                <label class="opt-range" title="Wiki 文件检索相似度阈值">
                  Wiki
                  <input v-model.number="wikiScore" type="range" min="0" max="1" step="0.05" :disabled="streaming" />
                  <span class="mono">{{ Number(wikiScore).toFixed(2) }}</span>
                </label>
                <label class="opt-range" title="正文片段检索相似度阈值">
                  Chunk
                  <input v-model.number="chunkScore" type="range" min="0" max="1" step="0.05" :disabled="streaming" />
                  <span class="mono">{{ Number(chunkScore).toFixed(2) }}</span>
                </label>
              </div>
              <label v-else class="opt-range" title="每页传给模型的表格正文字符上限">
                每页字符上限
                <input
                  v-model.number="maxPageChars"
                  class="input mono"
                  type="number"
                  min="1"
                  step="1"
                  :disabled="streaming"
                  :aria-invalid="!validPageChars"
                />
              </label>
            </div>

            <div class="composer-send">
              <span class="send-hint">Enter 发送</span>
              <button v-if="streaming" class="btn btn-ghost stop-btn" type="button" @click="stopGenerating">
                <AppIcon name="stop" :size="14" />
                停止
              </button>
              <button v-else class="send-btn" type="button" :disabled="!canSend" aria-label="发送" @click="sendMessage()">
                <AppIcon name="send" :size="18" />
              </button>
            </div>
          </div>
        </div>
        <p v-if="modelsError" class="composer-tip" role="alert">
          {{ modelsError }}
          <button class="btn btn-ghost btn-sm" type="button" @click="loadChatModels">重试</button>
        </p>
        <p v-else-if="dataMode && !validPageChars" class="composer-tip" role="alert">每页字符上限须为正整数。</p>
        <p v-else class="composer-tip">{{ dataMode ? '描述要查询的数据、筛选条件和统计口径。' : '可提问知识库文档内容，引用来源见右侧面板。' }}</p>
      </footer>
    </section>

    <aside v-if="!dataMode && refsOpen && refs.length" class="chat-refs">
      <header class="chat-refs-head">
        <div>
          <p class="chat-refs-title">引用来源</p>
          <p class="chat-refs-sub">{{ refs.length }} 个文件 · 来自最新一轮回答</p>
        </div>
        <button class="icon-btn" type="button" title="收起引用" @click="refsOpen = false">
          <AppIcon name="close" :size="15" />
        </button>
      </header>
      <div class="chat-refs-list">
        <article
          v-for="(ref, index) in refs"
          :key="`${ref.name}-${index}`"
          class="ref-card"
          :class="{ 'ref-card--link': Boolean(ref.chunks?.length) }"
          :title="ref.chunks?.length ? `查看 ${ref.name} 的引用片段` : ref.name"
          @click="openReference(ref)"
        >
          <div class="ref-top">
            <span class="ref-index">{{ index + 1 }}</span>
            <span class="ref-name" :title="ref.name">{{ ref.name }}</span>
            <a
              v-if="refHref(ref)"
              class="ref-download-link"
              :href="refHref(ref)"
              target="_blank"
              rel="noopener"
              :title="`下载 ${ref.name}`"
              @click.stop
            >
              <AppIcon class="ref-download" name="download" :size="14" />
            </a>
          </div>
          <p v-if="ref.chunk_ids?.length" class="ref-chunks">
            {{ ref.chunk_ids.length }} 个引用片段，点击查看
          </p>
        </article>
      </div>
    </aside>

    <div v-if="referenceOpen && selectedReference" class="reference-modal" @click.self="closeReference">
      <section class="reference-dialog" role="dialog" aria-modal="true" aria-labelledby="reference-title">
        <header class="reference-dialog-head">
          <div>
            <h2 id="reference-title">{{ selectedReference.name }}</h2>
            <p>引用资料片段</p>
          </div>
          <button class="icon-btn" type="button" title="关闭" @click="closeReference">
            <AppIcon name="close" :size="15" />
          </button>
        </header>
        <div class="reference-dialog-body">
          <article v-for="chunk in selectedReference.chunks" :key="chunk.id" class="reference-dialog-chunk">
            <div class="reference-dialog-chunk-head">片段 {{ chunk.id }}</div>
            <div class="reference-dialog-chunk-markdown markdown-body" v-html="renderReferenceMarkdown(chunk.text)"></div>
          </article>
          <p v-if="!selectedReference.chunks?.length" class="reference-empty">当前引用没有可展示的片段内容。</p>
        </div>
      </section>
    </div>

    <ConfirmDialog
      v-model:open="confirmOpen"
      title="删除会话"
      :message="`确定删除会话「${deleteTarget?.title || ''}」吗？删除后无法恢复。`"
      confirm-text="删除"
      @confirm="doDelete"
    />
  </div>
</template>

<style scoped>
.chat-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: var(--bg);
}

/* ---------- 侧栏 ---------- */
.chat-side {
  display: flex;
  width: 292px;
  flex: 0 0 292px;
  flex-direction: column;
  padding: 20px 14px 14px;
  border-right: 1px solid var(--line);
  background: var(--surface);
}

.chat-side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 6px 18px;
}

.brand-button {
  display: flex;
  align-items: center;
  gap: 10px;
  text-align: left;
}

.brand-mark {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 11px;
  color: #fff;
  background: var(--teal-600);
  font-size: 17px;
  font-weight: 800;
  box-shadow: 0 6px 14px rgba(22, 119, 255, 0.22);
}

.brand-text {
  display: flex;
  flex-direction: column;
}

.brand-name {
  font-size: 15px;
  font-weight: 800;
  letter-spacing: -0.02em;
}

.brand-sub {
  color: var(--ink-400);
  font-size: 10.5px;
}

.side-close {
  display: none;
}

.new-chat {
  width: 100%;
  height: 38px;
  margin-bottom: 12px;
}

.side-search {
  position: relative;
  width: 100%;
  margin-bottom: 10px;
}

/* 与「新建对话」按钮同宽，避免全局搜索框宽度影响侧栏布局 */
.side-search .search-input {
  width: 100%;
  height: 38px;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding-right: 2px;
}

.session-group + .session-group {
  margin-top: 14px;
}

.session-group-label {
  padding: 4px 10px 6px;
  color: var(--ink-300);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.session-item {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 9px 10px;
  margin-bottom: 2px;
  border-radius: 10px;
  cursor: pointer;
  transition: background 0.16s var(--ease);
}

.session-item:hover {
  background: var(--surface-2);
}

.session-item.active {
  background: var(--teal-050);
}

.session-avatar {
  display: grid;
  width: 26px;
  height: 26px;
  flex: none;
  margin-top: 1px;
  place-items: center;
  border-radius: 8px;
  color: var(--ink-400);
  background: var(--surface-3);
}

.session-item.active .session-avatar {
  color: var(--teal-700);
  background: var(--teal-100);
}

.session-text {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 1px;
}

.session-title {
  overflow: hidden;
  color: var(--ink-700);
  font-size: 12.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-item.active .session-title {
  color: var(--teal-700);
}

.session-preview {
  overflow: hidden;
  color: var(--ink-300);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-time {
  color: var(--ink-300);
  font-size: 10px;
  white-space: nowrap;
}

.session-delete {
  display: none;
  position: absolute;
  top: 6px;
  right: 6px;
  width: 24px;
  height: 24px;
  background: var(--surface);
}

.session-item:hover .session-delete {
  display: grid;
}

.session-item:hover .session-time {
  visibility: hidden;
}

.chat-side-foot {
  padding-top: 10px;
  border-top: 1px solid var(--line);
}

.back-admin {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 34px;
  padding: 0 9px;
  border-radius: 9px;
  color: var(--ink-500);
  font-size: 12px;
  font-weight: 600;
}

.back-admin:hover {
  color: var(--ink-900);
  background: var(--surface-2);
}

.side-user {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: 6px;
  padding: 6px 9px;
}

.side-user-text {
  display: flex;
  flex-direction: column;
  font-size: 11.5px;
  line-height: 1.4;
}

.side-user-text .muted {
  font-size: 10.5px;
}

/* ---------- 主区 ---------- */
.chat-main {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  background: linear-gradient(180deg, #fbfcfd 0%, var(--bg) 100%);
}

.chat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 68px;
  padding: 0 26px;
  border-bottom: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.78);
  backdrop-filter: blur(8px);
}

.chat-top-left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.chat-top-actions,
.chat-modes {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 6px;
}

.chat-menu {
  display: none;
}

.chat-title {
  min-width: 0;
}

.chat-title h1 {
  overflow: hidden;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 1px;
  color: var(--ink-400);
  font-size: 11px;
}

.dot-live {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--teal-500);
}

.chat-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 26px 26px 8px;
}

/* ---------- 欢迎页 ---------- */
.welcome {
  width: min(760px, 100%);
  margin: 4vh auto 0;
  text-align: center;
}

.chat-scroll.empty {
  display: flex;
  align-items: center;
  justify-content: center;
}

.chat-scroll.empty .welcome {
  margin: 0 auto;
}

.welcome-mark {
  display: grid;
  width: 62px;
  height: 62px;
  margin: 0 auto 18px;
  place-items: center;
  border: 1px solid #d3e8e4;
  border-radius: 20px;
  color: var(--teal-600);
  background: linear-gradient(145deg, #eaf6f4, #fbfdfd);
  box-shadow: 0 12px 28px rgba(47, 148, 134, 0.12);
}

.welcome-kicker {
  color: var(--teal-600);
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.2em;
}

.welcome h2 {
  margin: 10px 0 10px;
  font-size: 26px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.welcome-desc {
  max-width: 520px;
  margin: 0 auto;
  color: var(--ink-400);
  font-size: 12.5px;
  line-height: 1.8;
}

/* ---------- 消息 ---------- */
.message-list {
  width: min(820px, 100%);
  margin: 0 auto;
  padding-bottom: 6px;
}

.message {
  display: flex;
  gap: 12px;
  margin-bottom: 26px;
}

.message.user {
  justify-content: flex-end;
}

.message-avatar {
  display: grid;
  width: 32px;
  height: 32px;
  flex: none;
  place-items: center;
  border-radius: 10px;
}

.message-avatar.assistant {
  color: var(--teal-700);
  background: var(--teal-100);
}

.message-main {
  min-width: 0;
  max-width: calc(100% - 44px);
}

.message.user .message-main {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.message-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 6px;
  color: var(--ink-400);
  font-size: 11px;
}

.user-meta {
  margin-top: 5px;
  margin-bottom: 0;
}

.user-bubble {
  padding: 11px 15px;
  border-radius: 14px 4px 14px 14px;
  color: #fff;
  background: var(--teal-600);
  box-shadow: 0 8px 20px rgba(22, 119, 255, 0.16);
  font-size: 13.5px;
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.markdown-body {
  color: var(--ink-700);
  font-size: 13.5px;
  line-height: 1.85;
  overflow-wrap: anywhere;
}

.markdown-body :deep(h1:first-child),
.markdown-body :deep(h2:first-child),
.markdown-body :deep(h3:first-child),
.markdown-body :deep(p:first-child) {
  margin-top: 0;
}

.markdown-body :deep(p) {
  margin: 0 0 10px;
}

.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3),
.markdown-body :deep(h4) {
  margin: 18px 0 8px;
  color: var(--ink-900);
  font-weight: 700;
  line-height: 1.45;
}

.markdown-body :deep(h2) {
  font-size: 1.18em;
}

.markdown-body :deep(h3) {
  font-size: 1.06em;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 0 0 10px;
  padding-left: 20px;
}

.markdown-body :deep(ul) {
  list-style: disc;
}

.markdown-body :deep(ol) {
  list-style: decimal;
}

.markdown-body :deep(li + li) {
  margin-top: 4px;
}

.markdown-body :deep(blockquote) {
  margin: 12px 0;
  padding: 8px 12px;
  border-left: 3px solid #cfe4e0;
  border-radius: 0 8px 8px 0;
  color: var(--ink-500);
  background: var(--teal-050);
}

.markdown-body :deep(code) {
  padding: 1px 5px;
  border-radius: 5px;
  color: var(--teal-700);
  background: var(--surface-3);
  font-family: var(--font-mono);
  font-size: 0.9em;
}

.markdown-body :deep(pre) {
  margin: 10px 0;
  padding: 12px 14px;
  overflow-x: auto;
  border-radius: 10px;
  background: #f4f7f9;
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.7;
}

.markdown-body :deep(pre code) {
  padding: 0;
  background: none;
  color: var(--ink-700);
}

.markdown-body :deep(img) {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 12px 0;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fff;
}

.markdown-body :deep(table) {
  display: block;
  width: 100%;
  margin: 12px 0;
  overflow-x: auto;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 7px 11px;
  border: 1px solid var(--line);
  font-size: 12.5px;
  text-align: left;
}

.markdown-body :deep(th) {
  background: var(--surface-2);
  font-weight: 700;
}

.markdown-body :deep(a) {
  color: var(--teal-700);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.markdown-body :deep(a[href*='/file/download']) {
  display: inline-flex;
  align-items: center;
  margin: 2px 3px 2px 0;
  padding: 3px 11px 3px 28px;
  border: 1px solid #cfe4ff;
  border-radius: 999px;
  color: var(--teal-700);
  background-color: #f0f7ff;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='18' height='18' viewBox='0 0 18 18'%3E%3Ccircle cx='9' cy='9' r='8' fill='%23ffffff'/%3E%3Cpath d='M9 4.6v7.6M5.9 9.4 9 12.5l3.1-3.1' stroke='%231677ff' stroke-width='1.4' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: 6px calc(50% + 1px);
  background-size: 16px 16px;
  font-size: 12px;
  line-height: 1.7;
  text-decoration: none;
  transition: border-color 0.16s var(--ease), background-color 0.16s var(--ease), box-shadow 0.16s var(--ease);
}

.markdown-body :deep(a[href*='/file/download']):hover {
  border-color: var(--teal-500);
  background-color: var(--teal-100);
  box-shadow: 0 2px 8px rgba(22, 119, 255, 0.12);
}

.typing-caret {
  display: inline-block;
  width: 7px;
  height: 15px;
  margin-left: 2px;
  border-radius: 2px;
  background: var(--teal-500);
  vertical-align: -2px;
  animation: blink 1s steps(2, start) infinite;
}

@keyframes blink {
  50% {
    opacity: 0;
  }
}

/* 深度思考 */
.thinking {
  margin-bottom: 10px;
  padding: 9px 12px;
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  background: var(--surface-2);
}

.thinking-head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  color: var(--ink-400);
  font-size: 11.5px;
  font-weight: 600;
}

.thinking-arrow {
  margin-left: auto;
  transition: transform 0.2s var(--ease);
}

.thinking-arrow.open {
  transform: rotate(180deg);
}

.thinking-body {
  height: 200px;
  margin: 8px 0 0;
  padding: 0 4px 0 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  color: var(--ink-400);
  font-family: var(--font-sans);
  font-size: 11.5px;
  line-height: 1.8;
  white-space: pre-wrap;
  scrollbar-gutter: stable;
}

/* 工具调用 */
.tool-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}

.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--ink-500);
  background: #fff;
  font-size: 10.5px;
}

.tool-chip em {
  color: var(--ink-300);
  font-style: normal;
}

.tool-chip.running {
  color: var(--amber-600);
  border-color: #f0dfc2;
  background: var(--amber-100);
}

.tool-chip.running :deep(svg) {
  animation: spin 1.1s linear infinite;
}

.answer-references {
  display: grid;
  gap: 9px;
  margin-top: 16px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-2);
}

.answer-references-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.answer-references-label {
  color: var(--ink-700);
  font-size: 12px;
  font-weight: 700;
}

.answer-references-count {
  padding: 2px 7px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--ink-500);
  background: #fff;
  font-size: 10px;
}

.answer-references-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
  gap: 6px;
}

.answer-reference {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  padding: 6px 9px 6px 6px;
  border: 1px solid var(--line);
  border-radius: 8px;
  color: var(--ink-700);
  background: #fff;
  font: inherit;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s var(--ease), background-color 0.16s var(--ease), color 0.16s var(--ease);
}

.answer-reference:hover {
  border-color: var(--teal-500);
  color: var(--teal-700);
  background: var(--teal-050);
}

.answer-reference-index {
  display: grid;
  width: 17px;
  height: 17px;
  flex: none;
  place-items: center;
  border-radius: 6px;
  color: var(--teal-700);
  background: var(--teal-100);
  font-size: 10px;
  font-weight: 700;
}

.answer-reference-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

/* 引用 */
.refs {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.refs-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  color: var(--ink-400);
  font-size: 11px;
  font-weight: 600;
}

.refs-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.ref-card {
  position: relative;
  padding: 11px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.03);
  transition: border-color 0.16s var(--ease), box-shadow 0.16s var(--ease), transform 0.16s var(--ease);
}

.ref-top {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ref-index {
  display: grid;
  width: 20px;
  height: 20px;
  flex: none;
  place-items: center;
  border-radius: 7px;
  color: var(--teal-700);
  background: var(--teal-100);
  font-size: 10px;
  font-weight: 700;
}

.ref-name {
  overflow: hidden;
  flex: 1;
  color: var(--ink-800);
  font-size: 12px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ref-chunks {
  margin-top: 4px;
  color: var(--ink-500);
  font-family: var(--font-mono);
  font-size: 10px;
}

/* 消息操作 */
.message-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-top: 10px;
  opacity: 0.55;
  transition: opacity 0.16s var(--ease);
}

.message:hover .message-actions,
.message-actions:focus-within {
  opacity: 1;
}

.action-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 27px;
  padding: 0 8px;
  border-radius: 7px;
  color: var(--ink-400);
  font-size: 11.5px;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}

.action-btn:hover:not(:disabled) {
  color: var(--ink-900);
  background: var(--surface-3);
}

.action-btn:disabled {
  opacity: 0.35;
}

.action-btn.icon-only {
  padding: 0 7px;
}

.action-btn.active {
  color: var(--teal-700);
  background: var(--teal-100);
}

.message-actions .spacer {
  flex: 1;
}

/* ---------- 输入区 ---------- */
.composer-area {
  width: min(1040px, calc(100% - 40px));
  margin: 0 auto;
  padding: 10px 0 16px;
}

.composer {
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-lg);
  background: #fff;
  box-shadow: 0 10px 30px rgba(23, 40, 58, 0.07);
  transition: border-color 0.16s var(--ease), box-shadow 0.16s var(--ease);
}

.composer:focus-within {
  border-color: #9cc4ff;
  box-shadow: 0 12px 34px rgba(22, 119, 255, 0.12);
}

.composer-input {
  display: block;
  width: 100%;
  min-height: 92px;
  max-height: 240px;
  padding: 16px 18px 6px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ink-900);
  font-size: 14px;
  line-height: 1.7;
  resize: none;
}

.composer-input::placeholder {
  color: var(--ink-300);
}

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 10px 9px 12px;
}

.composer-opts {
  display: flex;
  flex: 1 1 auto;
  min-width: 0;
  align-items: center;
  gap: 4px;
  overflow-x: auto;
  scrollbar-width: none;
}

.composer-opts::-webkit-scrollbar {
  display: none;
}

.composer-opt-main {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
}

.opt-ranges {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 4px;
}

.opt-select {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 5px 0 8px;
  border-radius: 8px;
  color: var(--ink-500);
  background: var(--surface-2);
}

.opt-select select {
  max-width: 158px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ink-700);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}

.opt-chip {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  color: var(--ink-400);
  font-size: 11.5px;
  font-weight: 600;
  transition: all 0.16s var(--ease);
}

.opt-chip:hover:not(:disabled) {
  color: var(--ink-700);
  background: var(--surface-2);
}

.opt-chip.active {
  color: var(--teal-700);
  border-color: #cfe7e2;
  background: var(--teal-050);
}

.opt-chip:disabled {
  opacity: 0.55;
}

.opt-range {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 9px;
  border-radius: 8px;
  color: var(--ink-400);
  font-size: 11px;
}

.opt-range input[type='range'] {
  width: 66px;
  accent-color: var(--teal-500);
}

.opt-range input[type='number'] {
  width: 88px;
  height: 26px;
  padding: 0 6px;
}

.opt-range .mono {
  color: var(--ink-500);
  font-size: 10.5px;
}

.composer-send {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 8px;
}

.send-hint {
  color: var(--ink-300);
  font-size: 10.5px;
}

.send-btn {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 10px;
  color: #fff;
  background: var(--teal-600);
  box-shadow: 0 6px 14px rgba(22, 119, 255, 0.2);
  transition: background 0.16s var(--ease), opacity 0.16s var(--ease), transform 0.16s var(--ease);
}

.send-btn:hover:not(:disabled) {
  background: var(--teal-700);
  transform: translateY(-1px);
}

.send-btn:disabled {
  opacity: 0.35;
  box-shadow: none;
}

.stop-btn {
  height: 34px;
}

.composer-tip {
  margin-top: 7px;
  color: var(--ink-300);
  font-size: 10.5px;
  text-align: center;
}

.chat-side-mask {
  display: none;
}

/* ---------- 响应式 ---------- */
@media (max-width: 900px) {
  .chat-top {
    min-height: 60px;
    padding: 0 14px;
    gap: 8px;
  }

  .chat-sub {
    display: none;
  }

  .chat-side {
    position: fixed;
    top: 0;
    left: 0;
    z-index: 50;
    height: 100%;
    transform: translateX(-100%);
    transition: transform 0.24s var(--ease);
    box-shadow: var(--shadow-lg);
  }

  .chat-side.open {
    transform: translateX(0);
  }

  .side-close {
    display: grid;
  }

  .chat-side-mask {
    position: fixed;
    inset: 0;
    z-index: 45;
    display: block;
    background: rgba(11, 26, 40, 0.42);
  }

  .chat-menu {
    display: grid;
  }

  .chat-scroll {
    padding: 18px 14px 6px;
  }

  .composer-area {
    width: calc(100% - 24px);
    padding-bottom: 10px;
  }

  .composer-bar {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 8px;
  }

  .composer-opts {
    overflow: visible;
  }

  .composer-opt-main {
    flex-wrap: wrap;
  }

  .composer-send {
    margin-left: 0;
  }

  .opt-select select {
    max-width: 128px;
  }

  .send-hint {
    display: none;
  }

  .opt-range {
    display: none;
  }

  .welcome {
    margin-top: 12px;
  }

  .welcome h2 {
    font-size: 21px;
  }
}

/* ---------- 引用侧栏 ---------- */
.chat-refs {
  display: flex;
  width: 320px;
  flex: 0 0 320px;
  flex-direction: column;
  overflow: hidden;
  border-left: 1px solid var(--line);
  background: var(--surface);
}

.chat-refs-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding: 18px 16px 12px;
  border-bottom: 1px solid var(--line);
}

.chat-refs-title {
  margin: 0;
  color: var(--ink-700);
  font-size: 13px;
  font-weight: 700;
}

.chat-refs-sub {
  margin: 3px 0 0;
  color: var(--ink-400);
  font-size: 11px;
}

.chat-refs-list {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 8px;
  overflow-y: auto;
  padding: 12px;
}

.chat-refs .ref-card {
  background: #ffffff;
}

.chat-refs .ref-card--link {
  cursor: pointer;
}

.chat-refs .ref-card--link:hover {
  border-color: var(--teal-500);
  box-shadow: 0 8px 20px rgba(22, 119, 255, 0.12);
  transform: translateY(-1px);
}

.ref-download {
  width: 22px;
  height: 22px;
  flex: none;
  padding: 4px;
  border-radius: 50%;
  color: var(--teal-600);
  background: var(--teal-050);
  transition: color 0.16s var(--ease), background 0.16s var(--ease);
}

.chat-refs .ref-card--link:hover .ref-download {
  color: #fff;
  background: var(--teal-600);
}

.ref-download-link {
  display: inline-flex;
  flex: none;
}

.reference-modal {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgba(11, 26, 40, 0.48);
}

.reference-dialog {
  display: flex;
  width: min(760px, 100%);
  max-height: min(720px, 90vh);
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  box-shadow: 0 24px 70px rgba(11, 26, 40, 0.24);
}

.reference-dialog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 20px 14px;
  border-bottom: 1px solid var(--line);
}

.reference-dialog-head h2 {
  overflow-wrap: anywhere;
  margin: 0;
  color: var(--ink-800);
  font-size: 15px;
  font-weight: 700;
}

.reference-dialog-head p {
  margin: 4px 0 0;
  color: var(--ink-400);
  font-size: 11px;
}

.reference-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
  padding: 16px 20px 20px;
}

.reference-dialog-chunk {
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fff;
}

.reference-dialog-chunk-head {
  margin-bottom: 6px;
  color: var(--teal-600);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
}

.reference-dialog-chunk-markdown {
  color: var(--ink-700);
  overflow-wrap: anywhere;
}

.reference-empty {
  margin: 0;
  color: var(--ink-400);
  font-size: 12px;
}

.refs-toggle {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.refs-count {
  color: var(--ink-500);
  font-size: 11px;
  font-weight: 700;
}

@media (max-width: 1100px) {
  .chat-refs {
    position: fixed;
    top: 0;
    right: 0;
    bottom: 0;
    z-index: 55;
    width: min(320px, calc(100vw - 20px));
    box-shadow: -12px 0 30px rgba(11, 26, 40, 0.16);
  }
}

</style>
