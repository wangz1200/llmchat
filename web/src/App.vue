<script setup>
import { computed, nextTick, ref } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'

marked.setOptions({ gfm: true, breaks: true })

const API_BASE = 'http://192.168.255.4:20000'
const model = ref('qwen3_5-122b-a10b-ali')
const score = ref(0.3)
// 开发阶段使用 audit.dev 的 admin 测试 Token，也可以在页面顶部输入框中修改。
const DEFAULT_TOKEN = 'Bearer eyJhbGciOiJIUzM4NCIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoxLCJ1c2VyIjoiYWRtaW4ifQ.hNjKioPBaIl1ypfslV6VIDHw8l-tuGmTIFCULGfi5-Lg4t3DjXnFJfc5EMzUiakl'

const token = ref(DEFAULT_TOKEN)
const question = ref('')
const kbEnabled = ref(true)
const messages = ref([])
const activities = ref([])
const isStreaming = ref(false)
const errorMessage = ref('')
const sessionId = ref(0)
const messageList = ref(null)

const canSend = computed(() => (
  question.value.trim().length > 0
  && model.value.trim().length > 0
  && Number.isFinite(Number(score.value))
  && Number(score.value) >= 0
  && Number(score.value) <= 1
  && !isStreaming.value
))
const statusLabel = computed(() => isStreaming.value ? '正在连接' : '已就绪')

async function ensureSession() {
  if (sessionId.value) return
  const response = await fetch(`${API_BASE}/chat/session/id`, {
    headers: { Authorization: token.value.trim() },
  })
  if (!response.ok) throw new Error(`会话创建失败（HTTP ${response.status}）`)
  const result = await response.json()
  sessionId.value = result.data?.sid || 0
}

function scrollToBottom() {
  nextTick(() => {
    if (messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight
  })
}

function addActivity(item) {
  const key = item.tool_call_id || item.name || `${Date.now()}-${Math.random()}`
  const index = activities.value.findIndex((activity) => activity.key === key)
  const activity = {
    key,
    name: item.name || '系统事件',
    content: item.content || '',
    status: item.status || 'finished',
  }
  if (index >= 0) activities.value[index] = activity
  else activities.value.push(activity)
}

function renderMarkdown(content) {
  return DOMPurify.sanitize(marked.parse(content || '', { async: false }))
}

function handleEvent(item, assistantMessage) {
  if (!item || typeof item !== 'object') return
  if (item.role === 'assistant' && item.thinking !== true && item.content) {
    assistantMessage.content += item.content
  } else if (item.role === 'assistant' && item.thinking === true && item.content) {
    assistantMessage.thinking += item.content
  } else if (item.role === 'tool') {
    addActivity(item)
  } else if (item.role === 'reference' && item.content) {
    assistantMessage.references.push(item.content)
  }
  scrollToBottom()
}

async function readSse(response, assistantMessage) {
  if (!response.body) throw new Error('服务未返回可读取的 SSE 流')
  if (!response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new Error(`服务返回的不是 SSE（${response.headers.get('content-type') || '未知内容类型'}）`)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let finished = false

  const consume = (block) => {
    const data = []
    for (const line of block.split(/\r\n|\n|\r/)) {
      if (!line || line.startsWith(':')) continue
      const separator = line.indexOf(':')
      const field = separator < 0 ? line : line.slice(0, separator)
      if (field === 'data') data.push(separator < 0 ? '' : line.slice(separator + 1).replace(/^ /, ''))
    }
    if (!data.length) return
    const payload = data.join('\n')
    if (payload === '[DONE]') {
      finished = true
      return
    }
    const item = JSON.parse(payload)
    handleEvent(item, assistantMessage)
    if (item.role === 'assistant' && item.status === 'finished') finished = true
  }

  while (!finished) {
    const { value, done } = await reader.read()
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
    const blocks = buffer.split(/\r\n\r\n|\n\n|\r\r/)
    buffer = blocks.pop() || ''
    for (const block of blocks) consume(block)
    if (done) {
      if (buffer.trim()) consume(buffer)
      break
    }
  }
  if (finished) await reader.cancel()
  else throw new Error('SSE 连接提前结束，未收到回答完成事件。请检查后端日志或网络连接。')
}

async function sendMessage() {
  if (!canSend.value) return
  errorMessage.value = ''
  activities.value = []
  const content = question.value.trim()
  question.value = ''
  messages.value.push({ role: 'user', content })
  messages.value.push({ role: 'assistant', content: '', thinking: '', references: [] })
  // Use Vue's reactive proxy so every SSE chunk immediately updates the view.
  const assistantMessage = messages.value[messages.value.length - 1]
  isStreaming.value = true
  scrollToBottom()

  try {
    await ensureSession()
    const response = await fetch(`${API_BASE}/chat/chat`, {
      method: 'POST',
      headers: {
        Authorization: token.value.trim(),
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        content,
        session_id: sessionId.value,
        model: model.value.trim(),
        kb: kbEnabled.value,
        db: null,
        thinking: false,
        score: Number(score.value),
      }),
    })
    if (!response.ok) {
      let detail = `请求失败（HTTP ${response.status}）`
      try {
        const data = await response.json()
        detail = data.detail || data.msg || detail
      } catch { /* SSE/HTML 错误响应 */ }
      throw new Error(detail)
    }
    await readSse(response, assistantMessage)
    if (!assistantMessage.content && !assistantMessage.thinking) {
      assistantMessage.content = '服务已结束本次请求，但没有返回可展示的文本。'
    }
  } catch (error) {
    errorMessage.value = error.message || '请求失败，请检查服务和 Token。'
    assistantMessage.content = '本次请求没有完成。'
  } finally {
    isStreaming.value = false
    scrollToBottom()
  }
}

function handleKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    sendMessage()
  }
}

