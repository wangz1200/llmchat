/**
 * 问答接口（SSE）。
 *
 * 后端事件格式见 doc/chat问答接口.md：
 *   data: {"id":"…","role":"assistant","content":"…","thinking":false}
 *   data: {"id":"…","role":"assistant","content":"…","thinking":true}
 *   data: {"id":"…","role":"tool","name":"search","content":"…","status":"running"}
 *   data: {"id":"…","role":"reference","content":"[{\"file_id\":… ,\"name\":… ,\"chunk_ids\":…}]"}
 *   data: {"id":"","role":"assistant","content":"","thinking":false,"status":"finished"}
 *
 * 这里把后端帧转换成页面使用的语义事件：
 *   thinking-start / thinking / thinking-end / tool / reference / content / done
 */
import { API_BASE } from './http'
import { getToken } from '@/utils/auth'

const auditChat = import.meta.env.VITE_CHAT_MODEL_PROFILE === 'audit'

export const models = auditChat ? [
  { value: 'llm', label: 'Qwen3.8-27B', desc: '审计问答' },
] : [
  { value: 'qwen3_5-122b-a10b-ali', label: 'Qwen3.5 122B', desc: '长文档理解' },
  { value: 'deepseek-flash', label: 'DeepSeek Flash', desc: '低延迟问答' },
]

export const DEFAULT_CHAT_MODEL = models[0].value

const MODEL_ALIAS = {
  gxllm: 'qwen3_5-122b-a10b-ali',
  llm: 'qwen3_5-122b-a10b-ali',
  'deepseek-reasoner': 'deepseek-flash',
}

export function resolveModel(value) {
  if (auditChat) return DEFAULT_CHAT_MODEL
  return MODEL_ALIAS[value] || value || DEFAULT_CHAT_MODEL
}

export async function newSessionId() {
  const token = getToken()
  const response = await fetch(`${API_BASE}/chat/session/id`, {
    headers: token
      ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` }
      : {},
  })
  if (!response.ok) {
    throw new Error(`获取会话 ID 失败（HTTP ${response.status}）`)
  }
  const data = await response.json()
  if (data && typeof data.code === 'number' && data.code !== 0) {
    throw new Error(data.msg || '获取会话 ID 失败')
  }
  return Number(data?.data?.sid || 0)
}

async function requestJSON(path, options = {}) {
  const token = getToken()
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token
        ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` }
        : {}),
      ...(options.headers || {}),
    },
  })
  let data = null
  try {
    data = await response.json()
  } catch {
    /* 非 JSON 响应 */
  }
  if (!response.ok) {
    throw new Error(data?.detail || `请求失败（HTTP ${response.status}）`)
  }
  if (data && typeof data.code === 'number' && data.code !== 0) {
    throw new Error(data.msg || '请求失败')
  }
  return data?.data ?? data
}

export function listSessions(pageNo = 1, pageSize = 50) {
  return requestJSON(
    `/chat/session/list?page_no=${pageNo}&page_size=${pageSize}`,
  )
}

export function listLogs(sessionId) {
  return requestJSON(`/chat/log?session_id=${numericSession(sessionId)}`)
}

export function deleteSession(sessionId) {
  return requestJSON(
    `/chat/session?session_id=${numericSession(sessionId)}`,
    { method: 'DELETE' },
  )
}

/**
 * 后端 chat_log.session_id 是 bigint，前端本地会话 id 可能是字符串。
 * 数字字符串直接用；其它字符串做一个稳定哈希，保证同一会话 id 不变。
 */
export function numericSession(id) {
  if (typeof id === 'number' && Number.isFinite(id)) return Math.trunc(id)
  const text = String(id || '').trim()
  if (!text) return 0
  if (/^\d+$/.test(text)) return Number(text)
  let hash = 0
  for (let index = 0; index < text.length; index += 1) {
    hash = (hash * 31 + text.charCodeAt(index)) % 9007199254740000
  }
  return hash
}

function parseReferences(value) {
  let data = value
  for (let depth = 0; depth < 2 && typeof data === 'string'; depth += 1) {
    const text = data.trim()
    if (!text) return []
    try {
      data = JSON.parse(text)
    } catch {
      return text
        .split('\n')
        .map((name) => name.trim())
        .filter(Boolean)
        .map((name) => ({ name, url: '', chunk_ids: [], chunks: [] }))
    }
  }

  for (let depth = 0; depth < 3 && data && !Array.isArray(data) && typeof data === 'object'; depth += 1) {
    const wrapped = data.references || data.refs || data.items || data.data
    if (wrapped) {
      data = wrapped
    } else {
      data = [data]
    }
  }
  if (!Array.isArray(data)) return []

  return data
    .map((item) => {
      if (typeof item === 'string') {
        return { name: item.trim(), url: '', chunk_ids: [], chunks: [] }
      }
      if (!item || typeof item !== 'object') return null
      const fileId = String(item.file_id ?? item.id ?? '')
      const name = String(item.name || item.file_name || item.filename || (fileId ? `文件 ${fileId}` : '')).trim()
      const rawChunks = item.chunks ?? item.chunk ?? []
      const chunks = Array.isArray(rawChunks)
        ? rawChunks
        : Object.entries(rawChunks || {}).map(([id, chunk]) => (
            typeof chunk === 'string' ? { id, text: chunk } : { id, ...chunk }
          ))
      const chunkIds = Array.isArray(item.chunk_ids)
        ? item.chunk_ids.map(String)
        : chunks.map((chunk) => String(chunk?.id || '')).filter(Boolean)
      return {
        file_id: fileId,
        name,
        url: String(item.url || ''),
        chunk_ids: chunkIds,
        chunks: chunks.map((chunk) => ({
          id: String(chunk?.id || ''),
          text: String(chunk?.text || ''),
        })),
      }
    })
    .filter((item) => item?.name)
}

