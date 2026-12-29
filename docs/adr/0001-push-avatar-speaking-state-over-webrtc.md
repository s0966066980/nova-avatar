<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 透過 WebRTC 主動推送數字人發話狀態

免按對話必須在數字人開始回覆時立即暫停收音，並在停止後可靠恢復。系統透過既有 WebRTC 會話的事件通道由伺服器主動推送開始／停止發話狀態，不採用高頻 `/is_speaking` 輪詢，也不由前端分析遠端音量猜測；這能讓收音狀態機使用與實際播放來源相同的權威狀態，同時避免輪詢延遲與短狀態漏判。