function newChat() {
  if (isStreaming.value) return
  messages.value = []
  activities.value = []
  errorMessage.value = ''
  sessionId.value = 0
}
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark">L</div>
        <div>
          <div class="brand-name">LLMChat</div>
          <div class="brand-subtitle">智能问答工作台</div>
        </div>
      </div>

      <button class="new-chat" type="button" @click="newChat">
        <span class="plus">＋</span>
        <span>新建对话</span>
      </button>

      <div class="sidebar-section">
        <div class="section-label">当前能力</div>
        <div class="mode-card active">
          <span class="mode-icon">✦</span>
          <div>
            <strong>知识问答</strong>
            <small>检索文档与知识库</small>
          </div>
          <span class="mode-dot"></span>
        </div>
      </div>

      <div class="sidebar-footer">
        <div class="server-line"><span class="live-dot"></span> 本地服务已配置</div>
        <div class="server-address">192.168.255.4:20000</div>
      </div>
    </aside>

    <main class="main-panel">
      <header class="topbar">
        <div>
          <div class="eyebrow">CONVERSATION</div>
          <h1>知识问答</h1>
        </div>
        <div class="topbar-actions">
          <div class="request-options">
            <label class="option-field model-option">
              <span>模型</span>
              <select v-model="model" :disabled="isStreaming">
                <option value="qwen3_5-122b-a10b-ali">阿里 · qwen3_5-122b-a10b-ali</option>
                <option value="deepseek-flash">DeepSeek · deepseek-flash</option>
              </select>
            </label>
            <label class="option-field score-option">
              <span>检索阈值</span>
              <input v-model.number="score" type="number" min="0" max="1" step="0.05" :disabled="isStreaming" />
            </label>
          </div>
          <label class="token-field" title="开发阶段可在这里修改 Token">
            <span>Token</span>
            <input v-model="token" type="password" spellcheck="false" />
          </label>
          <span class="connection-status"><span class="status-dot" :class="{ busy: isStreaming }"></span>{{ statusLabel }}</span>
        </div>
      </header>

      <section ref="messageList" class="conversation" :class="{ empty: messages.length === 0 }">
        <div v-if="messages.length === 0" class="welcome">
          <div class="welcome-orbit"><span>✦</span></div>
          <div class="welcome-kicker">ASK YOUR KNOWLEDGE BASE</div>
          <h2>从你的知识库开始探索</h2>
          <p>询问会议纪要、制度文档或业务资料，答案会随着检索结果实时生成。</p>
          <div class="suggestions">
            <button type="button" @click="question = '知识库中有哪些文档？'">知识库中有哪些文档？</button>
            <button type="button" @click="question = '请总结最近的会议纪要。'">总结最近的会议纪要</button>
          </div>
        </div>

        <div v-for="(message, index) in messages" :key="index" class="message-row" :class="message.role">
          <div v-if="message.role === 'assistant'" class="avatar assistant-avatar">✦</div>
          <div class="message-body">
            <div class="message-meta">{{ message.role === 'user' ? '你' : 'LLMChat' }}</div>
            <div class="bubble" :class="message.role">
              <div v-if="message.thinking" class="thinking">{{ message.thinking }}</div>
              <div v-if="message.role === 'assistant'" class="message-content markdown-content" v-html="renderMarkdown(message.content || (isStreaming && index === messages.length - 1 ? '正在整理检索结果…' : ''))"></div>
              <div v-else class="message-content">{{ message.content }}</div>
              <details v-if="message.references?.length" class="references">
                <summary>本次回答引用 {{ message.references.length }} 组知识</summary>
                <pre v-for="(reference, refIndex) in message.references" :key="refIndex">{{ reference }}</pre>
              </details>
            </div>
          </div>
          <div v-if="message.role === 'user'" class="avatar user-avatar">你</div>
        </div>

        <div v-if="activities.length" class="activity-panel">
          <div class="activity-title">处理过程</div>
          <div v-for="activity in activities" :key="activity.key" class="activity-item">
            <span class="activity-state" :class="activity.status"></span>
            <span>{{ activity.name }}</span>
            <small>{{ activity.status === 'running' ? '运行中' : '已完成' }}</small>
          </div>
        </div>
      </section>

      <footer class="composer-wrap">
        <div v-if="errorMessage" class="error-banner">{{ errorMessage }}</div>
        <div class="composer">
          <textarea v-model="question" :disabled="isStreaming" placeholder="输入你的问题…" rows="1" @keydown="handleKeydown"></textarea>
          <button class="send-button" type="button" :disabled="!canSend" aria-label="发送" @click="sendMessage">↑</button>
        </div>
        <div class="composer-hint">
          <label class="switch-label"><input v-model="kbEnabled" type="checkbox" /><span class="switch"></span>启用知识问答</label>
          <span>Enter 发送 · Shift + Enter 换行</span>
        </div>
      </footer>
    </main>
  </div>
</template>
