<script setup>
import { computed } from 'vue'

const props = defineProps({
  label: { type: String, default: '' },
  tone: { type: String, default: 'gray' },
  dot: { type: Boolean, default: true },
})

const className = computed(() => `badge badge--${props.tone}`)
</script>

<template>
  <span :class="className">
    <span v-if="dot" class="dot"></span>
    <slot>{{ label }}</slot>
  </span>
</template>
