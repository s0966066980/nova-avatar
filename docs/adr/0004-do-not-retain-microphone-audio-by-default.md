<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 預設不持久儲存麥克風音訊

使用者發話串流只供即時 Silero VAD 與 ASR 使用，完成、取消或斷線後立即清除記憶體緩衝與短生命週期暫存，不持久儲存原始麥克風音訊。只有使用者明確啟動既有錄製功能時才儲存會話影音；這讓持續 WebRTC 麥克風串流不會暗中改變產品的資料留存邊界。
