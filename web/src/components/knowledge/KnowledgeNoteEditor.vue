<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section v-if="editorMode" class="kw-editor-box" :aria-label="t('純文字與 Markdown 編輯器')">
    <div class="kw-section-head">
      <h4>
        <i class="bi bi-pencil-square" aria-hidden="true"></i>
        {{ editorMode === 'create' ? t('新增純文字／Markdown 筆記') : t('編輯文件：{0}', noteDraft.originalName) }}
      </h4>
      <button type="button" class="kw-btn small" :disabled="savingNote" @click="closeNoteEditor">{{ t('取消') }}</button>
    </div>
    <div class="kw-field">
      <label for="kw-note-name" class="kw-field-label">{{ t('文件名稱') }}</label>
      <input
        id="kw-note-name"
        v-model="noteDraft.name"
        type="text"
        class="kw-input"
        maxlength="255"
        :placeholder="t('例如：展場開放時間.md')"
        :aria-invalid="Boolean(noteErrors.name)"
        :aria-describedby="noteErrors.name ? 'kw-note-name-error' : undefined"
        :disabled="savingNote"
      >
      <p v-if="noteErrors.name" id="kw-note-name-error" class="kw-field-error">{{ noteErrors.name }}</p>
    </div>
    <div class="kw-field">
      <label for="kw-note-content" class="kw-field-label">{{ t('文件內容') }}</label>
      <textarea
        id="kw-note-content"
        v-model="noteDraft.content"
        class="kw-textarea"
        rows="7"
        :placeholder="t('輸入純文字或 Markdown 內容，儲存後將自動重新切分並建立向量索引…')"
        :aria-invalid="Boolean(noteErrors.content)"
        :aria-describedby="noteErrors.content ? 'kw-note-content-error' : undefined"
        :disabled="savingNote"
      ></textarea>
      <p v-if="noteErrors.content" id="kw-note-content-error" class="kw-field-error">{{ noteErrors.content }}</p>
    </div>
    <div class="kw-btn-row">
      <button
        type="button"
        class="kw-btn primary"
        :disabled="savingNote"
        :aria-busy="savingNote"
        @click="saveNote"
      >
        <i class="bi bi-check2" aria-hidden="true"></i>
        {{ savingNote ? t('儲存與索引中…') : (editorMode === 'create' ? t('儲存筆記') : t('儲存變更')) }}
      </button>
      <button type="button" class="kw-btn" :disabled="savingNote" @click="closeNoteEditor">{{ t('取消') }}</button>
    </div>
  </section>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { inject, reactive, ref } from 'vue'
import { knowledgeApi } from '../../knowledge/api.js'
import { emptyDocumentsEntry } from '../../knowledge/useKnowledgeData.js'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'

const emit = defineEmits(['saved'])

const { feedback, data } = inject(KNOWLEDGE_WORKBENCH)
const { setErrorSummary, clearErrorSummary, setNotice } = feedback
const { selectedDatasetId, documentMap, loadStatus, loadDatasets } = data

const editorMode = ref('') // '' | 'create' | 'edit'
const noteDraft = reactive({ documentId: '', originalName: '', name: '', content: '' })
const noteErrors = reactive({ name: '', content: '' })
const savingNote = ref(false)

function openCreate() {
  editorMode.value = 'create'
  noteDraft.documentId = ''
  noteDraft.originalName = ''
  noteDraft.name = ''
  noteDraft.content = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

function openEdit(doc, content) {
  editorMode.value = 'edit'
  noteDraft.documentId = doc.id
  noteDraft.originalName = content.name || doc.name
  noteDraft.name = content.name || doc.name
  noteDraft.content = content.content ?? ''
  noteErrors.name = ''
  noteErrors.content = ''
}

function closeNoteEditor() {
  editorMode.value = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

async function saveNote() {
  noteErrors.name = ''
  noteErrors.content = ''
  const name = noteDraft.name.trim()
  if (!name) {
    noteErrors.name = t('請輸入文件名稱。')
    setErrorSummary(t('文件驗證未通過'), noteErrors.name, { fieldId: 'kw-note-name' })
    return
  }
  if (!noteDraft.content.trim()) {
    noteErrors.content = t('請輸入文件內容。')
    setErrorSummary(t('文件驗證未通過'), noteErrors.content, { fieldId: 'kw-note-content' })
    return
  }
  const datasetId = selectedDatasetId.value
  savingNote.value = true
  clearErrorSummary()
  try {
    let savedDoc
    if (editorMode.value === 'create') {
      savedDoc = await knowledgeApi.createNote(datasetId, { name, content: noteDraft.content })
    } else {
      savedDoc = await knowledgeApi.saveNote(datasetId, noteDraft.documentId, { name, content: noteDraft.content })
      emit('saved', noteDraft.documentId)
    }
    const entry = documentMap.value[datasetId] || emptyDocumentsEntry()
    const filtered = entry.documents.filter(d => d.id !== savedDoc.id)
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { ...entry, documents: [savedDoc, ...filtered], total: filtered.length + 1 }
    }
    closeNoteEditor()
    setNotice(t('已儲存並更新索引「{0}」。', savedDoc.name))
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary(t('儲存文件失敗'), error.message)
  } finally {
    savingNote.value = false
  }
}

defineExpose({ openCreate, openEdit })
</script>
