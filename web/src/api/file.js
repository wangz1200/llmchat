/**
 * 知识库文件接口。
 */
import { API_BASE } from './http'
import { getToken } from '@/utils/auth'

async function requestJSON(path, options = {}) {
  const token = getToken()
  const isForm = options.body instanceof FormData
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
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

export function listFiles({
  fileName = '',
  fileExt = '',
  pageNo = 1,
  pageSize = 200,
} = {}) {
  const params = new URLSearchParams({
    file_name: fileName,
    file_ext: fileExt,
    page_no: String(pageNo),
    page_size: String(pageSize),
  })
  return requestJSON(`/file/list?${params.toString()}`)
}

export function listFileChunks(fileId) {
  const params = new URLSearchParams({
    file_id: String(fileId),
    parent: 'true',
    type: 'file.text',
  })
  return requestJSON(`/file/chunk?${params.toString()}`)
}

export function getSyncOptions() {
  return requestJSON('/file/sync/options')
}

export function syncFile(fileId, { rebuild = false, chunkSize = 3000, vlm = 'vlm' } = {}) {
  return requestJSON('/file/sync', {
    method: 'POST',
    body: JSON.stringify({
      data: [{ file_id: Number(fileId) }],
      rebuild: Boolean(rebuild),
      chunk_size: Number(chunkSize) || 3000,
      vlm,
    }),
  })
}

export function deleteFile(fileId) {
  return requestJSON(`/file?file_id=${encodeURIComponent(fileId)}`, {
    method: 'DELETE',
  })
}

export async function downloadFile(file) {
  const token = getToken()
  const response = await fetch(
    `${API_BASE}/file/download?file_id=${encodeURIComponent(file.id)}`,
    {
      headers: token
        ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` }
        : {},
    },
  )
  if (!response.ok) {
    let message = `下载失败（HTTP ${response.status}）`
    try {
      const data = await response.json()
      message = data.detail || data.msg || message
    } catch {
      /* 非 JSON 响应 */
    }
    throw new Error(message)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  const ext = String(file.ext || '').replace(/^\./, '')
  const name = String(file.name || '').trim() || '文档'
  anchor.href = url
  anchor.download = ext && !name.toLowerCase().endsWith(`.${ext.toLowerCase()}`)
    ? `${name}.${ext}`
    : name
  try {
    document.body.appendChild(anchor)
    anchor.click()
  } finally {
    anchor.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

export function uploadFile({
  file,
  name = '',
  type = 'kb',
  remark = '',
  vector = '',
} = {}) {
  const form = new FormData()
  form.append('file', file)
  if (name) form.append('name', name)
  form.append('type', type)
  form.append('remark', remark)
  form.append('vector', vector)
  return requestJSON('/file', {
    method: 'POST',
    body: form,
  })
}
