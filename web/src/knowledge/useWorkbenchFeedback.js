// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { nextTick, ref } from 'vue'

// Notice banner, error summary and the unmount guard shared by every
// workbench composable. ``emit`` is the root component's emit.
export function useWorkbenchFeedback(emit = () => {}) {
  const notice = ref('')
  const errorSummary = ref(null)
  const errorSummaryRef = ref(null)
  let unmounted = false

  function setErrorSummary(title, message, { fieldId = '', canRetry = false } = {}) {
    errorSummary.value = { title, message, fieldId, canRetry }
    nextTick(() => errorSummaryRef.value?.focus?.())
  }
  function clearErrorSummary() {
    errorSummary.value = null
  }
  function focusField(fieldId) {
    globalThis.document?.getElementById?.(fieldId)?.focus?.()
  }
  function setNotice(message) {
    notice.value = message
    emit('notification', message, 'success')
  }

  return {
    notice,
    errorSummary,
    errorSummaryRef,
    setErrorSummary,
    clearErrorSummary,
    focusField,
    setNotice,
    isUnmounted: () => unmounted,
    markUnmounted: () => { unmounted = true }
  }
}
