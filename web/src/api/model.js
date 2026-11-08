import { API_BASE } from './http'
import { getToken } from '@/utils/auth'

export async function listModels() {
  const token = getToken()
  const response = await fetch(`${API_BASE}/model/list`, {
    headers: token
      ? { Authorization: token.startsWith('Bearer ') ? token : `Bearer ${token}` }
      : {},
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(data?.detail || data?.msg || `模型列表加载失败（HTTP ${response.status}）`)
  }
  if (data?.code !== 0 || !Array.isArray(data?.data?.list)) {
    throw new Error(data?.msg || '模型列表返回格式无效')
  }
  return data.data.list
}
