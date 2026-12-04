// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { useEmbeddingModels } from './useEmbeddingModels.js'
import { useKnowledgeData } from './useKnowledgeData.js'
import { useWorkbenchFeedback } from './useWorkbenchFeedback.js'

// provide/inject key of the shared workbench store.
export const KNOWLEDGE_WORKBENCH = Symbol('KNOWLEDGE_WORKBENCH')

// Created once in the root component; child components inject it.
export function createKnowledgeWorkbench(emit) {
  const feedback = useWorkbenchFeedback(emit)
  const data = useKnowledgeData({
    feedback,
    onStatusUpdated: snapshot => emit('status-updated', snapshot)
  })
  const models = useEmbeddingModels({
    feedback,
    onActivated: () => Promise.all([data.loadStatus(), data.loadDatasets()])
  })
  return { feedback, data, models }
}
