// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Delete, restore and permanently-delete flows for the background and avatar
// recycle bins, plus the state of the shared confirm dialog. The store actions
// are passed in (taken from the panel's own useRuntimeSettings() call) so this
// module holds no data layer of its own.
import { t } from './useI18n.js'
import { computed, ref } from 'vue'

export function useAssetTrash({
  notify,
  deleteBackground,
  restoreBackground,
  deleteCharacter,
  restoreCharacter,
  permanentlyDeleteCharacter,
  // Called for the confirm kinds that are not trash flows ('reset', 'avatar').
  confirmOther
}) {
  const confirmKind = ref('')
  const avatarToDelete = ref(null)
  const archivedAvatarToDelete = ref(null)
  const backgroundToDelete = ref(null)

  const requestDeleteBackground = (background) => {
    backgroundToDelete.value = background
    confirmKind.value = 'delete-background'
  }

  const handleDeleteBackground = async () => {
    try {
      await deleteBackground(backgroundToDelete.value.id)
      notify(t('背景已移至本機回收區'), 'success')
    } catch (error) {
      notify(error.message, 'error')
    } finally {
      backgroundToDelete.value = null
    }
  }

  const handleRestoreBackground = async (archiveName) => {
    try {
      await restoreBackground(archiveName)
      notify(t('背景已復原'), 'success')
    } catch (error) {
      notify(error.message, 'error')
    }
  }

  const requestDeleteAvatar = (character) => {
    avatarToDelete.value = character
    confirmKind.value = 'delete-avatar'
  }

  const handleDeleteAvatar = async () => {
    try {
      await deleteCharacter(avatarToDelete.value.id)
      notify(t('數字人已移至本機封存'), 'success')
    } catch (error) {
      notify(error.message, 'error')
    } finally {
      avatarToDelete.value = null
    }
  }

  const handleRestoreAvatar = async (archiveName) => {
    try {
      await restoreCharacter(archiveName)
      notify(t('數字人已復原'), 'success')
    } catch (error) {
      notify(error.message, 'error')
    }
  }

  const requestPermanentlyDeleteAvatar = (item) => {
    archivedAvatarToDelete.value = item
    confirmKind.value = 'purge-avatar'
  }

  const handlePermanentlyDeleteAvatar = async () => {
    try {
      await permanentlyDeleteCharacter(archivedAvatarToDelete.value.archive_name)
      notify(t('數字人已永久刪除'), 'success')
    } catch (error) {
      notify(error.message, 'error')
    } finally {
      archivedAvatarToDelete.value = null
    }
  }

  const confirmDialogTitle = computed(() => {
    if (confirmKind.value === 'delete-background') return t('刪除背景')
    if (confirmKind.value === 'delete-avatar') return t('刪除數字人')
    if (confirmKind.value === 'purge-avatar') return t('永久刪除數字人')
    return t('確認操作')
  })

  const confirmDialogMessage = computed(() => {
    if (confirmKind.value === 'delete-background') return t('將 {0} 移至本機背景回收區？之後可以復原。', backgroundToDelete.value?.label || '')
    if (confirmKind.value === 'delete-avatar') return t('將 {0} 從角色庫移出並封存於本機？', avatarToDelete.value?.label || avatarToDelete.value?.id || '')
    if (confirmKind.value === 'purge-avatar') return t('永久刪除 {0}？回收區中的原片和角色素材都會移除，且無法復原。', archivedAvatarToDelete.value?.avatar_id || '')
    return t('確定要恢復預設設定嗎？這會清除所有自訂設定。')
  })

  const confirmDialogDanger = computed(() =>
    ['reset', 'delete-avatar', 'delete-background', 'purge-avatar'].includes(confirmKind.value))

  const cancelConfirm = () => {
    confirmKind.value = ''
  }

  const confirmAction = () => {
    const kind = confirmKind.value
    confirmKind.value = ''
    if (kind === 'delete-background') handleDeleteBackground()
    else if (kind === 'delete-avatar') handleDeleteAvatar()
    else if (kind === 'purge-avatar') handlePermanentlyDeleteAvatar()
    else confirmOther(kind)
  }

  return {
    confirmKind,
    confirmDialogTitle,
    confirmDialogMessage,
    confirmDialogDanger,
    cancelConfirm,
    confirmAction,
    requestDeleteBackground,
    handleRestoreBackground,
    requestDeleteAvatar,
    handleRestoreAvatar,
    requestPermanentlyDeleteAvatar
  }
}
