/**
 * 报告接口（报告正文与模板）。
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

export function listReports({
  name = '',
  type = '',
  status = '',
  pageNo = 1,
  pageSize = 10,
} = {}) {
  const params = new URLSearchParams({
    page_no: String(pageNo),
    page_size: String(pageSize),
  })
  if (name) params.set('report_name', name)
  if (type) params.set('type', type)
  if (status) params.set('status', status)
  return requestJSON(`/report/list?${params.toString()}`)
}

export function getReport(reportId) {
  return requestJSON(`/report?report_id=${encodeURIComponent(reportId)}`)
}

export function deleteReport(reportId) {
  return requestJSON(`/report?report_id=${encodeURIComponent(reportId)}`, {
    method: 'DELETE',
  })
}

export function listTemplates({
  name = '',
  type = '',
  pageNo = 1,
  pageSize = 10,
} = {}) {
  const params = new URLSearchParams({
    page_no: String(pageNo),
    page_size: String(pageSize),
  })
  if (name) params.set('template_name', name)
  if (type) params.set('type', type)
  return requestJSON(`/report/template/list?${params.toString()}`)
}

export function getTemplate(templateId) {
  return requestJSON(
    `/report/template?template_id=${encodeURIComponent(templateId)}`,
  )
}

export function uploadTemplate({
  file,
  name = '',
  type = '',
  remark = '',
} = {}) {
  const form = new FormData()
  form.append('file', file)
  if (name) form.append('name', name)
  if (type) form.append('type', type)
  if (remark) form.append('remark', remark)
  return requestJSON('/report/template/upload', {
    method: 'POST',
    body: form,
  })
}

export function deleteTemplate(templateId) {
  return requestJSON(
    `/report/template?template_id=${encodeURIComponent(templateId)}`,
    { method: 'DELETE' },
  )
}

export async function downloadReport(report) {
  const token = getToken()
  const response = await fetch(
    `${API_BASE}/report/download?report_id=${encodeURIComponent(report.id)}`,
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
  anchor.href = url
  anchor.download = `${report.name || '报告'}.docx`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
