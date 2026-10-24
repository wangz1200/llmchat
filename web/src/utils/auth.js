/**
 * 演示用的登录态。
 *
 * 默认视为已登录（打开页面即可浏览管理后台）；点击「退出登录」后写入
 * `llmchat.auth = 0`，路由守卫会把未登录用户送回登录页。
 */
const AUTH_KEY = 'llmchat.auth'
const USER_KEY = 'llmchat.user'

export const defaultUser = {
  user: 'admin',
  name: '系统管理员',
  role: 'admin',
  email: 'admin@llmchat.cn',
}

export function isAuthed() {
  return localStorage.getItem(AUTH_KEY) !== '0'
}

export function login(user) {
  localStorage.setItem(AUTH_KEY, '1')
  localStorage.setItem(USER_KEY, JSON.stringify(user || defaultUser))
}

export function logout() {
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
