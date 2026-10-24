<script setup>
import { toasts, removeToast } from '@/composables/useToast'
import AppIcon from './AppIcon.vue'

const icons = {
  success: 'checkCircle',
  error: 'alert',
  info: 'info',
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-stack" aria-live="polite">
      <transition-group name="toast">
        <div
          v-for="item in toasts"
          :key="item.id"
          class="toast"
          :class="`toast--${item.type}`"
          role="status"
          @click="removeToast(item.id)"
        >
          <span class="toast-icon">
            <AppIcon :name="icons[item.type] || 'info'" :size="16" />
          </span>
          <span>{{ item.message }}</span>
        </div>
      </transition-group>
    </div>
  </Teleport>
</template>
