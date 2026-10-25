/**
 * 登录接口。
 *
 * POST /auth/login  { user, password } → Result{ code, msg, data }
 * data: { token, user_id, user, user_name }
 */
import { API_BASE } from './http'

async function post(path, body, token) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body || {}),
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

export function login(user, password) {
  return post('/auth/login', { user, password })
}

export function logout(token) {
  return post('/auth/logout', {}, token)
}

export async function userInfo(token) {
  const response = await fetch(`${API_BASE}/user/info`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!response.ok) {
    throw new Error(`获取用户信息失败（HTTP ${response.status}）`)
  }
  const data = await response.json()
  if (data && typeof data.code === 'number' && data.code !== 0) {
    throw new Error(data.msg || '获取用户信息失败')
  }
  return data?.data ?? data
}
