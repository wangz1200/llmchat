import { reactive } from 'vue'

export const toasts = reactive([])

let seed = 0

export function removeToast(id) {
  const index = toasts.findIndex((item) => item.id === id)
  if (index >= 0) toasts.splice(index, 1)
}

export function pushToast(message, type = 'success', duration = 2800) {
  const id = ++seed
  toasts.push({ id, message, type })
  if (duration > 0) {
    setTimeout(() => removeToast(id), duration)
  }
  return id
}

export function useToast() {
  return {
    toasts,
    push: pushToast,
    success: (message, duration) => pushToast(message, 'success', duration),
    error: (message, duration) => pushToast(message, 'error', duration),
    info: (message, duration) => pushToast(message, 'info', duration),
    remove: removeToast,
  }
}
