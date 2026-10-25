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

export function syncFile(fileId, { rebuild = false, chunkSize = 3000 } = {}) {
  return requestJSON('/file/sync', {
    method: 'POST',
    body: JSON.stringify({
      data: [{ file_id: Number(fileId) }],
      rebuild: Boolean(rebuild),
      chunk_size: Number(chunkSize) || 3000,
      image_llm: 'llm',
    }),
  })
}

export function deleteFile(fileId) {
  return requestJSON(`/file?file_id=${encodeURIComponent(fileId)}`, {
    method: 'DELETE',
  })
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
