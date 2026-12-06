import type { ToastItem } from '@/components/Toast.vue'

export type ToastInput = Omit<ToastItem, 'id'>
type Listener = (toast: ToastInput) => void
const listeners = new Set<Listener>()

export function onToast(fn: Listener) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

function emit(toast: ToastInput) {
  listeners.forEach((fn) => fn(toast))
}

export const toast = {
  success(msg: string) { emit({ type: 'success', message: msg }) },
  error(msg: string) { emit({ type: 'error', message: msg }) },
  info(msg: string) { emit({ type: 'info', message: msg }) },
  warning(msg: string) { emit({ type: 'warning', message: msg }) },
}