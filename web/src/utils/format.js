const pad = (value) => String(value).padStart(2, '0')

function toDate(value) {
  if (value instanceof Date) return value
  if (typeof value === 'number') return new Date(value)
  return new Date(value || Date.now())
}

/** 2026-10-24 21:05 */
export function formatDateTime(value) {
  const date = toDate(value)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(
    date.getMinutes()
  )}`
}

/** 2026-10-24 */
export function formatDate(value) {
  const date = toDate(value)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** 21:05 */
export function formatTime(value) {
  const date = toDate(value)
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 刚刚 / 5 分钟前 / 3 小时前 / 昨天 18:20 / 3 天前 / 2026-09-12 */
export function relativeTime(value) {
  const date = toDate(value)
  const diff = Date.now() - date.getTime()
  if (diff < 60 * 1000) return '刚刚'
  if (diff < 60 * 60 * 1000) return `${Math.floor(diff / 60000)} 分钟前`

  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  const startOfDay = new Date(date)
  startOfDay.setHours(0, 0, 0, 0)
  const dayGap = Math.round((startOfToday - startOfDay) / 86400000)

  if (dayGap === 0) return `今天 ${formatTime(date)}`
  if (dayGap === 1) return `昨天 ${formatTime(date)}`
  if (dayGap < 7) return `${dayGap} 天前`
  return formatDate(date)
}

/** 1.2 MB */
export function formatBytes(bytes = 0) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / 1024 ** index
  return `${value >= 100 || index === 0 ? Math.round(value) : value.toFixed(1)} ${units[index]}`
}

/** 1 分 23 秒 */
export function formatDuration(seconds = 0) {
  if (seconds < 60) return `${Math.round(seconds)} 秒`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  return `${hours} 小时 ${minutes % 60} 分`
}

export function truncate(text = '', length = 20) {
  const chars = Array.from(String(text))
  return chars.length > length ? `${chars.slice(0, length).join('')}…` : String(text)
}

export function initials(name = '') {
  const value = String(name).trim()
  if (!value) return '?'
  const chars = Array.from(value)
  return chars.length > 1 ? chars.slice(0, 2).join('') : chars[0].toUpperCase()
}

export function debounce(fn, wait = 200) {
  let timer = 0
  return (...args) => {
    clearTimeout(timer)
    timer = setTimeout(() => fn(...args), wait)
  }
}
