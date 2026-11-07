/**
 * 后端接口基础配置。
 *
 * 业务接口（auth/chat/file）直接使用 fetch + API_BASE；
 * 这里保留基础地址、代理约定和统一的占位报错。
 */
export const USE_MOCK = true
export const API_BASE =
  (import.meta.env.VITE_API_BASE || '').trim().replace(/\/+$/, '')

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
