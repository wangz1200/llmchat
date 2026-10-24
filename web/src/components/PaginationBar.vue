<script setup>
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  page: { type: Number, default: 1 },
  pageSize: { type: Number, default: 10 },
  total: { type: Number, default: 0 },
  pageSizes: { type: Array, default: () => [10, 20, 50] },
})

const emit = defineEmits(['update:page', 'update:pageSize'])

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))

const items = computed(() => {
  const count = pageCount.value
  if (count <= 7) return Array.from({ length: count }, (_, index) => index + 1)
  const current = props.page
  const result = [1]
  if (current > 4) result.push('…')
  const start = Math.max(2, current - 1)
  const end = Math.min(count - 1, current + 1)
  for (let page = start; page <= end; page += 1) result.push(page)
  if (current < count - 3) result.push('…')
  result.push(count)
  return result
})

const rangeText = computed(() => {
  if (!props.total) return '共 0 条'
  const from = (props.page - 1) * props.pageSize + 1
  const to = Math.min(props.total, props.page * props.pageSize)
  return `第 ${from}–${to} 条 / 共 ${props.total} 条`
})

function go(page) {
  if (page === '…' || page === props.page) return
  const target = Math.min(pageCount.value, Math.max(1, page))
  emit('update:page', target)
}

function changeSize(event) {
  emit('update:pageSize', Number(event.target.value))
  emit('update:page', 1)
}
</script>

<template>
  <div class="pager">
    <span>{{ rangeText }}</span>
    <span class="spacer"></span>
    <select class="select pager-size" :value="pageSize" aria-label="每页条数" @change="changeSize">
      <option v-for="size in pageSizes" :key="size" :value="size">{{ size }} 条/页</option>
    </select>
    <button class="pager-btn" type="button" :disabled="page <= 1" aria-label="上一页" @click="go(page - 1)">
      <AppIcon name="chevronLeft" :size="15" />
    </button>
    <button
      v-for="(item, index) in items"
      :key="`${item}-${index}`"
      class="pager-btn"
      :class="{ active: item === page }"
      type="button"
      :disabled="item === '…'"
      @click="go(item)"
    >
      {{ item }}
    </button>
    <button
      class="pager-btn"
      type="button"
      :disabled="page >= pageCount"
      aria-label="下一页"
      @click="go(page + 1)"
    >
      <AppIcon name="chevronRight" :size="15" />
    </button>
  </div>
</template>
