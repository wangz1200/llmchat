<script setup>
import { onBeforeUnmount, onMounted, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  width: { type: String, default: '520px' },
  closeOnMask: { type: Boolean, default: true },
})

const emit = defineEmits(['update:open', 'close'])

function close() {
  emit('update:open', false)
  emit('close')
}

function onKeydown(event) {
  if (event.key === 'Escape' && props.open) close()
}

function onMask() {
  if (props.closeOnMask) close()
}

watch(
  () => props.open,
  (open) => {
    document.body.style.overflow = open ? 'hidden' : ''
  }
)

onMounted(() => window.addEventListener('keydown', onKeydown))

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
})
</script>

<template>
  <Teleport to="body">
    <transition name="modal">
      <div v-if="open" class="modal-mask" @mousedown.self="onMask">
        <section
          class="modal"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          :style="{ '--modal-w': width }"
        >
          <header class="modal-head">
            <div class="modal-head-text">
              <h2 class="modal-title">{{ title }}</h2>
              <p v-if="subtitle" class="modal-sub">{{ subtitle }}</p>
            </div>
            <button class="icon-btn" type="button" aria-label="关闭" @click="close">
              <AppIcon name="close" :size="17" />
            </button>
          </header>
          <div class="modal-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal-foot">
            <slot name="footer" :close="close" />
          </footer>
        </section>
      </div>
    </transition>
  </Teleport>
</template>
