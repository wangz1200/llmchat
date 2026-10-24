<script setup>
import AppIcon from './AppIcon.vue'

defineProps({
  title: { type: String, default: '暂无数据' },
  desc: { type: String, default: '' },
  icon: { type: String, default: 'inbox' },
})
</script>

<template>
  <div class="empty">
    <div class="empty-icon">
      <AppIcon :name="icon" :size="22" />
    </div>
    <div class="empty-title">{{ title }}</div>
    <p v-if="desc" class="empty-desc">{{ desc }}</p>
    <div v-if="$slots.default" class="empty-actions">
      <slot />
    </div>
  </div>
</template>
