<script setup>
import { computed } from 'vue'
import { initials } from '@/utils/format'

const props = defineProps({
  name: { type: String, default: '' },
  size: { type: Number, default: 32 },
  round: { type: Boolean, default: false },
})

const palette = [
  'linear-gradient(135deg, #3d7f8c, #2b5f74)',
  'linear-gradient(135deg, #7d6db3, #5a4d91)',
  'linear-gradient(135deg, #b5793c, #8f5a26)',
  'linear-gradient(135deg, #4b7fa9, #315d82)',
  'linear-gradient(135deg, #4f9179, #336c58)',
  'linear-gradient(135deg, #a9615a, #82443f)',
]

const background = computed(() => {
  const source = String(props.name || '?')
  let hash = 0
  for (const char of source) hash = (hash * 31 + char.codePointAt(0)) % 9973
  return palette[hash % palette.length]
})

const style = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  fontSize: `${Math.max(11, props.size * 0.38)}px`,
  background: background.value,
  borderRadius: props.round ? '50%' : `${Math.round(props.size * 0.32)}px`,
}))
</script>

<template>
  <span class="avatar" :class="{ round }" :style="style" :title="name">{{ initials(name) }}</span>
</template>
