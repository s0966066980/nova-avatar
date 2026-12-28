// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from '../composables/useI18n.js'
// Client of the admin-only /api/knowledge routes. Every route answers
// {code, msg, data}; failures throw KnowledgeApiError carrying the
// Traditional Chinese reason.

export class KnowledgeApiError extends Error {
  constructor(message, { status = 0 } = {}) {
    super(message)
    this.name = 'KnowledgeApiError'
    this.status = status
  }
}

const BASE = '/api/knowledge'
const datasetPath = id => `${BASE}/datasets/${encodeURIComponent(id)}`
const documentPath = (datasetId, docId) => `${datasetPath(datasetId)}/documents/${encodeURIComponent(docId)}`

// ``fetchImpl`` defaults to the page's fetch at call time, so the console's
// test overrides see every request.
export function createKnowledgeApi(fetchImpl = (...args) => globalThis.fetch(...args)) {
  async function request(method, url, { json, form } = {}) {
    const init = {}
    if (method !== 'GET') init.method = method
    if (json !== undefined) {
      init.headers = { 'Content-Type': 'application/json' }
      init.body = JSON.stringify(json)
    } else if (form) init.body = form
    const response = await (Object.keys(init).length ? fetchImpl(url, init) : fetchImpl(url))
    let body = null
    try {
      body = await response.json()
    } catch {
      throw new KnowledgeApiError(t('伺服器回應格式錯誤（HTTP {0}）', response.status), { status: response.status })
    }
    if (!response.ok || body?.code !== 0) {
      throw new KnowledgeApiError(t(body?.msg) || t('請求失敗（HTTP {0}）', response.status), { status: response.status })
    }
    return body.data
  }
  const get = url => request('GET', url)
  const post = (url, json) => request('POST', url, { json })

  return {
    getStatus: () => get(`${BASE}/status`),
    listDatasets: () => get(`${BASE}/datasets`),
    createDataset: name => post(`${BASE}/datasets`, { name }),
    renameDataset: (id, name) => request('PATCH', datasetPath(id), { json: { name } }),
    deleteDataset: id => request('DELETE', datasetPath(id)),
    reindexDataset: id => request('POST', `${datasetPath(id)}/reindex`),
    reindexAll: () => request('POST', `${BASE}/reindex-all`),
    listDocuments: (id, page) => get(`${datasetPath(id)}/documents?page=${page}`),
    uploadDocument: (id, formData) => request('POST', `${datasetPath(id)}/documents`, { form: formData }),
    getDocumentContent: (id, docId) => get(`${documentPath(id, docId)}/content`),
    createNote: (id, { name, content }) => post(`${datasetPath(id)}/notes`, { name, content }),
    saveNote: (id, docId, { name, content }) => request('PUT', documentPath(id, docId), { json: { name, content } }),
    // A file replaces the content (multipart); without one only the name changes (JSON).
    updateDocument: (id, docId, { name, file }) => {
      if (file) {
        const form = new FormData()
        form.append('file', file)
        if (name) form.append('name', name)
        return request('PUT', documentPath(id, docId), { form })
      }
      return request('PUT', documentPath(id, docId), { json: { name } })
    },
    getChunks: (id, docId) => get(`${documentPath(id, docId)}/chunks`),
    deleteDocument: (id, docId) => request('DELETE', documentPath(id, docId)),
    testRetrieval: (question, datasetIds) => post(`${BASE}/test`, { question, dataset_ids: datasetIds }),
    testProfileScope: (profileId, selection, question) => post(`${BASE}/test`, { profile_id: profileId, selection, question }),
    listModels: () => get(`${BASE}/models`),
    downloadModel: modelId => post(`${BASE}/models/download`, { model_id: modelId }),
    activateModel: body => post(`${BASE}/models/activate`, body),
    deleteModel: id => request('DELETE', `${BASE}/models/${encodeURIComponent(id)}`)
  }
}

export const knowledgeApi = createKnowledgeApi()
