/**
 * 任务接口。
 */
import { API_BASE } from './http'
import { getToken } from '@/utils/auth'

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

export function createTask({
  name,
  type,
  data = {},
  remark = '',
}) {
  return requestJSON('/task', {
    method: 'POST',
    body: JSON.stringify({
      data: {
        name,
        type,
        data,
        remark,
      },
    }),
  })
}

export function listTasks({
  pageNo = 1,
  pageSize = 50,
  type = '',
  status = '',
  name = '',
} = {}) {
  const params = new URLSearchParams({
    page_no: String(pageNo),
    page_size: String(pageSize),
  })
  if (type) params.set('task_type', type)
  if (status) params.set('task_status', status)
  if (name) params.set('task_name', name)
  return requestJSON(`/task/list?${params.toString()}`)
}

export function taskLogs(taskId) {
  return requestJSON(`/task/log?task_id=${encodeURIComponent(taskId)}`)
}

export function runTask(taskId) {
  return requestJSON('/task/run', {
    method: 'POST',
    body: JSON.stringify({ task_id: Number(taskId) }),
  })
}

export function resetTask(taskId) {
  return requestJSON('/task/reset', {
    method: 'POST',
    body: JSON.stringify({ task_id: Number(taskId) }),
  })
}

export function deleteTask(taskId) {
  return requestJSON(`/task?task_id=${encodeURIComponent(taskId)}`, {
    method: 'DELETE',
  })
}
