<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# web

Nova Avatar 的前端：**控制台**（管理者對話與設定）與**數位人舞台**（`stage.html`，訪客畫面）。
Vue 3＋Vite 5；正式使用由後端（埠 8010）同源提供建置後的 `web/dist`，沒有獨立的前端服務。

## 控制台與舞台操作

| 想執行的操作 | 入口 |
| --- | --- |
| 清空目前控制台的對話 | 控制台對話畫面的「清空紀錄」 |
| 設定每個數位人的中、英、日、韓聲線 | 設定中心 → 數位人、AI 與知識設定 → 數位人設定檔 → 聲音 |
| 切換舞台回覆語系 | 舞台右上角的地球圖示；進場預設為繁體中文 |
| 修改舞台的四張圖與問句 | 設定中心 → 舞台與看板排版 → 點圖提問；可存多個版本，選取的版本儲存後用在舞台 |
| 切換控制台介面語言（繁中、英、日、韓） | 設定中心 → 系統偏好與自訂 → 介面語系；選擇後立即生效並記在這個瀏覽器 |
| 調整 MuseTalk 推論畫質 | 設定中心 → Avatar模型 → MuseTalk 推論畫質，選擇數位人設定檔後按「儲存並套用」 |

設定中心已移除「對話記憶與語系」分頁與「調整保留上限與語音」表單。若部署需要修改新對話的歷史訊息保留上限，請使用[伺服器設定](../config/README.md#注意)。

## 舞台畫面

舞台不用說明文字，狀態由麥克風的顏色與圖示表達：白色等待、綠色聽到了、黃色思考、停止符號表示點一下可打斷、紅色表示出錯或沒有麥克風。自動收音時點麥克風只有回饋，不會關閉收音。

- **點圖提問**：麥克風兩旁的四張圖，點一下就問出控制台設定的問句。思考與回答時隱藏。
- **延伸詢問**：回答結束後，麥克風上方出現最多三句 AI 依這次回答寫的問句，點了就以那一句提問；數位人不會唸出來。只從知識庫中確實相關的段落出題，知識庫沒有相關內容時不顯示。
- **看板**：回答時展開，說完或被打斷就收進圖示。
- **文字輸入**：在控制台開啟後，舞台角落出現鍵盤圖示，點一下才展開輸入框。

## 選用與製作人物素材

在「設定中心 → Avatar模型」查看人物素材管理、MuseTalk 權重與素材製作。[臉部偵測器](../avatar/README.md#選擇臉部偵測器)、臉框位移與下巴留白只在製作 MuseTalk 素材時寫入，已有素材需重新匯入影片。

同頁的 [MuseTalk 權重](../avatar/README.md#切換-musetalk-權重)由所有 MuseTalk 人物共用。套用前請先中斷控制台與舞台連線，或等待兩者都斷線後自動套用。

製作完成後，到「數位人、AI 與知識設定 → 數位人設定檔」選擇人物素材，再按「儲存並套用」。每份 MuseTalk 設定檔可在「Avatar模型 → MuseTalk 推論畫質」分別調整貼回插值與嘴部銳化。沿用舊設定檔時，首次調整前採用全域畫質。

## 用途

- 不負責：任何業務邏輯與資料保存。對話輪次、角色、設定與存取控制都在後端（`core/`）；
  前端只呈現狀態並送出請求。
- 控制台入口 `index.html`＋`src/main.js`，舞台入口 `stage.html`（獨立頁，不載入控制台程式）。

## 安裝

需要 Node.js 22+ 與 npm。`bash scripts/setup-env.sh musetalk` 會一併安裝前端依賴；單獨安裝：

```bash
cd web
npm ci
```

## 套件說明

| 類別 | 套件 | 用途 |
| --- | --- | --- |
| 框架 | `vue` 3、`vite` 5、`@vitejs/plugin-vue` | 介面與建置 |
| 樣式 | `bootstrap` 5、`bootstrap-icons`、`@fontsource/*` | 由 npm 打包，場域斷網時仍可顯示 |
| 內容 | `marked`、`dompurify` | Markdown 回答顯示與消毒（ESLint 禁止新增 `v-html`） |
| 開發 | `eslint`（含 vue、html 外掛）、`jsdom`、`playwright-core`、`js-yaml` | 檢查、前端測試（需 Chrome 或 `CHROME_PATH`）、讀取 `config/` |

## 資料夾架構

```text
web/
├── index.html、stage.html   控制台與舞台的入口頁
├── vite.config.js           讀取 config/ 的埠與 SSL；開發伺服器代理 API 到後端
├── eslint.config.js
├── src/
│   ├── main.js、App.vue    控制台進入點與根元件
│   ├── console-prototype.css、console-glass.css
│   │                        控制台的色彩 token 與版面；元件的玻璃外觀
│   ├── components/          Vue 元件（設定面板、角色、對話…）
│   │   ├── knowledge/       KnowledgeWorkbench.vue 的資料集清單、文件面板、筆記編輯、檢索測試、模型分頁與樣式
│   │   └── settings/        SettingsPanel.vue 的分頁本體、互動卡片、回收桶、確認對話框與頁尾
│   ├── composables/         useRuntimeSettings、useWebRTC、useI18n，以及設定導覽、資產回收桶、
│   │                        知識庫狀態、通知、主控台對話等組合函式
│   ├── settings/            語音、舞台、數位人各自的設定狀態與請求
│   ├── stage/               舞台的麥克風與圖示版面（控制台預覽共用）、字幕、看板、連線、兩側延伸場景與 kiosk 邏輯
│   ├── roles/               角色組合與交接的狀態
│   ├── knowledge/           知識庫工作台的 API 用戶端、格式化與資料、嵌入模型、回饋狀態
│   ├── console/             控制台的主題、看板與輪次提交狀態，以及後端健康檢查、
│   │                        錄影、偏好、WebRTC 連線與語音事件處理
│   ├── locales/             en-US、ja-JP、ko-KR 介面文字（鍵為繁體中文原文）
│   └── *.js                 單一用途的輔助模組（markdown、knowledgeScope、greeting…）
└── tests/                   node --test 的前端測試，fixtures/ 與 helpers/ 為共用輔助
```

## 開發與測試

```bash
npm run lint          # ESLint，--max-warnings 0
CI=1 npm test         # node --test tests/*.test.js；CI=1 時缺 Chrome 會失敗
npm run build         # 產生 web/dist；後端只提供 web/dist，缺少時啟動失敗
npm run dev           # Vite 開發伺服器，只綁 127.0.0.1:3000，不作正式入口
```

控制台文字的原文是繁體中文，直接寫在程式裡並包在 `t('…')`；`locales/` 的英、日、韓字典以原文為鍵。
新增或修改文字時，三份字典要一起更新，`tests/i18n.test.js` 會列出缺少的句子。後端訊息維持繁體中文，
由前端以同一份字典翻譯（含 `{0}` 的鍵會比對已填值的句子），查不到時顯示原文。
訪客舞台的語系是對話語系（zh-TW、en-US、ja-JP、ko-KR），與控制台介面語言無關；它涵蓋辨識、回答、字幕、看板與舞台文字。舞台專用文字在 `src/stage/stageLocale.js`；輸入框與網頁來源的日韓文字沿用 `src/locales/`。
