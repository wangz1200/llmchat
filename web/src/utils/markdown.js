import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { API_BASE } from '@/api/http'

marked.setOptions({
  gfm: true,
  breaks: true,
})

// 预览时解析服务地址占位符，兼容旧文档的 url 属性。
const serverBase = /^http:\/\/(?:<|&lt;)(?:#\|SERVER_BASE_URL\|#|\|#SERVER_BASE_URL#\|)(?:>|&gt;)/
DOMPurify.addHook('beforeSanitizeAttributes', (node) => {
  if (node.nodeName !== 'IMG' && node.nodeName !== 'TABLE') return
  const src = node.getAttribute('src') || node.getAttribute('url')
  if (src) node.setAttribute('src', src.replace(serverBase, API_BASE))
  node.removeAttribute('url')
})

/**
 * 把 Markdown 渲染为可安全插入的 HTML。
 * 流式输出时每次追加内容都会重新渲染，因此这里统一做 XSS 清洗。
 */
export function renderMarkdown(text = '') {
  const html = marked.parse(String(text || ''), { async: false })
  return DOMPurify.sanitize(html, {
    ADD_TAGS: ['img'],
    ADD_ATTR: ['src', 'alt', 'width', 'height'],
  })
}

/** 纯文本摘录，用于会话列表预览。 */
export function plainText(markdown = '', length = 60) {
  const text = String(markdown || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_`~|-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  const chars = Array.from(text)
  return chars.length > length ? `${chars.slice(0, length).join('')}…` : text
}
