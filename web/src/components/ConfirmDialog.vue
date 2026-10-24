<script setup>
import BaseModal from './BaseModal.vue'
import AppIcon from './AppIcon.vue'

defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '' },
  confirmText: { type: String, default: '确认' },
  cancelText: { type: String, default: '取消' },
  tone: { type: String, default: 'danger' },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['update:open', 'confirm', 'cancel'])

function cancel() {
  emit('update:open', false)
  emit('cancel')
}
</script>

<template>
  <BaseModal
    :open="open"
    :title="title"
    width="420px"
    @update:open="emit('update:open', $event)"
    @close="cancel"
  >
    <div class="confirm-body">
      <span class="confirm-icon" :class="tone">
        <AppIcon :name="tone === 'danger' ? 'alert' : 'info'" :size="20" />
      </span>
      <div>
        <p class="confirm-message">{{ message }}</p>
        <slot />
      </div>
    </div>
    <template #footer="{ close }">
      <button class="btn btn-ghost" type="button" :disabled="loading" @click="close"> {{ cancelText }} </button>
      <button
        class="btn"
        :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
        type="button"
        :disabled="loading"
        @click="emit('confirm')"
      >
        {{ loading ? '处理中…' : confirmText }}
      </button>
    </template>
  </BaseModal>
</template>

<style scoped>
.confirm-body {
  display: flex;
  gap: 14px;
  align-items: flex-start;
}

.confirm-icon {
  display: grid;
  width: 38px;
  height: 38px;
  flex: none;
  place-items: center;
  border-radius: 11px;
  color: var(--blue-600);
  background: var(--blue-100);
}

.confirm-icon.danger {
  color: var(--red-600);
  background: var(--red-100);
}

.confirm-message {
  color: var(--ink-700);
  font-size: 13px;
  line-height: 1.75;
}
</style>
