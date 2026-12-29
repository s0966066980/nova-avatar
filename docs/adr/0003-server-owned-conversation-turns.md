<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 由伺服器編排完整對話輪次

後端 Silero 切出完整使用者發話後，由伺服器直接依序執行 STT、LLM 與 TTS，並向前端推送輪次狀態、使用者辨識文字和數字人回覆文字。免按對話、按住說話與按鍵插話都使用相同的 WebRTC 上行音軌與伺服器輪次編排；前端不再以 Web Speech API 或 MediaRecorder 錄音檔重新呼叫 `/asr`、`/human`。單一伺服器編排者能避免重複請求、跨端競態和難以恢復的半完成輪次。
