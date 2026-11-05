import { API_BASE } from './http'
import { getToken } from '@/utils/auth'

async function requestJSON(path, options = {}) {
  const token = getToken()
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new Error(data?.detail || `请求失败（HTTP ${response.status}）`)
  if (data && typeof data.code === 'number' && data.code !== 0) throw new Error(data.msg || '请求失败')
  return data?.data ?? data
}

export function listUsers({ keyword = '', pageNo = 1, pageSize = 10 } = {}) {
  const params = new URLSearchParams({ keyword, page_no: String(pageNo), page_size: String(pageSize) })
  return requestJSON(`/user/list?${params}`)
}

export function createUser({ user, name = '', password, remark = '' }) {
  return requestJSON('/user', { method: 'POST', body: JSON.stringify({ user, name, password, remark }) })
}

export function updateUser(userId, data) {
  return requestJSON('/user', { method: 'PUT', body: JSON.stringify({ ...data, user_id: userId }) })
}

export function deleteUser(userId) {
  return requestJSON('/user', { method: 'DELETE', body: JSON.stringify({ user_id: userId }) })
}

export function resetUserPassword(userId, password) {
  return updateUser(userId, { password })
}
