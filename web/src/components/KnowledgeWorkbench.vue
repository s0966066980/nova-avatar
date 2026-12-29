<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="kw-root">
    <div class="kw-studio-shell">
    <!-- Top engine status banner and sub-tab switcher -->
    <header class="kw-hero">
      <div class="kw-hero-top">
        <div class="kw-hero-title">
          <div class="kw-title-line">
            <span class="kw-step-pill">STEP 02</span>
            <h2><i class="bi bi-database-fill-gear" aria-hidden="true"></i> 知識庫工作台</h2>
            <span class="kw-engine-badge">
              <i class="bi bi-hdd-stack" aria-hidden="true"></i>
              {{ status.engine || 'Haystack + Qdrant' }} 本機儲存
            </span>
            <span class="status-chip" :class="healthChipClass" role="status">
              <span class="status-dot" aria-hidden="true"></span>
              {{ healthChipLabel }}
            </span>
          </div>
          <div class="kw-hero-meta">
            <span>
              <i class="bi bi-cpu" aria-hidden="true"></i>
              嵌入模型：<strong class="mono">{{ status.embedding_model || '尚未設定' }}</strong>
              <template v-if="status.embedding_dim">（{{ status.embedding_dim }} 維<template v-if="status.embedding_pooling"> · {{ status.embedding_pooling }}</template>）</template>
            </span>
            <span v-if="status.storage_path" class="kw-storage-path">
              <i class="bi bi-folder2-open" aria-hidden="true"></i>
              儲存路徑：<code class="mono">{{ status.storage_path }}</code>
            </span>
          </div>
        </div>

        <div class="kw-hero-right">
          <dl class="kw-kpis" aria-label="知識庫統計">
            <div>
              <dt>知識庫</dt>
              <dd class="num">{{ kpiDatasetCount }}</dd>
            </div>
            <div>
              <dt>文件</dt>
              <dd class="num">{{ kpiDocumentCount }}</dd>
            </div>
            <div>
              <dt>片段</dt>
              <dd class="num">{{ kpiChunkCount }}</dd>
            </div>
          </dl>
          <button
            type="button"
            class="kw-btn"
            :disabled="loadingStatus"
            :aria-busy="loadingStatus"
            @click="refreshAll"
          >
            <i class="bi bi-arrow-clockwise" :class="{ spin: loadingStatus }" aria-hidden="true"></i>
            {{ loadingStatus ? '檢查中…' : '重新檢查' }}
          </button>
        </div>
      </div>

      <div class="kw-subnav-row">
        <div class="kw-subtabs" role="tablist" aria-label="知識庫工作台分區">
          <button
            v-for="(tab, index) in subTabs"
            :key="tab.id"
            :id="`kw-tab-${tab.id}`"
            type="button"
            role="tab"
            :aria-selected="activeTab === tab.id"
            :aria-controls="`kw-panel-${tab.id}`"
            :tabindex="activeTab === tab.id ? 0 : -1"
            @click="selectSubTab(tab.id)"
            @keydown="handleSubTabKeydown($event, index)"
          >
            <i :class="tab.icon" aria-hidden="true"></i>
            {{ tab.label }}
            <span v-if="tab.id === 'models' && needsReindexDatasets.length" class="kw-tab-badge">
              {{ needsReindexDatasets.length }} 待重建
            </span>
          </button>
        </div>
        <p v-if="notice" class="kw-notice" role="status">
          <i class="bi bi-check-circle-fill" aria-hidden="true"></i>
          <span>{{ notice }}</span>
        </p>
      </div>
    </header>

    <!-- Focusable top error summary -->
    <div
      v-if="errorSummary"
      ref="errorSummaryRef"
      class="kw-error-summary status-banner is-danger"
      role="alert"
      tabindex="-1"
      aria-labelledby="kw-error-title"
    >
      <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
      <div class="kw-error-body">
        <strong id="kw-error-title">{{ errorSummary.title }}</strong>
        <p>{{ errorSummary.message }}</p>
        <a
          v-if="errorSummary.fieldId"
          :href="`#${errorSummary.fieldId}`"
          class="kw-error-link"
          @click.prevent="focusField(errorSummary.fieldId)"
        >
          前往修正欄位
        </a>
      </div>
      <div class="kw-error-actions">
        <button v-if="errorSummary.canRetry" type="button" class="kw-btn small" @click="refreshAll">
          重新載入
        </button>
        <button type="button" class="kw-btn small" @click="clearErrorSummary">
          關閉提示
        </button>
      </div>
    </div>

    <!-- Tab 1: Datasets and documents (16:9 three-pane widescreen studio) -->
    <div
      v-show="activeTab === 'datasets'"
      id="kw-panel-datasets"
      class="kw-tabpanel"
      role="tabpanel"
      aria-labelledby="kw-tab-datasets"
    >
      <div class="kw-studio-columns">
        <!-- Left pane: dataset list & inline creator -->
        <aside class="kw-card kw-datasets-pane" aria-label="知識庫清單">
          <div class="kw-card-head">
            <h3><i class="bi bi-collection" aria-hidden="true"></i> 知識庫清單</h3>
            <span class="kw-count-pill num">{{ datasets.length }}</span>
          </div>

          <form id="kw-create-dataset-form" class="kw-create-form" novalidate @submit.prevent="createDataset">
            <label for="kw-new-dataset-name" class="kw-sr-only">新增知識庫</label>
            <div class="kw-inline-row">
              <input
                id="kw-new-dataset-name"
                v-model="newDatasetName"
                type="text"
                class="kw-input"
                maxlength="128"
                placeholder="輸入新知識庫名稱…"
                :aria-invalid="Boolean(newDatasetError)"
                :aria-describedby="newDatasetError ? 'kw-new-dataset-error' : undefined"
                :disabled="creatingDataset"
              >
              <button
                type="submit"
                class="kw-btn primary"
                :disabled="creatingDataset"
                :aria-busy="creatingDataset"
              >
                <i class="bi bi-plus-lg" aria-hidden="true"></i>
                {{ creatingDataset ? '建立中…' : '建立' }}
              </button>
            </div>
            <p v-if="newDatasetError" id="kw-new-dataset-error" class="kw-field-error">
              <i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i>
              {{ newDatasetError }}
            </p>
          </form>

          <div class="kw-col-scroll">
            <p v-if="loadingDatasets && !datasets.length" class="kw-hint" role="status">正在載入知識庫清單…</p>
            <div v-else-if="!datasets.length" class="kw-empty">
              <i class="bi bi-folder-plus" aria-hidden="true"></i>
              <strong>尚無知識庫</strong>
              <p>請先於上方輸入名稱建立第一個知識庫，再上傳文件或撰寫筆記。</p>
            </div>

            <ul v-else class="kw-dataset-list">
              <li
                v-for="ds in datasets"
                :key="ds.id"
                class="kw-dataset-item"
                :class="{ selected: selectedDatasetId === ds.id }"
              >
                <!-- Inline dataset rename form -->
                <div v-if="renamingDatasetId === ds.id" class="kw-rename-box">
                  <label class="kw-field-label" for="kw-rename-dataset-input">修改知識庫名稱</label>
                  <input
                    id="kw-rename-dataset-input"
                    v-model="renameDatasetDraft"
                    type="text"
                    class="kw-input"
                    maxlength="128"
                    :aria-invalid="Boolean(renameDatasetError)"
                    :aria-describedby="renameDatasetError ? 'kw-rename-dataset-error' : undefined"
                    :disabled="savingRename"
                  >
                  <p v-if="renameDatasetError" id="kw-rename-dataset-error" class="kw-field-error">
                    {{ renameDatasetError }}
                  </p>
                  <div class="kw-btn-row">
                    <button
                      type="button"
                      class="kw-btn primary small"
                      :disabled="savingRename"
                      :aria-busy="savingRename"
                      @click="saveRenameDataset(ds)"
                    >
                      {{ savingRename ? '儲存中…' : '儲存名稱' }}
                    </button>
                    <button type="button" class="kw-btn small" :disabled="savingRename" @click="cancelRenameDataset">
                      取消
                    </button>
                  </div>
                </div>

                <!-- Dataset item view -->
                <template v-else>
                  <button
                    type="button"
                    class="kw-dataset-select"
                    :aria-pressed="selectedDatasetId === ds.id"
                    @click="selectDataset(ds.id)"
                  >
                    <span class="kw-dataset-name">
                      <strong>{{ ds.name }}</strong>
                      <span v-if="ds.needs_reindex" class="status-chip is-warn">需重建</span>
                    </span>
                    <span class="kw-dataset-meta">
                      <span class="num">{{ ds.document_count ?? 0 }} 份文件</span>
                      <span class="num">{{ ds.chunk_count ?? 0 }} 片段</span>
                      <span class="mono">{{ ds.embedding_model || '未指定模型' }}</span>
                    </span>
                  </button>

                  <div class="kw-dataset-actions">
                    <button
                      type="button"
                      class="kw-btn small"
                      :aria-label="`重新命名知識庫 ${ds.name}`"
                      :disabled="isDeletingDataset(ds.id) || isReindexingDataset(ds.id)"
                      @click="startRenameDataset(ds)"
                    >
                      <i class="bi bi-pencil" aria-hidden="true"></i>
                      重新命名
                    </button>
                    <button
                      type="button"
                      class="kw-btn danger small"
                      :aria-label="`刪除知識庫 ${ds.name}`"
                      :disabled="isDeletingDataset(ds.id) || isReindexingDataset(ds.id)"
                      :aria-busy="isDeletingDataset(ds.id)"
                      @click="deleteDataset(ds)"
                    >
                      <i class="bi bi-trash3" aria-hidden="true"></i>
                      {{ isDeletingDataset(ds.id) ? '刪除中…' : '刪除' }}
                    </button>
                  </div>

                  <div v-if="ds.needs_reindex" class="kw-reindex-strip" role="status">
                    <span>嵌入模型不符，需重建索引後才能檢索。</span>
                    <button
                      type="button"
                      class="kw-btn small primary"
                      :aria-label="`重建索引 ${ds.name}`"
                      :disabled="!status.ready || isReindexingDataset(ds.id) || reindexingAll"
                      :aria-busy="isReindexingDataset(ds.id)"
                      @click="reindexDataset(ds)"
                    >
                      <i class="bi bi-arrow-repeat" :class="{ spin: isReindexingDataset(ds.id) }" aria-hidden="true"></i>
                      {{ isReindexingDataset(ds.id) ? '重建中…' : '重建索引' }}
                    </button>
                  </div>
                </template>
              </li>
            </ul>
          </div>
        </aside>

        <!-- Center pane: upload, note editor, and document manager -->
        <section class="kw-card kw-docs-pane" aria-label="知識庫文件與編輯">
          <div v-if="!selectedDataset" class="kw-empty kw-empty-large">
            <i class="bi bi-journal-richtext" aria-hidden="true"></i>
            <strong>請先選擇或建立知識庫</strong>
            <p>從左側選擇一個知識庫即可上傳文件、新增 Markdown 筆記與預覽唯讀片段。</p>
          </div>

          <template v-else>
            <div class="kw-card-head">
              <div>
                <h3><i class="bi bi-folder2-open" aria-hidden="true"></i> {{ selectedDataset.name }}</h3>
                <p class="kw-subtitle">
                  <span class="num">{{ selectedDataset.document_count ?? 0 }} 份文件</span> ·
                  <span class="num">{{ selectedDataset.chunk_count ?? 0 }} 個片段</span> ·
                  嵌入模型：<code class="mono">{{ selectedDataset.embedding_model || '未指定' }}</code>
                  <template v-if="selectedDataset.embedding_dim">（{{ selectedDataset.embedding_dim }} 維）</template>
                </p>
              </div>
              <div class="kw-btn-row">
                <button
                  v-if="selectedDataset.needs_reindex"
                  type="button"
                  class="kw-btn primary small"
                  :disabled="!status.ready || isReindexingDataset(selectedDataset.id) || reindexingAll"
                  :aria-busy="isReindexingDataset(selectedDataset.id)"
                  @click="reindexDataset(selectedDataset)"
                >
                  <i class="bi bi-arrow-repeat" :class="{ spin: isReindexingDataset(selectedDataset.id) }" aria-hidden="true"></i>
                  {{ isReindexingDataset(selectedDataset.id) ? '重建索引中…' : '重建此知識庫索引' }}
                </button>
                <button
                  type="button"
                  class="kw-btn small"
                  :disabled="!status.ready"
                  @click="openCreateNote"
                >
                  <i class="bi bi-file-earmark-plus" aria-hidden="true"></i>
                  新增純文字／Markdown 筆記
                </button>
              </div>
            </div>

            <div class="kw-col-scroll">
              <!-- Upload zone with drag-and-drop and keyboard-accessible button -->
              <div
                class="kw-upload-zone"
                :class="{ 'is-dragging': draggingOver }"
                :aria-busy="uploadingFile"
                @dragover.prevent="draggingOver = true"
                @dragleave.prevent="draggingOver = false"
                @drop.prevent="handleFileDrop"
              >
                <input
                  id="kw-upload-input"
                  ref="uploadInputRef"
                  type="file"
                  accept=".txt,.md,.pdf,.docx"
                  class="kw-sr-only"
                  :disabled="uploadingFile || !status.ready"
                  @change="handleFileInputChange"
                >
                <div class="kw-upload-copy">
                  <i class="bi bi-cloud-arrow-up" aria-hidden="true"></i>
                  <div>
                    <strong>上傳文件至「{{ selectedDataset.name }}」</strong>
                    <p>支援 <code>.txt</code>、<code>.md</code>、<code>.pdf</code>、<code>.docx</code>（單檔上限 20 MB；PDF 僅抽取文字層，不做掃描 OCR）。</p>
                  </div>
                </div>
                <button
                  type="button"
                  class="kw-btn primary"
                  :disabled="uploadingFile || !status.ready"
                  :aria-busy="uploadingFile"
                  @click="triggerUploadInput"
                >
                  <i class="bi bi-upload" aria-hidden="true"></i>
                  {{ uploadingFile ? '上傳與解析中…' : '選擇檔案上傳' }}
                </button>
              </div>

              <!-- Create note / inline .txt and .md editor panel -->
              <section v-if="editorMode" class="kw-editor-box" aria-label="純文字與 Markdown 編輯器">
                <div class="kw-section-head">
                  <h4>
                    <i class="bi bi-pencil-square" aria-hidden="true"></i>
                    {{ editorMode === 'create' ? '新增純文字／Markdown 筆記' : `編輯文件：${noteDraft.originalName}` }}
                  </h4>
                  <button type="button" class="kw-btn small" :disabled="savingNote" @click="closeNoteEditor">取消</button>
                </div>
                <div class="kw-field">
                  <label for="kw-note-name" class="kw-field-label">文件名稱</label>
                  <input
                    id="kw-note-name"
                    v-model="noteDraft.name"
                    type="text"
                    class="kw-input"
                    maxlength="255"
                    placeholder="例如：展場開放時間.md"
                    :aria-invalid="Boolean(noteErrors.name)"
                    :aria-describedby="noteErrors.name ? 'kw-note-name-error' : undefined"
                    :disabled="savingNote"
                  >
                  <p v-if="noteErrors.name" id="kw-note-name-error" class="kw-field-error">{{ noteErrors.name }}</p>
                </div>
                <div class="kw-field">
                  <label for="kw-note-content" class="kw-field-label">文件內容</label>
                  <textarea
                    id="kw-note-content"
                    v-model="noteDraft.content"
                    class="kw-textarea"
                    rows="6"
                    placeholder="輸入純文字或 Markdown 內容，儲存後將自動重新切分並建立向量索引…"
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
                    {{ savingNote ? '儲存與索引中…' : (editorMode === 'create' ? '儲存筆記' : '儲存變更') }}
                  </button>
                  <button type="button" class="kw-btn" :disabled="savingNote" @click="closeNoteEditor">取消</button>
                </div>
              </section>

              <!-- Document list -->
              <section class="kw-section" aria-label="文件清單">
                <div class="kw-section-head">
                  <h4><i class="bi bi-files" aria-hidden="true"></i> 文件清單</h4>
                  <span class="kw-hint num">共 {{ currentDocumentsEntry.total || currentDocumentsEntry.documents.length }} 份</span>
                </div>

                <p v-if="currentDocumentsEntry.loading && !currentDocumentsEntry.documents.length" class="kw-hint" role="status">正在讀取文件清單…</p>
                <div v-else-if="currentDocumentsEntry.error" class="status-banner is-danger" role="alert">
                  <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
                  <span>{{ currentDocumentsEntry.error }}</span>
                  <button type="button" class="kw-btn small" @click="loadDocuments(selectedDataset.id)">重試</button>
                </div>
                <p v-else-if="!currentDocumentsEntry.documents.length" class="kw-hint">
                  這個知識庫尚無文件，請於上方上傳檔案或新增純文字／Markdown 筆記。
                </p>

                <ul v-else class="kw-doc-list">
                  <li v-for="doc in currentDocumentsEntry.documents" :key="doc.id" class="kw-doc-item">
                    <div class="kw-doc-top-row">
                      <div class="kw-doc-main">
                        <div class="kw-doc-title-row">
                          <i :class="docIcon(doc.name)" aria-hidden="true"></i>
                          <strong class="kw-doc-name">{{ doc.name }}</strong>
                          <span class="status-chip" :class="docStatusClass(doc.status)">
                            <span class="status-dot" aria-hidden="true"></span>
                            {{ docStatusLabel(doc.status) }}
                          </span>
                        </div>
                        <div class="kw-doc-meta">
                          <span class="num">{{ doc.chunk_count ?? 0 }} 個片段</span>
                          <span class="num">{{ formatBytes(doc.size_bytes) }}</span>
                          <span v-if="doc.error" class="kw-doc-err">{{ doc.error }}</span>
                        </div>
                      </div>

                      <div class="kw-doc-actions">
                        <button
                          v-if="isTextDocument(doc.name)"
                          type="button"
                          class="kw-btn small"
                          :aria-label="`編輯內容 ${doc.name}`"
                          :disabled="loadingDocId === doc.id || deletingDocId === doc.id"
                          :aria-busy="loadingDocId === doc.id"
                          @click="openEditDocument(doc)"
                        >
                          <i class="bi bi-pencil-square" aria-hidden="true"></i>
                          編輯內容
                        </button>
                        <button
                          type="button"
                          class="kw-btn small"
                          :aria-label="`重新命名或覆蓋上傳 ${doc.name}`"
                          :disabled="deletingDocId === doc.id"
                          @click="openReplaceDocument(doc)"
                        >
                          <i class="bi bi-arrow-repeat" aria-hidden="true"></i>
                          重新命名 / 覆蓋上傳
                        </button>
                        <button
                          type="button"
                          class="kw-btn small"
                          :aria-label="`預覽片段 ${doc.name}`"
                          :aria-expanded="expandedChunksDocId === doc.id"
                          :disabled="loadingChunksDocId === doc.id"
                          :aria-busy="loadingChunksDocId === doc.id"
                          @click="toggleDocumentChunks(doc)"
                        >
                          <i class="bi bi-list-columns-reverse" aria-hidden="true"></i>
                          {{ expandedChunksDocId === doc.id ? '收合片段' : '預覽片段' }}
                        </button>
                        <button
                          type="button"
                          class="kw-btn danger small"
                          :aria-label="`刪除文件 ${doc.name}`"
                          :disabled="deletingDocId === doc.id"
                          :aria-busy="deletingDocId === doc.id"
                          @click="deleteDocument(doc)"
                        >
                          <i class="bi bi-trash3" aria-hidden="true"></i>
                          {{ deletingDocId === doc.id ? '刪除中…' : '刪除' }}
                        </button>
                      </div>
                    </div>

                    <!-- Inline rename and file replacement -->
                    <div v-if="replacingDocId === doc.id" class="kw-doc-subpanel">
                      <div class="kw-field">
                        <label for="kw-replace-name" class="kw-field-label">文件名稱</label>
                        <input
                          id="kw-replace-name"
                          v-model="replaceDraft.name"
                          type="text"
                          class="kw-input"
                          maxlength="255"
                          :disabled="savingReplace"
                        >
                      </div>
                      <div class="kw-field">
                        <label for="kw-replace-file" class="kw-field-label">覆蓋檔案（選填，留空則只更新名稱）</label>
                        <input
                          id="kw-replace-file"
                          type="file"
                          accept=".txt,.md,.pdf,.docx"
                          class="kw-file-input"
                          :disabled="savingReplace"
                          @change="handleReplaceFileChange"
                        >
                      </div>
                      <div class="kw-btn-row">
                        <button
                          type="button"
                          class="kw-btn primary small"
                          :disabled="savingReplace"
                          :aria-busy="savingReplace"
                          @click="submitReplaceDocument(doc)"
                        >
                          {{ savingReplace ? '更新中…' : '確認更新' }}
                        </button>
                        <button type="button" class="kw-btn small" :disabled="savingReplace" @click="cancelReplaceDocument">
                          取消
                        </button>
                      </div>
                    </div>

                    <!-- Read-only chunk preview -->
                    <div v-if="expandedChunksDocId === doc.id" class="kw-doc-subpanel kw-chunks-panel">
                      <div class="kw-section-head">
                        <strong>唯讀切分片段預覽（{{ chunksCache[doc.id]?.length ?? 0 }} 段）</strong>
                        <span class="kw-hint">切分片段為唯讀預覽；如需修改內容請編輯原檔或覆蓋上傳。</span>
                      </div>
                      <p v-if="loadingChunksDocId === doc.id" class="kw-hint" role="status">正在載入片段…</p>
                      <p v-else-if="!(chunksCache[doc.id] || []).length" class="kw-hint">此文件目前沒有切分片段。</p>
                      <ol v-else class="kw-chunks-list">
                        <li v-for="chunk in chunksCache[doc.id]" :key="chunk.index" class="kw-chunk-card">
                          <div class="kw-chunk-head">
                            <span class="mono">#{{ chunk.index + 1 }}</span>
                            <span class="kw-hint num">{{ chunk.char_count }} 字元</span>
                          </div>
                          <p>{{ chunk.content }}</p>
                        </li>
                      </ol>
                    </div>
                  </li>
                </ul>

                <button
                  v-if="currentDocumentsEntry.has_more"
                  type="button"
                  class="kw-btn small"
                  :disabled="currentDocumentsEntry.loading"
                  @click="loadDocuments(selectedDataset.id, currentDocumentsEntry.page + 1)"
                >
                  載入更多文件
                </button>
              </section>
            </div>
          </template>
        </section>

        <!-- Right pane: dedicated live retrieval test -->
        <aside class="kw-card kw-probe-pane" aria-label="即時檢索試測">
          <div class="kw-card-head">
            <h3><i class="bi bi-search" aria-hidden="true"></i> 即時檢索試測</h3>
          </div>
          <div v-if="!selectedDataset" class="kw-empty">
            <i class="bi bi-search" aria-hidden="true"></i>
            <strong>尚未選擇知識庫</strong>
            <p>請先從左側挑選知識庫後測試檢索排序。</p>
          </div>
          <template v-else>
            <p class="kw-hint">針對「{{ selectedDataset.name }}」執行向量檢索，驗證切分與相似度排序。</p>
            <div class="kw-field">
              <label for="kw-test-question" class="kw-field-label">測試問題</label>
              <textarea
                id="kw-test-question"
                v-model="testQuestion"
                class="kw-textarea"
                rows="3"
                maxlength="2000"
                placeholder="輸入訪客可能會問的問題，例如：請問開放時間與票價？"
              ></textarea>
            </div>
            <div class="kw-btn-row">
              <button
                type="button"
                class="kw-btn primary"
                :disabled="testingRetrieval || !status.ready || !testQuestion.trim() || selectedDataset.needs_reindex"
                :aria-busy="testingRetrieval"
                @click="runRetrievalTest"
              >
                <i class="bi bi-play-fill" aria-hidden="true"></i>
                {{ testingRetrieval ? '檢索中…' : '執行檢索試測' }}
              </button>
              <span v-if="selectedDataset.needs_reindex" class="kw-hint">請先重建此知識庫索引後再執行試測。</span>
            </div>
            <div class="kw-col-scroll">
              <div v-if="testResult" class="kw-test-results" role="status">
                <p class="kw-result-summary">
                  {{ testResult.sources.length ? `找到 ${testResult.sources.length} 段檢索參考` : '此知識庫內沒有找到相關片段' }}
                </p>
                <ol v-if="testResult.sources.length" class="kw-hit-list">
                  <li v-for="(hit, idx) in testResult.sources" :key="idx" class="kw-hit-card">
                    <div class="kw-hit-head">
                      <strong>{{ hit.document_name || '未命名文件' }}</strong>
                      <span v-if="formatScore(hit.score)" class="kw-score-pill">{{ formatScore(hit.score) }}</span>
                    </div>
                    <p>{{ hit.content }}</p>
                  </li>
                </ol>
              </div>
              <div v-else class="kw-empty">
                <i class="bi bi-chat-square-text" aria-hidden="true"></i>
                <strong>等待檢索測試</strong>
                <p>輸入問題並點擊執行，即可在右側欄位即時檢視命中片段與分數。</p>
              </div>
            </div>
          </template>
        </aside>
      </div>
    </div>

    <!-- Tab 2: Embedding models and weights -->
    <div
      v-show="activeTab === 'models'"
      id="kw-panel-models"
      class="kw-tabpanel"
      role="tabpanel"
      aria-labelledby="kw-tab-models"
    >
      <div class="kw-card kw-models-card">
        <!-- Embedding server status card -->
        <section class="kw-owned-card" aria-label="嵌入服務執行狀態">
          <div class="kw-card-head">
            <div>
              <h3>
                <i class="bi bi-cpu-fill" aria-hidden="true"></i>
                {{ embeddingServerTitle }}
              </h3>
              <p class="kw-subtitle">管理本機 CPU 向量嵌入服務與 GGUF 權重檔（儲存於 <code>models/knowledge/</code>）。</p>
            </div>
            <div class="kw-btn-row">
              <span class="status-chip" :class="modelsCatalog.ready ? 'is-ok' : 'is-warn'">
                <span class="status-dot" aria-hidden="true"></span>
                {{ modelsCatalog.ready ? '嵌入服務運作中' : '嵌入服務未就緒' }}
              </span>
              <button
                type="button"
                class="kw-btn small"
                :disabled="loadingModels"
                :aria-busy="loadingModels"
                @click="loadModels"
              >
                <i class="bi bi-arrow-clockwise" :class="{ spin: loadingModels }" aria-hidden="true"></i>
                重新掃描權重
              </button>
            </div>
          </div>

          <dl class="kw-kv-grid">
            <div>
              <dt>管理模式</dt>
              <dd>{{ embeddingManagementMode }}</dd>
            </div>
            <div>
              <dt>端點網址</dt>
              <dd class="mono">{{ modelsCatalog.embedding_url || status.embedding_url || '—' }}</dd>
            </div>
            <div>
              <dt>行程 PID</dt>
              <dd class="mono">{{ modelsCatalog.embedding_pid ?? status.embedding_pid ?? '未啟動' }}</dd>
            </div>
            <div>
              <dt>目前模型與維度</dt>
              <dd class="mono">
                {{ modelsCatalog.active_model_id || status.embedding_model || '未啟用' }}
                <template v-if="status.embedding_dim"> · {{ status.embedding_dim }} 維</template>
                <template v-if="status.embedding_pooling"> · {{ status.embedding_pooling }}</template>
              </dd>
            </div>
          </dl>

          <div class="status-banner" role="status">
            <i class="bi bi-info-circle-fill" aria-hidden="true"></i>
            <span>切換或重建索引期間不中斷舞台對話，依嚴格拒答設定降級一般回答或輸出拒答話術。</span>
          </div>

          <div v-if="needsReindexDatasets.length" class="status-banner is-warn kw-reindex-all-banner" role="status">
            <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>
            <div class="kw-reindex-all-copy">
              <strong>有 {{ needsReindexDatasets.length }} 個知識庫使用舊嵌入模型，需重建索引</strong>
              <p>{{ needsReindexDatasets.map(d => d.name).join('、') }}</p>
            </div>
            <button
              type="button"
              class="kw-btn primary"
              :disabled="!status.ready || reindexingAll"
              :aria-busy="reindexingAll"
              @click="reindexAllDatasets"
            >
              <i class="bi bi-arrow-repeat" :class="{ spin: reindexingAll }" aria-hidden="true"></i>
              {{ reindexingAll ? '批次重建索引中…' : '一鍵重建所有待更新知識庫' }}
            </button>
          </div>
        </section>

        <!-- Curated and local custom model catalog -->
        <section class="kw-section" aria-label="嵌入模型與 GGUF 權重清單">
          <div class="kw-section-head">
            <h4><i class="bi bi-box-seam" aria-hidden="true"></i> 可用嵌入模型與本機 GGUF 權重</h4>
            <span class="kw-hint">僅從白名單官方 Hugging Face 儲存庫下載，或自動掃描 <code>models/knowledge/*.gguf</code>。</span>
          </div>

          <p v-if="loadingModels && !modelsCatalog.models.length" class="kw-hint" role="status">正在載入嵌入模型目錄…</p>
          <div v-else-if="!modelsCatalog.models.length" class="kw-empty">
            <i class="bi bi-box" aria-hidden="true"></i>
            <strong>尚無可用嵌入模型</strong>
            <p>請確認系統嵌入模型目錄設定，或將 `.gguf` 權重放入 <code>models/knowledge/</code> 後重新掃描。</p>
          </div>

          <div v-else class="kw-models-grid">
            <article
              v-for="model in modelsCatalog.models"
              :key="model.id"
              class="kw-model-card"
              :class="{ 'is-active': model.active }"
            >
              <div class="kw-model-head">
                <div class="kw-model-title">
                  <strong>{{ model.name }}</strong>
                  <code class="mono kw-model-file">{{ model.filename }}</code>
                </div>
                <div class="kw-model-badges">
                  <span class="kw-source-badge" :class="model.source === 'curated' ? 'is-curated' : 'is-local'">
                    {{ model.source === 'curated' ? '官方精選' : '本機自訂' }}
                  </span>
                  <span v-if="model.active" class="status-chip is-ok">
                    <span class="status-dot" aria-hidden="true"></span>
                    使用中
                  </span>
                </div>
              </div>

              <dl class="kw-model-specs">
                <div><dt>語系</dt><dd>{{ model.languages || '—' }}</dd></div>
                <div><dt>向量維度</dt><dd class="num">{{ model.dim }}</dd></div>
                <div><dt>池化</dt><dd class="mono">{{ model.pooling }}</dd></div>
                <div><dt>大小</dt><dd class="num">{{ model.size_label || formatBytes(model.total_bytes) }}</dd></div>
                <div><dt>授權</dt><dd>{{ model.license || '自行確認' }}</dd></div>
              </dl>

              <!-- Download progress bar -->
              <div v-if="model.download_status === 'downloading'" class="kw-download-box" role="status">
                <div class="kw-download-row">
                  <span>下載權重中…</span>
                  <span class="num">{{ downloadPercent(model) }}%（{{ formatBytes(model.downloaded_bytes) }} / {{ formatBytes(model.total_bytes) }}）</span>
                </div>
                <div
                  class="kw-progress"
                  role="progressbar"
                  :aria-valuenow="downloadPercent(model)"
                  aria-valuemin="0"
                  aria-valuemax="100"
                  :aria-label="`下載 ${model.name}`"
                >
                  <div class="kw-progress-fill" :style="{ width: `${downloadPercent(model)}%` }"></div>
                </div>
              </div>

              <p v-if="model.download_status === 'failed' && model.error" class="kw-field-error" role="alert">
                <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
                {{ model.error }}
              </p>

              <!-- Configurable dim and pooling for local custom models before activation -->
              <div v-if="model.source === 'local' && !model.active" class="kw-local-config">
                <div class="kw-field">
                  <label :for="`kw-local-dim-${model.id}`" class="kw-field-label">向量維度 (64–8192)</label>
                  <input
                    :id="`kw-local-dim-${model.id}`"
                    v-model.number="localOverrides[model.id].dim"
                    type="number"
                    min="64"
                    max="8192"
                    class="kw-input"
                  >
                </div>
                <div class="kw-field">
                  <label :for="`kw-local-pooling-${model.id}`" class="kw-field-label">池化模式</label>
                  <select
                    :id="`kw-local-pooling-${model.id}`"
                    v-model="localOverrides[model.id].pooling"
                    class="kw-select"
                  >
                    <option value="cls">cls</option>
                    <option value="mean">mean</option>
                    <option value="last">last</option>
                  </select>
                </div>
              </div>

              <div class="kw-model-actions">
                <button
                  v-if="!model.downloaded && model.source === 'curated'"
                  type="button"
                  class="kw-btn primary small"
                  :aria-label="`下載權重 ${model.name}`"
                  :disabled="model.download_status === 'downloading' || downloadingModelId === model.id"
                  :aria-busy="model.download_status === 'downloading' || downloadingModelId === model.id"
                  @click="downloadModel(model)"
                >
                  <i class="bi bi-cloud-download" aria-hidden="true"></i>
                  {{ model.download_status === 'downloading' ? '下載中…' : '下載權重' }}
                </button>
                <button
                  v-if="model.downloaded && !model.active"
                  type="button"
                  class="kw-btn primary small"
                  :aria-label="`啟用模型 ${model.name}`"
                  :disabled="Boolean(activatingModelId) || model.download_status === 'downloading'"
                  :aria-busy="activatingModelId === model.id"
                  @click="activateModel(model)"
                >
                  <i class="bi bi-lightning-charge-fill" aria-hidden="true"></i>
                  {{ activatingModelId === model.id ? '切換啟用中…' : '啟用此模型' }}
                </button>
                <button
                  v-if="model.downloaded"
                  type="button"
                  class="kw-btn danger small"
                  :aria-label="`刪除權重 ${model.name}`"
                  :disabled="model.active || deletingModelId === model.id || model.download_status === 'downloading'"
                  :aria-busy="deletingModelId === model.id"
                  :title="model.active ? '目前使用中的嵌入模型不可刪除' : `刪除 ${model.filename}`"
                  @click="deleteModelWeight(model)"
                >
                  <i class="bi bi-trash3" aria-hidden="true"></i>
                  {{ deletingModelId === model.id ? '刪除中…' : '刪除權重' }}
                </button>
              </div>
            </article>
          </div>
        </section>
      </div>
    </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, watch } from 'vue'
import { formatScore, readJson } from '../ragScope.js'

const props = defineProps({
  active: { type: Boolean, default: true }
})
const emit = defineEmits(['status-updated', 'notification', 'catalog-updated'])

const subTabs = [
  { id: 'datasets', icon: 'bi bi-journal-text', label: '知識庫與文本' },
  { id: 'models', icon: 'bi bi-cpu', label: '嵌入模型與權重' }
]
const activeTab = ref('datasets')

const status = ref({
  configured: false,
  ready: false,
  engine: 'Haystack + Qdrant',
  dataset_count: 0,
  document_count: 0,
  chunk_count: 0,
  embedding_model: '',
  embedding_dim: 0,
  embedding_pooling: '',
  embedding_url: '',
  embedding_owned: false,
  embedding_pid: null,
  storage_path: '',
  error: ''
})

const loadingStatus = ref(false)
const loadingDatasets = ref(false)
const loadingModels = ref(false)
const datasets = ref([])
const selectedDatasetId = ref('')
const documentMap = ref({})

const notice = ref('')
const errorSummary = ref(null)
const errorSummaryRef = ref(null)

// Dataset CRUD state
const newDatasetName = ref('')
const newDatasetError = ref('')
const creatingDataset = ref(false)
const renamingDatasetId = ref('')
const renameDatasetDraft = ref('')
const renameDatasetError = ref('')
const savingRename = ref(false)
// Sets, not single ids: operations on different datasets can overlap, and the
// first to finish must not clear another dataset's busy state.
const deletingDatasetIds = reactive(new Set())
const reindexingDatasetIds = reactive(new Set())
const isDeletingDataset = id => deletingDatasetIds.has(id)
const isReindexingDataset = id => reindexingDatasetIds.has(id)
const reindexingAll = ref(false)

// Document upload / note editor / replace / chunks / test state
const uploadInputRef = ref(null)
const uploadingFile = ref(false)
const draggingOver = ref(false)
const editorMode = ref('') // '' | 'create' | 'edit'
const noteDraft = reactive({ documentId: '', originalName: '', name: '', content: '' })
const noteErrors = reactive({ name: '', content: '' })
const savingNote = ref(false)
const loadingDocId = ref('')
const replacingDocId = ref('')
const replaceDraft = reactive({ name: '', file: null })
const savingReplace = ref(false)
const deletingDocId = ref('')
const expandedChunksDocId = ref('')
const loadingChunksDocId = ref('')
const chunksCache = ref({})

const testQuestion = ref('')
const testingRetrieval = ref(false)
const testResult = ref(null)

// Embedding models state
const modelsCatalog = ref({
  active_model_id: '',
  embedding_url: '',
  embedding_owned: false,
  embedding_pid: null,
  ready: false,
  error: '',
  models: []
})
const localOverrides = reactive({})
const downloadingModelId = ref('')
const activatingModelId = ref('')
const deletingModelId = ref('')

let pollTimer = null
let pollingInFlight = false
let unmounted = false

const selectedDataset = computed(() => datasets.value.find(d => d.id === selectedDatasetId.value) || null)
const needsReindexDatasets = computed(() => datasets.value.filter(d => d.needs_reindex))
const currentDocumentsEntry = computed(() => documentMap.value[selectedDatasetId.value] || {
  documents: [], total: 0, page: 1, has_more: false, loading: false, error: ''
})

const kpiDatasetCount = computed(() => status.value.dataset_count || datasets.value.length)
const kpiDocumentCount = computed(() => status.value.document_count ?? 0)
const kpiChunkCount = computed(() => status.value.chunk_count ?? 0)

const healthChipClass = computed(() => {
  if (loadingStatus.value) return 'is-busy'
  if (status.value.ready) return 'is-ok'
  if (status.value.configured === false) return ''
  return 'is-warn'
})
const healthChipLabel = computed(() => {
  if (loadingStatus.value) return '狀態檢查中…'
  if (status.value.ready) return '引擎就緒'
  if (status.value.configured === false) return '尚未啟用'
  return '嵌入服務未就緒'
})

const embeddingServerTitle = computed(() => {
  if (modelsCatalog.value.embedding_owned) return 'Owned llama-server 執行中'
  if (modelsCatalog.value.ready) return '外部嵌入服務已連線'
  return '本機嵌入服務未啟動'
})

const embeddingManagementMode = computed(() => {
  if (modelsCatalog.value.embedding_owned) return 'Owned 受控行程'
  if (modelsCatalog.value.ready) return '外部嵌入服務'
  return '本機受控（未啟動）'
})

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

function formatBytes(bytes) {
  const n = Number(bytes) || 0
  if (n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

function isTextDocument(name = '') {
  const lower = String(name).toLowerCase()
  return lower.endsWith('.txt') || lower.endsWith('.md')
}

function docIcon(name = '') {
  const lower = String(name).toLowerCase()
  if (lower.endsWith('.pdf')) return 'bi bi-file-earmark-pdf'
  if (lower.endsWith('.docx')) return 'bi bi-file-earmark-word'
  if (lower.endsWith('.md')) return 'bi bi-markdown'
  return 'bi bi-file-earmark-text'
}

function docStatusLabel(st) {
  if (st === 'ready') return '解析完成'
  if (st === 'empty') return '無可抽取文字'
  if (st === 'failed') return '解析失敗'
  return '未知狀態'
}

function docStatusClass(st) {
  if (st === 'ready') return 'is-ok'
  if (st === 'empty') return 'is-warn'
  if (st === 'failed') return 'is-danger'
  return ''
}

function downloadPercent(model) {
  if (!model.total_bytes || model.total_bytes <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((model.downloaded_bytes / model.total_bytes) * 100)))
}

function syncLocalOverrides(models) {
  for (const m of models || []) {
    if (m.source === 'local' && !localOverrides[m.id]) {
      localOverrides[m.id] = { dim: Number(m.dim) || 768, pooling: m.pooling || 'mean' }
    }
  }
}

function stopModelPolling() {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensureModelPolling() {
  const hasDownloading = (modelsCatalog.value.models || []).some(m => m.download_status === 'downloading')
  if (!hasDownloading || unmounted) {
    stopModelPolling()
    return
  }
  if (pollTimer !== null) return
  pollTimer = setInterval(async () => {
    if (pollingInFlight || unmounted) return
    pollingInFlight = true
    try {
      const data = await readJson(await fetch('/api/knowledge/models'))
      if (unmounted) return
      modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
      syncLocalOverrides(modelsCatalog.value.models)
      ensureModelPolling()
    } catch {
      // Keep polling state resilient on transient errors; stop if unmounted.
    } finally {
      pollingInFlight = false
    }
  }, 1200)
}

async function loadStatus() {
  loadingStatus.value = true
  try {
    const data = await readJson(await fetch('/api/knowledge/status?ensure=1'))
    if (unmounted) return
    status.value = { ...status.value, ...data }
    emit('status-updated', { ...status.value })
    if (!status.value.ready && status.value.error) {
      setErrorSummary('知識庫嵌入服務未就緒', status.value.error, { canRetry: true })
    }
  } catch (error) {
    if (!unmounted) {
      setErrorSummary('無法讀取知識庫引擎狀態', error.message, { canRetry: true })
    }
  } finally {
    if (!unmounted) loadingStatus.value = false
  }
}

async function loadDatasets() {
  loadingDatasets.value = true
  try {
    const data = await readJson(await fetch('/api/knowledge/datasets'))
    if (unmounted) return
    datasets.value = data.datasets || []
    if (!datasets.value.some(d => d.id === selectedDatasetId.value)) {
      selectedDatasetId.value = datasets.value[0]?.id || ''
    }
    if (selectedDatasetId.value) {
      await loadDocuments(selectedDatasetId.value)
    }
  } catch (error) {
    if (!unmounted) {
      setErrorSummary('無法載入知識庫清單', error.message, { canRetry: true })
    }
  } finally {
    if (!unmounted) loadingDatasets.value = false
  }
}

async function loadDocuments(datasetId, page = 1) {
  if (!datasetId) return
  const prev = page > 1 ? (documentMap.value[datasetId]?.documents || []) : []
  documentMap.value = {
    ...documentMap.value,
    [datasetId]: { documents: prev, total: documentMap.value[datasetId]?.total || 0, page, has_more: false, loading: true, error: '' }
  }
  try {
    const data = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents?page=${page}`))
    if (unmounted) return
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: {
        documents: page > 1 ? [...prev, ...(data.documents || [])] : (data.documents || []),
        total: data.total ?? (data.documents || []).length,
        page: data.page ?? page,
        has_more: Boolean(data.has_more),
        loading: false,
        error: ''
      }
    }
  } catch (error) {
    if (!unmounted) {
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: { documents: prev, total: prev.length, page, has_more: false, loading: false, error: error.message }
      }
    }
  }
}

async function loadModels() {
  loadingModels.value = true
  try {
    const data = await readJson(await fetch('/api/knowledge/models'))
    if (unmounted) return
    modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
    syncLocalOverrides(modelsCatalog.value.models)
    ensureModelPolling()
  } catch (error) {
    if (!unmounted) {
      setErrorSummary('無法讀取嵌入模型目錄', error.message, { canRetry: true })
    }
  } finally {
    if (!unmounted) loadingModels.value = false
  }
}

async function refreshAll() {
  clearErrorSummary()
  notice.value = ''
  await loadStatus()
  await Promise.all([loadDatasets(), loadModels()])
}

function selectSubTab(tabId) {
  activeTab.value = tabId
}

function handleSubTabKeydown(event, index) {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
  if (!step) return
  event.preventDefault()
  const next = subTabs[(index + step + subTabs.length) % subTabs.length].id
  selectSubTab(next)
  nextTick(() => globalThis.document?.getElementById?.(`kw-tab-${next}`)?.focus?.())
}

function selectDataset(datasetId) {
  selectedDatasetId.value = datasetId
  editorMode.value = ''
  replacingDocId.value = ''
  expandedChunksDocId.value = ''
  testResult.value = null
  loadDocuments(datasetId)
}

async function createDataset() {
  newDatasetError.value = ''
  const name = newDatasetName.value.trim()
  if (!name) {
    newDatasetError.value = '請輸入知識庫名稱（1 至 128 字）。'
    setErrorSummary('建立知識庫驗證未通過', newDatasetError.value, { fieldId: 'kw-new-dataset-name' })
    return
  }
  creatingDataset.value = true
  clearErrorSummary()
  try {
    const created = await readJson(await fetch('/api/knowledge/datasets', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    }))
    datasets.value = [...datasets.value, created]
    newDatasetName.value = ''
    selectedDatasetId.value = created.id
    documentMap.value = {
      ...documentMap.value,
      [created.id]: { documents: [], total: 0, page: 1, has_more: false, loading: false, error: '' }
    }
    setNotice(`已建立知識庫「${created.name}」。`)
    await loadStatus()
    emit('catalog-updated')
  } catch (error) {
    newDatasetError.value = error.message
    setErrorSummary('建立知識庫失敗', error.message, { fieldId: 'kw-new-dataset-name' })
  } finally {
    creatingDataset.value = false
  }
}

function startRenameDataset(ds) {
  renamingDatasetId.value = ds.id
  renameDatasetDraft.value = ds.name
  renameDatasetError.value = ''
}

function cancelRenameDataset() {
  renamingDatasetId.value = ''
  renameDatasetDraft.value = ''
  renameDatasetError.value = ''
}

async function saveRenameDataset(ds) {
  renameDatasetError.value = ''
  const name = renameDatasetDraft.value.trim()
  if (!name) {
    renameDatasetError.value = '知識庫名稱不可為空。'
    setErrorSummary('重新命名驗證未通過', renameDatasetError.value, { fieldId: 'kw-rename-dataset-input' })
    return
  }
  savingRename.value = true
  clearErrorSummary()
  try {
    const updated = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(ds.id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    }))
    datasets.value = datasets.value.map(item => item.id === ds.id ? updated : item)
    cancelRenameDataset()
    setNotice(`知識庫已重新命名為「${updated.name}」。`)
    emit('catalog-updated')
  } catch (error) {
    renameDatasetError.value = error.message
    setErrorSummary('重新命名知識庫失敗', error.message, { fieldId: 'kw-rename-dataset-input' })
  } finally {
    savingRename.value = false
  }
}

async function deleteDataset(ds) {
  deletingDatasetIds.add(ds.id)
  clearErrorSummary()
  try {
    await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(ds.id)}`, { method: 'DELETE' }))
    datasets.value = datasets.value.filter(item => item.id !== ds.id)
    const nextMap = { ...documentMap.value }
    delete nextMap[ds.id]
    documentMap.value = nextMap
    if (selectedDatasetId.value === ds.id) {
      selectedDatasetId.value = datasets.value[0]?.id || ''
      if (selectedDatasetId.value) await loadDocuments(selectedDatasetId.value)
    }
    setNotice(`已刪除知識庫「${ds.name}」。`)
    await loadStatus()
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('無法刪除知識庫', error.message)
  } finally {
    deletingDatasetIds.delete(ds.id)
  }
}

async function reindexDataset(ds) {
  reindexingDatasetIds.add(ds.id)
  clearErrorSummary()
  try {
    const result = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(ds.id)}/reindex`, { method: 'POST' }))
    if (result?.dataset) {
      datasets.value = datasets.value.map(item => item.id === ds.id ? result.dataset : item)
    }
    if (selectedDatasetId.value === ds.id) {
      await loadDocuments(ds.id)
    }
    setNotice(`已完成「${ds.name}」索引重建（${result.indexed_documents ?? 0} 份文件、${result.chunk_count ?? 0} 片段）。`)
    await loadStatus()
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('重建索引失敗', error.message)
  } finally {
    reindexingDatasetIds.delete(ds.id)
  }
}

async function reindexAllDatasets() {
  reindexingAll.value = true
  clearErrorSummary()
  try {
    const result = await readJson(await fetch('/api/knowledge/reindex-all', { method: 'POST' }))
    if (Array.isArray(result?.datasets) && result.datasets.length) {
      const byId = Object.fromEntries(result.datasets.map(d => [d.id, d]))
      datasets.value = datasets.value.map(d => byId[d.id] || d)
    } else {
      await loadDatasets()
    }
    if (selectedDatasetId.value) {
      await loadDocuments(selectedDatasetId.value)
    }
    setNotice(`已完成 ${result.reindexed_datasets ?? 0} 個知識庫批次重建索引。`)
    await loadStatus()
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('批次重建索引失敗', error.message)
  } finally {
    reindexingAll.value = false
  }
}

function triggerUploadInput() {
  uploadInputRef.value?.click?.()
}

async function uploadSingleFile(file) {
  if (!file || !selectedDatasetId.value) return
  uploadingFile.value = true
  clearErrorSummary()
  const datasetId = selectedDatasetId.value
  try {
    const formData = new FormData()
    formData.append('file', file)
    const uploaded = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents`, {
      method: 'POST',
      body: formData
    }))
    const entry = documentMap.value[datasetId] || { documents: [], total: 0, page: 1, has_more: false, loading: false, error: '' }
    const rest = entry.documents.filter(d => d.id !== uploaded.id)
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { ...entry, documents: [uploaded, ...rest], total: rest.length + 1 }
    }
    setNotice(`已上傳「${uploaded.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('上傳文件失敗', error.message)
  } finally {
    uploadingFile.value = false
  }
}

async function handleFileInputChange(event) {
  const file = event?.target?.files?.[0]
  await uploadSingleFile(file)
  if (event?.target) event.target.value = ''
}

async function handleFileDrop(event) {
  draggingOver.value = false
  const file = event?.dataTransfer?.files?.[0]
  await uploadSingleFile(file)
}

function openCreateNote() {
  editorMode.value = 'create'
  noteDraft.documentId = ''
  noteDraft.originalName = ''
  noteDraft.name = ''
  noteDraft.content = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

function closeNoteEditor() {
  editorMode.value = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

async function openEditDocument(doc) {
  if (!selectedDatasetId.value) return
  loadingDocId.value = doc.id
  clearErrorSummary()
  try {
    const data = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(selectedDatasetId.value)}/documents/${encodeURIComponent(doc.id)}/content`))
    if (data.editable === false) {
      setErrorSummary('此文件不支援線上文字編輯', '請使用「重新命名 / 覆蓋上傳」更新此檔案。')
      return
    }
    editorMode.value = 'edit'
    noteDraft.documentId = doc.id
    noteDraft.originalName = data.name || doc.name
    noteDraft.name = data.name || doc.name
    noteDraft.content = data.content ?? ''
    noteErrors.name = ''
    noteErrors.content = ''
  } catch (error) {
    setErrorSummary('無法讀取文件內容', error.message)
  } finally {
    loadingDocId.value = ''
  }
}

async function saveNote() {
  noteErrors.name = ''
  noteErrors.content = ''
  const name = noteDraft.name.trim()
  if (!name) {
    noteErrors.name = '請輸入文件名稱。'
    setErrorSummary('文件驗證未通過', noteErrors.name, { fieldId: 'kw-note-name' })
    return
  }
  if (!noteDraft.content.trim()) {
    noteErrors.content = '請輸入文件內容。'
    setErrorSummary('文件驗證未通過', noteErrors.content, { fieldId: 'kw-note-content' })
    return
  }
  const datasetId = selectedDatasetId.value
  savingNote.value = true
  clearErrorSummary()
  try {
    let savedDoc
    if (editorMode.value === 'create') {
      savedDoc = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/notes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, content: noteDraft.content })
      }))
    } else {
      savedDoc = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(noteDraft.documentId)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, content: noteDraft.content })
      }))
      const nextCache = { ...chunksCache.value }
      delete nextCache[noteDraft.documentId]
      chunksCache.value = nextCache
    }
    const entry = documentMap.value[datasetId] || { documents: [], total: 0, page: 1, has_more: false, loading: false, error: '' }
    const filtered = entry.documents.filter(d => d.id !== savedDoc.id)
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { ...entry, documents: [savedDoc, ...filtered], total: filtered.length + 1 }
    }
    closeNoteEditor()
    setNotice(`已儲存並更新索引「${savedDoc.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('儲存文件失敗', error.message)
  } finally {
    savingNote.value = false
  }
}

function openReplaceDocument(doc) {
  replacingDocId.value = doc.id
  replaceDraft.name = doc.name
  replaceDraft.file = null
}

function cancelReplaceDocument() {
  replacingDocId.value = ''
  replaceDraft.name = ''
  replaceDraft.file = null
}

function handleReplaceFileChange(event) {
  replaceDraft.file = event?.target?.files?.[0] || null
}

async function submitReplaceDocument(doc) {
  const datasetId = selectedDatasetId.value
  const name = replaceDraft.name.trim()
  if (!name && !replaceDraft.file) {
    setErrorSummary('更新文件驗證未通過', '請輸入新名稱或選擇要覆蓋上傳的檔案。', { fieldId: 'kw-replace-name' })
    return
  }
  savingReplace.value = true
  clearErrorSummary()
  try {
    let options
    if (replaceDraft.file) {
      const formData = new FormData()
      formData.append('file', replaceDraft.file)
      if (name) formData.append('name', name)
      options = { method: 'PUT', body: formData }
    } else {
      options = {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name })
      }
    }
    const updated = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(doc.id)}`, options))
    const entry = documentMap.value[datasetId]
    if (entry) {
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: { ...entry, documents: entry.documents.map(d => d.id === doc.id ? updated : d) }
      }
    }
    const nextCache = { ...chunksCache.value }
    delete nextCache[doc.id]
    chunksCache.value = nextCache
    cancelReplaceDocument()
    setNotice(`已更新文件「${updated.name}」。`)
    await loadStatus()
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('更新文件失敗', error.message)
  } finally {
    savingReplace.value = false
  }
}

let chunksRequestSeq = 0

async function toggleDocumentChunks(doc) {
  if (expandedChunksDocId.value === doc.id) {
    chunksRequestSeq += 1
    expandedChunksDocId.value = ''
    loadingChunksDocId.value = ''
    return
  }
  const requestId = ++chunksRequestSeq
  const datasetId = selectedDatasetId.value
  expandedChunksDocId.value = doc.id
  loadingChunksDocId.value = doc.id
  clearErrorSummary()
  try {
    const data = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(doc.id)}/chunks`))
    if (requestId !== chunksRequestSeq || expandedChunksDocId.value !== doc.id) return
    chunksCache.value = { ...chunksCache.value, [doc.id]: data.chunks || [] }
  } catch (error) {
    if (requestId !== chunksRequestSeq || expandedChunksDocId.value !== doc.id) return
    expandedChunksDocId.value = ''
    setErrorSummary('無法讀取文件片段', error.message)
  } finally {
    if (requestId === chunksRequestSeq) {
      loadingChunksDocId.value = ''
    }
  }
}

async function deleteDocument(doc) {
  const datasetId = selectedDatasetId.value
  deletingDocId.value = doc.id
  clearErrorSummary()
  try {
    await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(doc.id)}`, { method: 'DELETE' }))
    const entry = documentMap.value[datasetId]
    if (entry) {
      const nextDocs = entry.documents.filter(d => d.id !== doc.id)
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: { ...entry, documents: nextDocs, total: Math.max(0, (entry.total || 1) - 1) }
      }
    }
    if (expandedChunksDocId.value === doc.id) expandedChunksDocId.value = ''
    if (replacingDocId.value === doc.id) cancelReplaceDocument()
    setNotice(`已刪除文件「${doc.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('無法刪除文件', error.message)
  } finally {
    deletingDocId.value = ''
  }
}

async function runRetrievalTest() {
  const question = testQuestion.value.trim()
  if (!question || !selectedDatasetId.value) return
  testingRetrieval.value = true
  testResult.value = null
  clearErrorSummary()
  try {
    const data = await readJson(await fetch('/api/knowledge/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, dataset_ids: [selectedDatasetId.value] })
    }))
    testResult.value = data
  } catch (error) {
    setErrorSummary('檢索試測失敗', error.message)
  } finally {
    testingRetrieval.value = false
  }
}

async function downloadModel(model) {
  downloadingModelId.value = model.id
  clearErrorSummary()
  try {
    const updated = await readJson(await fetch('/api/knowledge/models/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: model.id })
    }))
    modelsCatalog.value = {
      ...modelsCatalog.value,
      models: modelsCatalog.value.models.map(m => m.id === model.id ? updated : m)
    }
    ensureModelPolling()
    setNotice(`已開始下載「${model.name}」權重。`)
  } catch (error) {
    setErrorSummary('啟動權重下載失敗', error.message)
  } finally {
    downloadingModelId.value = ''
  }
}

async function activateModel(model) {
  const body = { model_id: model.id }
  if (model.source === 'local') {
    const cfg = localOverrides[model.id] || { dim: model.dim, pooling: model.pooling }
    const dim = Number(cfg.dim)
    if (!Number.isInteger(dim) || dim < 64 || dim > 8192) {
      setErrorSummary('本機模型維度不正確', '向量維度必須為 64 至 8192 的整數。', { fieldId: `kw-local-dim-${model.id}` })
      return
    }
    body.dim = dim
    body.pooling = cfg.pooling || 'mean'
  }
  activatingModelId.value = model.id
  clearErrorSummary()
  try {
    const data = await readJson(await fetch('/api/knowledge/models/activate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }))
    modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
    syncLocalOverrides(modelsCatalog.value.models)
    setNotice(`已啟用嵌入模型「${model.name}」。`)
    await Promise.all([loadStatus(), loadDatasets()])
    emit('catalog-updated')
  } catch (error) {
    setErrorSummary('啟用嵌入模型失敗', error.message)
  } finally {
    activatingModelId.value = ''
  }
}

async function deleteModelWeight(model) {
  deletingModelId.value = model.id
  clearErrorSummary()
  try {
    await readJson(await fetch(`/api/knowledge/models/${encodeURIComponent(model.id)}`, { method: 'DELETE' }))
    await loadModels()
    setNotice(`已刪除權重「${model.filename}」。`)
  } catch (error) {
    setErrorSummary('刪除權重失敗', error.message)
  } finally {
    deletingModelId.value = ''
  }
}

let hasLoadedOnce = false

watch(() => props.active, isActive => {
  if (isActive) {
    ensureModelPolling()
    if (!hasLoadedOnce) {
      hasLoadedOnce = true
      void refreshAll()
    } else if (!loadingStatus.value && !status.value.ready) {
      loadStatus()
    }
  } else {
    stopModelPolling()
  }
}, { immediate: true })

onUnmounted(() => {
  unmounted = true
  stopModelPolling()
})

defineExpose({
  refreshAll
})
</script>

<style scoped>
.kw-root {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-raised);
  box-shadow: var(--shadow-1);
  min-width: 0;
  color: var(--text);
}
.kw-studio-shell {
  position: absolute;
  inset: 0;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
}
.kw-sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}
.kw-root :focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
.kw-root code {
  color: inherit;
  overflow-wrap: anywhere;
}

.kw-hero {
  flex: none;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 12px 16px 10px;
  display: grid;
  gap: 8px;
  box-shadow: var(--shadow-1);
}
.kw-hero-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px 20px;
  flex-wrap: wrap;
}
.kw-hero-title {
  display: grid;
  gap: 6px;
  min-width: 0;
  flex: 1 1 20rem;
}
.kw-title-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.kw-title-line h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.kw-title-line h2 i { color: var(--brand); }
.kw-step-pill {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  color: var(--brand-ink);
}
.kw-engine-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  color: var(--brand-ink);
  font-size: 12px;
  font-weight: 700;
}
.kw-hero-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  font-size: 12.5px;
  color: var(--text-2);
}
.kw-hero-meta i { color: var(--brand); margin-right: 4px; }
.kw-storage-path code { overflow-wrap: anywhere; }

.kw-hero-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.kw-kpis {
  display: flex;
  gap: 8px;
  margin: 0;
}
.kw-kpis > div {
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-raised);
  text-align: center;
  min-width: 66px;
}
.kw-kpis dt { font-size: 11px; color: var(--text-3); }
.kw-kpis dd { margin: 0; font-size: 16px; font-weight: 700; color: var(--text); }

.kw-subnav-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  border-top: 1px solid var(--border);
  padding-top: 10px;
}
.kw-subtabs {
  display: inline-flex;
  flex-wrap: wrap;
  padding: 3px;
  border-radius: var(--radius-md);
  background: var(--bg-sunken);
  border: 1px solid var(--border);
  gap: 4px;
}
.kw-subtabs button {
  min-height: 34px;
  padding: 0 14px;
  border-radius: 7px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-2);
  display: inline-flex;
  align-items: center;
  gap: 7px;
  transition: background-color var(--anim-fast), color var(--anim-fast);
}
.kw-subtabs button:hover { color: var(--text); }
.kw-subtabs button[aria-selected="true"] {
  background: var(--bg-surface);
  color: var(--text);
  box-shadow: var(--shadow-1);
}
.kw-tab-badge {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--warn-surface);
  color: var(--warn);
  border: 1px solid var(--warn-border);
}
.kw-notice {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ok);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.kw-error-summary {
  flex: none;
  align-items: center;
}
.kw-error-body {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}
.kw-error-body p { margin: 0; color: var(--text); }
.kw-error-link {
  color: var(--danger);
  font-weight: 700;
  text-decoration: underline;
  justify-self: start;
}
.kw-error-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  flex: none;
}

.kw-tabpanel {
  flex: 1 1 0;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.kw-studio-columns {
  flex: 1 1 0;
  min-height: 0;
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(215px, 0.72fr) minmax(0, 1.45fr) minmax(240px, 0.85fr);
  gap: 12px;
  align-items: stretch;
}
.kw-card {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  box-shadow: var(--shadow-1);
  min-width: 0;
  min-height: 0;
}
.kw-datasets-pane,
.kw-docs-pane,
.kw-probe-pane {
  overflow: hidden;
}
.kw-col-scroll {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-right: 2px;
}
.kw-models-card {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.kw-card-head {
  flex: none;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px 14px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--border);
  padding-bottom: 10px;
}
.kw-card-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.kw-card-head h3 i { color: var(--brand); }
.kw-subtitle {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--text-2);
}
.kw-count-pill {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  color: var(--text-2);
  font-size: 12px;
  font-weight: 700;
}

.kw-create-form { flex: none; display: grid; gap: 6px; }
.kw-inline-row { display: flex; gap: 8px; align-items: center; }
.kw-inline-row .kw-input { flex: 1; min-width: 0; }
.kw-field { display: grid; gap: 5px; min-width: 0; }
.kw-field-label { font-size: 12.5px; font-weight: 600; color: var(--text); }
.kw-input,
.kw-select,
.kw-textarea {
  min-height: 36px;
  width: 100%;
  padding: 7px 11px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  background: var(--bg-input);
  color: var(--text);
  font-size: 13px;
}
.kw-textarea { resize: vertical; line-height: 1.6; }
.kw-input:focus,
.kw-select:focus,
.kw-textarea:focus {
  border-color: var(--brand);
  box-shadow: 0 0 0 3px var(--brand-surface);
}
.kw-root [aria-invalid="true"] {
  border-color: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-surface);
}
.kw-field-error {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--danger);
  display: flex;
  align-items: center;
  gap: 5px;
}
.kw-hint { margin: 0; font-size: 12.5px; color: var(--text-3); line-height: 1.55; }

.kw-btn {
  min-height: 36px;
  padding: 7px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  white-space: nowrap;
  transition: background-color var(--anim-fast), border-color var(--anim-fast);
}
.kw-btn:hover:not(:disabled) { background: var(--bg-hover); }
.kw-btn.primary {
  background: var(--brand);
  border-color: var(--brand);
  color: var(--on-brand);
  font-weight: 700;
}
.kw-btn.primary:hover:not(:disabled) {
  background: var(--brand-hover);
  border-color: var(--brand-hover);
}
.kw-btn.danger {
  border-color: var(--danger-border);
  color: var(--danger);
}
.kw-btn.danger:hover:not(:disabled) { background: var(--danger-surface); }
.kw-btn.small { min-height: 30px; padding: 4px 10px; font-size: 12px; }
.kw-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.kw-btn-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }

.kw-dataset-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr;
  gap: 8px;
}
.kw-doc-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}
.kw-dataset-item {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 10px;
  transition: border-color var(--anim-fast), background-color var(--anim-fast);
}
.kw-dataset-item.selected {
  border-color: var(--brand);
  background: var(--brand-surface);
  box-shadow: inset 0 0 0 1px var(--brand);
}
.kw-dataset-select {
  width: 100%;
  text-align: left;
  display: grid;
  gap: 4px;
  color: var(--text);
}
.kw-dataset-name {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.kw-dataset-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: 12px;
  color: var(--text-2);
}
.kw-dataset-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.kw-rename-box { display: grid; gap: 8px; }
.kw-reindex-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--warn-border);
  background: var(--warn-surface);
  color: var(--text);
  font-size: 12px;
}

.kw-upload-zone {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px 16px;
  flex-wrap: wrap;
  padding: 14px 16px;
  border: 1.5px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  transition: border-color var(--anim-fast), background-color var(--anim-fast);
}
.kw-upload-zone.is-dragging {
  border-color: var(--brand);
  background: var(--brand-surface);
}
.kw-upload-copy {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  flex: 1 1 18rem;
  min-width: 0;
}
.kw-upload-copy > i { font-size: 24px; color: var(--brand); flex: none; }
.kw-upload-copy p { margin: 3px 0 0; font-size: 12px; color: var(--text-2); line-height: 1.5; }

.kw-editor-box {
  border: 1px solid var(--brand);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  padding: 14px 16px;
  display: grid;
  gap: 10px;
}

.kw-section {
  border-top: 1px solid var(--border);
  padding-top: 14px;
  display: grid;
  gap: 10px;
}
.kw-section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.kw-section h4 {
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.kw-section h4 i { color: var(--brand); }

.kw-doc-item {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  padding: 13px 15px;
  display: grid;
  gap: 10px;
}
.kw-doc-top-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px 16px;
  flex-wrap: wrap;
}
.kw-doc-main {
  flex: 1 1 220px;
  min-width: 0;
  display: grid;
  gap: 4px;
}
.kw-doc-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.kw-doc-title-row > i { color: var(--brand); font-size: 16px; }
.kw-doc-name { overflow-wrap: anywhere; }
.kw-doc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  font-size: 12px;
  color: var(--text-2);
}
.kw-doc-err { color: var(--danger); font-weight: 600; }
.kw-doc-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.kw-doc-subpanel {
  border-top: 1px solid var(--border);
  padding-top: 10px;
  display: grid;
  gap: 8px;
}
.kw-file-input { font-size: 12.5px; max-width: 100%; }

.kw-chunks-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
  max-height: 280px;
  overflow-y: auto;
}
.kw-chunk-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  padding: 10px 12px;
  display: grid;
  gap: 4px;
}
.kw-chunk-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--brand-ink);
  font-weight: 700;
}
.kw-chunk-card p {
  margin: 0;
  font-size: 12.5px;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.6;
}

.kw-test-results { display: grid; gap: 8px; }
.kw-result-summary { margin: 0; font-size: 13px; font-weight: 600; color: var(--text); }
.kw-hit-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}
.kw-hit-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-raised);
  padding: 10px 12px;
  display: grid;
  gap: 6px;
}
.kw-hit-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.kw-score-pill {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 700;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  color: var(--brand-ink);
}
.kw-hit-card p {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-2);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.kw-owned-card { display: grid; gap: 12px; }
.kw-kv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
  margin: 0;
}
.kw-kv-grid > div {
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-raised);
  min-width: 0;
}
.kw-kv-grid dt { font-size: 11.5px; color: var(--text-3); }
.kw-kv-grid dd { margin: 2px 0 0; font-size: 13px; font-weight: 600; color: var(--text); overflow-wrap: anywhere; }

.kw-reindex-all-banner { align-items: center; }
.kw-reindex-all-copy { flex: 1; min-width: 0; }
.kw-reindex-all-copy p { margin: 2px 0 0; font-size: 12.5px; color: var(--text-2); }

.kw-models-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 12px;
}
.kw-model-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  padding: 14px 16px;
  display: grid;
  gap: 10px;
  align-content: start;
}
.kw-model-card.is-active {
  border-color: var(--ok-border);
  background: var(--bg-surface);
  box-shadow: inset 0 0 0 1px var(--ok-border);
}
.kw-model-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  flex-wrap: wrap;
}
.kw-model-title { display: grid; gap: 2px; min-width: 0; }
.kw-model-file { font-size: 11.5px; color: var(--text-3); overflow-wrap: anywhere; }
.kw-model-badges { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.kw-source-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
  color: var(--text-2);
}
.kw-source-badge.is-curated {
  background: var(--brand-surface);
  border-color: var(--brand);
  color: var(--brand-ink);
}
.kw-model-specs {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(84px, 1fr));
  gap: 6px;
  margin: 0;
}
.kw-model-specs > div {
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  min-width: 0;
}
.kw-model-specs dt { font-size: 11px; color: var(--text-3); }
.kw-model-specs dd { margin: 1px 0 0; font-size: 12px; font-weight: 600; color: var(--text); overflow-wrap: anywhere; }

.kw-download-box { display: grid; gap: 6px; }
.kw-download-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--text-2);
}
.kw-progress {
  height: 10px;
  border-radius: 999px;
  background: var(--bg-sunken);
  border: 1px solid var(--border);
  overflow: hidden;
}
.kw-progress-fill {
  height: 100%;
  background: var(--brand);
  transition: width 240ms linear;
}
.kw-local-config {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--border);
}
.kw-model-actions { display: flex; flex-wrap: wrap; gap: 8px; }

.kw-empty {
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  padding: 20px 16px;
  display: grid;
  gap: 6px;
  justify-items: start;
}
.kw-empty-large { padding: 32px 24px; justify-items: center; text-align: center; }
.kw-empty > i { font-size: 26px; color: var(--brand); }
.kw-empty p { margin: 0; font-size: 12.5px; color: var(--text-2); line-height: 1.6; }

.spin { display: inline-block; animation: kw-spin 1s linear infinite; }
@keyframes kw-spin { to { transform: rotate(360deg); } }

@media (max-width: 959px) {
  .kw-root {
    aspect-ratio: auto;
    overflow: visible;
  }
  .kw-studio-shell {
    position: static;
    inset: auto;
  }
  .kw-tabpanel,
  .kw-studio-columns,
  .kw-models-card,
  .kw-col-scroll {
    flex: none;
    overflow: visible;
  }
  .kw-studio-columns {
    grid-template-columns: 1fr;
  }
}
@media (min-width: 1280px) and (min-height: 640px) {
  .kw-root {
    aspect-ratio: auto;
    flex: 1 1 0;
    height: 100%;
    min-height: 0;
  }
}
@media (max-height: 820px) {
  .kw-studio-shell { padding: 10px; gap: 8px; }
  .kw-hero { padding: 8px 14px; gap: 6px; }
  .kw-title-line h2 { font-size: 16px; }
}
@media (prefers-reduced-motion: reduce) {
  .kw-root *, .kw-root *::before {
    animation: none !important;
    transition: none !important;
  }
}
</style>
