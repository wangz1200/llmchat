import { API_BASE } from '@/api/http'
import { plainText, renderMarkdown } from './markdown'

const apiBase = API_BASE.replace(/\/$/, '')
const serverBase = 'http://<#|SERVER_BASE_URL|#>'

export function normalizeFileUrl(url) {
  const value = String(url || '').trim()
  if (value.startsWith(serverBase)) return `${apiBase}${value.slice(serverBase.length)}`
  if (/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/file\//i.test(value)) {
    return `${apiBase}${value.replace(/^https?:\/\/[^/]+/i, '')}`
  }
  if (value.startsWith('/file/')) return `${apiBase}${value}`
  return value
}

export function isFileResource(url, kind) {
  const value = normalizeFileUrl(url)
  if (!value.startsWith(`${apiBase}/file/`)) return false
  const path = value.slice(apiBase.length)
  return kind === 'table'
    ? /^\/file\/\d+\/table\/[^/?#]+\.html(?:[?#].*)?$/i.test(path)
    : /^\/file\/\d+\/media\/[^/?#]+\.(png|jpe?g|gif|webp|bmp|svg|avif)(?:[?#].*)?$/i.test(path)
}

function escapeAttribute(value) {
  return value.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

export function renderFileMarkdown(markdown = '') {
  const text = String(markdown || '')
    .replace(
      /!\[([\s\S]*?)\]\(((?:https?:\/\/[^\s)]+)?\/file\/\d+\/media\/[^\s)]+)\)/g,
      (_, description, url) => `<img src="${escapeAttribute(normalizeFileUrl(url))}" alt="${escapeAttribute(plainText(description, 160))}" loading="lazy">`,
    )
    .replace(
      /\]\((https?:\/\/[^\s)]+|\/file\/[^\s)]+)\)/g,
      (_, url) => `](${normalizeFileUrl(url)})`,
    )
    .replace(
      /^[ \t]*((?:https?:\/\/[^\s]+)?\/file\/\d+\/(?:table|media)\/[^\s]+)[ \t]*$/gm,
      (_, url) => `[${isFileResource(url, 'table') ? '查看表格' : '查看图片'}](${normalizeFileUrl(url)})`,
    )
    .replace(/\b(src|href)=(['"])(.*?)\2/gi, (_, name, quote, url) => (
      `${name}=${quote}${escapeAttribute(normalizeFileUrl(url.replace(/&amp;/g, '&')))}${quote}`
    ))
  return renderMarkdown(text)
}
