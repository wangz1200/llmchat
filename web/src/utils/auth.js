/**
 * 登录态与用户信息。
 *
 * 登录成功后保存 token（localStorage），后续请求用 `Authorization: Bearer <token>`。
 */
const AUTH_KEY = 'llmchat.auth'
const USER_KEY = 'llmchat.user'
const TOKEN_KEY = 'llmchat.token'

export const defaultUser = {
  user: 'admin',
  name: '系统管理员',
  role: 'admin',
  email: 'admin@llmchat.cn',
}

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function isAuthed() {
  return Boolean(getToken())
}

export function saveUser(user) {
  localStorage.setItem(USER_KEY, JSON.stringify(user || defaultUser))
}

export function saveAuth(data) {
  const token = String(data?.token || '').trim()
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  }
  localStorage.setItem(AUTH_KEY, '1')
  saveUser({
    user: data?.user || '',
    name: data?.user_name || data?.user || '',
    user_id: data?.user_id,
    role: 'admin',
    email: '',
  })
}

export function logout() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.setItem(AUTH_KEY, '0')
}

export function currentUser() {
  try {
    const cached = JSON.parse(localStorage.getItem(USER_KEY) || 'null')
    return cached || defaultUser
  } catch {
    return defaultUser
  }
}
