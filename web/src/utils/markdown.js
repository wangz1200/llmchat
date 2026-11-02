import DOMPurify from 'dompurify'
import { marked } from 'marked'

marked.setOptions({
  gfm: true,
  breaks: true,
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
