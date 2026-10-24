<script setup>
import { computed } from 'vue'

const props = defineProps({
  value: { type: Number, default: 0 },
  tone: { type: String, default: 'teal' },
  showValue: { type: Boolean, default: true },
})

const percent = computed(() => Math.max(0, Math.min(100, Math.round(props.value))))
const className = computed(() => `progress progress--${props.tone}`)
</script>

<template>
  <div class="progress-line">
    <div :class="className" role="progressbar" :aria-valuenow="percent" aria-valuemin="0" aria-valuemax="100">
      <span :style="{ width: `${percent}%` }"></span>
    </div>
    <span v-if="showValue" class="progress-value">{{ percent }}%</span>
  </div>
</template>
