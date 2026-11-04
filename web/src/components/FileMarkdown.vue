<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import DOMPurify from 'dompurify'

import { isFileResource, normalizeFileUrl, renderFileMarkdown } from '@/utils/fileMarkdown'

const props = defineProps({ text: { type: String, default: '' } })
const content = ref('')
let controller

watch(() => props.text, async (text) => {
  controller?.abort()
  const request = new AbortController()
  controller = request
  const doc = new DOMParser().parseFromString(renderFileMarkdown(text), 'text/html')
  const tables = new Map()

  for (const image of doc.querySelectorAll('img[src]')) {
    image.setAttribute('src', normalizeFileUrl(image.getAttribute('src')))
    image.setAttribute('loading', 'lazy')
  }

  for (const link of doc.querySelectorAll('a[href]')) {
    const url = normalizeFileUrl(link.getAttribute('href'))
    link.setAttribute('href', url)
    if (isFileResource(url, 'image')) {
      const image = doc.createElement('img')
      image.setAttribute('src', url)
      image.setAttribute('alt', link.textContent || '文档图片')
      image.setAttribute('loading', 'lazy')
      link.replaceWith(image)
    } else if (isFileResource(url, 'table')) {
      const preview = doc.createElement('div')
      preview.className = 'file-table-preview'
      const parent = link.parentElement
      const standalone = parent.tagName === 'P' && parent.textContent.trim() === link.textContent.trim() && parent.children.length === 1
      if (standalone) parent.replaceWith(preview)
      else link.replaceWith(preview)
      link.textContent = '表格加载中…'
      preview.append(link)
      if (!tables.has(url)) tables.set(url, [])
      tables.get(url).push(preview)
    }
  }

  content.value = doc.body.innerHTML
  await Promise.all([...tables].map(async ([url, previews]) => {
    try {
      const response = await fetch(url, { signal: request.signal })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const html = DOMPurify.sanitize(await response.text(), { FORBID_TAGS: ['style'] })
      const tableDoc = new DOMParser().parseFromString(html, 'text/html')
      const nodes = [...tableDoc.querySelectorAll('table')].filter((table) => !table.parentElement.closest('table'))
      if (!nodes.length) throw new Error('表格内容为空')
      for (const element of tableDoc.querySelectorAll('[src], [href]')) {
        for (const attribute of ['src', 'href']) {
          if (!element.hasAttribute(attribute)) continue
          const value = element.getAttribute(attribute)
          const normalized = normalizeFileUrl(value)
          element.setAttribute(attribute, new URL(normalized, new URL(url, window.location.href)).href)
        }
      }
      const tableHtml = DOMPurify.sanitize(nodes.map((table) => table.outerHTML).join(''))
      for (const preview of previews) preview.innerHTML = tableHtml
    } catch {
      for (const preview of previews) {
        preview.classList.add('file-table-error')
        preview.querySelector('a').textContent = '表格加载失败，点击查看'
      }
    }
    if (!request.signal.aborted) content.value = doc.body.innerHTML
  }))
}, { immediate: true })

onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <div class="file-markdown" v-html="content"></div>
</template>

<style scoped>
.file-markdown :deep(.file-table-preview) {
  margin: 10px 0;
  max-width: 100%;
  overflow-x: auto;
}

.file-markdown :deep(.file-table-error) {
  color: var(--ink-500);
}
</style>
