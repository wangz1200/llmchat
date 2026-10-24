<script setup>
import AppIcon from './AppIcon.vue'

defineProps({
  label: { type: String, default: '' },
  value: { type: [String, Number], default: '—' },
  unit: { type: String, default: '' },
  hint: { type: String, default: '' },
  icon: { type: String, default: 'chart' },
  tone: { type: String, default: '' },
  trend: { type: String, default: '' },
  trendDirection: { type: String, default: 'up' },
})
</script>

<template>
  <article class="stat-card">
    <div class="stat-top">
      <span class="stat-label">{{ label }}</span>
      <span class="stat-icon" :class="tone">
        <AppIcon :name="icon" :size="16" />
      </span>
    </div>
    <div class="stat-value">
      {{ value }}
      <small v-if="unit">{{ unit }}</small>
    </div>
    <div class="stat-foot">
      <span v-if="trend" :class="trendDirection === 'up' ? 'trend-up' : 'trend-down'">{{ trend }}</span>
      <span>{{ hint }}</span>
    </div>
  </article>
</template>