export async function* streamChat({
  prompt,
  model,
  useKb = true,
  deepThinking = false,
  wikiScore = 0.2,
  chunkScore = 0.55,
  filterChunk = false,
  sessionId = 0,
  signal,
} = {}) {
  const controller = new AbortController()
  const abort = () => controller.abort()
  let timer
  if (signal?.addEventListener) {
    if (signal.aborted) abort()
    signal.addEventListener('abort', abort, { once: true })
  } else if (signal) {
    if (signal.cancelled) abort()
    timer = setInterval(() => {
      if (signal.cancelled) abort()
    }, 100)
  }
  let reader
  let thinkingOpen = false
  let finished = false

  try {
    const token = getToken()
    const response = await fetch(`${API_BASE}/chat/chat`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(token
          ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` }
          : {}),
      },
      body: JSON.stringify({
        content: prompt,
        session_id: numericSession(sessionId),
        model: resolveModel(model),
        kb: Boolean(useKb),
        thinking: Boolean(deepThinking),
        wiki_score: Number(wikiScore) || 0,
        chunk_score: Number(chunkScore) || 0,
        filter_chunk: Boolean(filterChunk),
        messages: null,
        db: null,
      }),
      signal: controller.signal,
    })

    if (!response.ok) {
      let message = `请求失败（HTTP ${response.status}）`
      try {
        const data = await response.json()
        message = data.detail || data.msg || message
      } catch {
        /* 非 JSON 响应 */
      }
      throw new Error(message)
    }
    if (!response.body) {
      throw new Error('当前浏览器不支持流式响应')
    }

    reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    const handle = (payload) => {
      const events = []
      if (!payload) return events
      if (payload === '[DONE]') {
        finished = true
        return events
      }
      let item
      try {
        item = JSON.parse(payload)
      } catch {
        throw new Error('流式响应格式错误，请重试')
      }
      const role = String(item.role || '')
      if (role === 'error' || item.status === 'error') {
        throw new Error(item.content || item.message || '生成失败，请重试')
      }
      if (role === 'assistant') {
        if (item.status === 'finished') finished = true
        const text = String(item.content || '')
        if (text) {
          if (item.thinking) {
            if (!thinkingOpen) {
              thinkingOpen = true
              events.push({ type: 'thinking-start' })
            }
            events.push({ type: 'thinking', text })
          } else {
            if (thinkingOpen) {
              thinkingOpen = false
              events.push({ type: 'thinking-end' })
            }
            events.push({ type: 'content', text })
          }
        }
      } else if (role === 'tool') {
        events.push({
          type: 'tool',
          name: item.name || 'tool',
          detail: item.content || '',
          status: item.status === 'running' ? 'running' : 'done',
        })
      } else if (role === 'reference') {
        const refs = parseReferences(item.content ?? item.references ?? item.refs ?? item.data)
        if (refs.length) events.push({ type: 'reference', refs })
      }
      return events
    }

    const parseBlock = (block) => handle(block.split(/\r?\n/)
      .filter(line => line.startsWith('data:'))
      .map(line => line.slice(5).replace(/^ /, ''))
      .join('\n').trim())

    while (!finished) {
      const { value, done } = await reader.read()
      if (done) {
        buffer += decoder.decode()
        if (buffer.trim()) {
          for (const event of parseBlock(buffer)) yield event
        }
        break
      }
      buffer += decoder.decode(value, { stream: true })
      let index = buffer.search(/\r?\n\r?\n/)
      while (index >= 0) {
        const block = buffer.slice(0, index)
        const rest = buffer.slice(index)
        const separator = rest.match(/^\r?\n\r?\n/)[0]
        buffer = buffer.slice(index + separator.length)
        for (const event of parseBlock(block)) yield event
        if (finished) break
        index = buffer.search(/\r?\n\r?\n/)
      }
    }

    if (controller.signal.aborted) throw new DOMException('请求已取消', 'AbortError')
    if (!finished) throw new Error('回答未完整返回，连接已结束，请重试')
    if (thinkingOpen) yield { type: 'thinking-end' }
    yield { type: 'done' }
  } finally {
    clearInterval(timer)
    signal?.removeEventListener?.('abort', abort)
    controller.abort()
    if (reader) {
      try {
        await reader.cancel()
      } catch {
        /* 请求终止或连接已关闭 */
      }
      reader.releaseLock()
    }
  }
}
