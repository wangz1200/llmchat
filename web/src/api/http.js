/**
 * 后端接口占位。
 *
 * 当前所有页面使用 `src/mock` 里的演示数据，不会真正发起请求。
 * 接入后端时：
 *   1. 把 USE_MOCK 改为 false；
 *   2. 在 vite.config.js 里启用 /api 代理（后端默认 20000 端口）；
 *   3. 按 app/api/*.py 的路由实现具体接口方法。
 */
export const USE_MOCK = true
export const API_BASE = '/api'

export async function request(path, options = {}) {
  if (USE_MOCK) {
    throw new Error(`Mock 模式未实现接口：${path}`)
  }

  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.token ? { Authorization: options.token } : {}),
      ...options.headers,
    },
    ...options,
  })

  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`
    try {
      const data = await response.json()
      message = data.detail || data.msg || message
    } catch {
      /* 非 JSON 响应 */
    }
    throw new Error(message)
  }

  const data = await response.json()
  if (data && data.code && data.code !== 0) {
    throw new Error(data.msg || '请求失败')
  }
  return data?.data ?? data
}
