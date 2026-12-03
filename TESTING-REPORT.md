# PropShield AI 測試執行報告與意見回饋

- **測試日期**：2026-11-30
- **依據文件**：[TESTING.md](TESTING.md)
- **測試目標**：PropShield AI 本機網站（`http://127.0.0.1:3000` 前端 + `http://127.0.0.1:8000` 後端）
- **備註**：未修改任何既有程式碼或資料檔；截圖腳本輸出至 `/tmp/ps_test_screens`，未覆寫 `demo/screenshots/`。

---

## 一、總覽結果

| 項目 | 結果 | 說明 |
| :--- | :--- | :--- |
| Section 1 服務連線檢查 | 通過 | `:8000/health` 與 `:3000` 皆已啟動並正常回應 |
| T10 自動化測試（評分引擎 / 後端 / 前端型別） | 通過 | `unittest` 46 OK、`pytest` 54 passed、`tsc --noEmit` 無錯誤 |
| T9 API 層級檢查（分析、匯出、竄改、大小上限、缺欄位） | 通過 | `200` / `200` / `403` / `413` / `422` 皆符合預期 |
| 方法 A 自動化瀏覽器截圖流程（T1–T5、T7 預覽） | 通過 | `demo/capture_screens.mjs` 產出 6 張截圖，畫面與數據核對無誤 |
| T6 圖層開關與地圖／暴露條點擊互動 | 未在瀏覽器實測 | 截圖腳本未執行勾選圖層與點擊暴露條；已透過程式碼檢視確認元件實作 |
| T7 瀏覽器按鈕下載觸發 | 部分實測 | 透過截圖確認 Modal 與三顆按鈕正常顯示，並透過 T9 `curl` 實測 PDF/DOCX 匯出回 `200` 與伺服器簽章文字 |
| T8 後端重啟後匯出應回 403 | 未重啟程序 | 依 `TESTING.md` 第 1 節規範未結束既有執行中的後端程序；同等的簽章驗證機制已於 T9 竄改測試測得 `HTTP 403` |

---

## 二、詳細測試紀錄

### 1. 服務狀態確認（Section 1）
檢查時本機已有前後端程序在監聽 `:8000` 與 `:3000`：
- `curl -sS -m 3 http://127.0.0.1:8000/health` → `{"status":"ok","assessment_provider":"propshield"}`
- `curl -sS -m 3 -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000` → `200`

### 2. 自動化測試（T10）
- **評分引擎**：`backend/.venv/bin/python -m unittest -q test_risk_engine`
  - 結果：`Ran 46 tests in 0.007s` → `OK`
- **後端測試**：`cd backend && .venv/bin/python -m pytest -q`
  - 結果：`54 passed, 280 warnings in 5.63s`（warnings 為 `pyproj` 與 `rasterio` 棄用警告）
- **前端型別檢查**：`frontend/node_modules/.bin/tsc -p frontend/tsconfig.json --noEmit`
  - 結果：無任何型別錯誤（exit code 0）
- **環境提醒**：執行 `node` / `npm` 時需確保 `/opt/homebrew/bin` 在 `PATH` 中；`next lint` 依文件說明未執行。

### 3. API 層級與安全性檢查（T9）
以 `demo/real_portfolio.csv` 進行實測：
1. **分析上傳**（`POST /api/analyze-portfolio`）：6 筆全部評估完成（`REAL-001` ELEVATED 42、`REAL-002` LOW 27、`REAL-003` LOW 23、`REAL-004` HIGH 79、`REAL-005` LOW 27、`REAL-006` ELEVATED 48）。
2. **正常匯出報告**（`POST /api/export-dd-report`）：
   - `?format=pdf` → `HTTP 200`（產出 14K 有效 PDF）
   - `?format=docx` → `HTTP 200`（產出 38K DOCX，內含 `Report generated at: 2026-12-01T03:01:41+00:00` 及每筆物業 `Assessment issued at: 2026-12-01T03:01:41+00:00 (server-signed)`）
3. **竄改分數後匯出**：將 `REAL-001` 的 `wildfire_score` 改為 `10` 後送出 → `HTTP 403`，回應：
   `{"detail":"Not issued by this server (edited, or analysed before a server restart): REAL-001. Re-run the analysis, then export."}`
4. **超過大小上限上傳**：送出 2.9 MiB 檔案 → `HTTP 413`，回應：
   `{"detail":"Request body exceeds 2162688 bytes"}`
5. **缺少 `address` 欄位 CSV**：送出 `foo\na\n` → `HTTP 422`，回應：
   `{"detail":"CSV must contain an address column"}`

### 4. 前端畫面與操作驗證（方法 A 截圖 + 人工檢視）
執行 `node demo/capture_screens.mjs --out /tmp/ps_test_screens` 順利產出 6 張截圖，並逐張開圖核對：

- **T1 首頁示範資料**（`01-home-demo-zh.png`）：
  - 黃色示範資料橫幅、右上角「已連線後端」綠燈、「EN」切換鈕、「預覽盡職調查附錄」皆正常顯示。
  - 總覽列顯示：物業 `5`、高阻力 `2`、中阻力 `2`、低阻力 `1`、待評估 `0`、高阻力資產價值 `US$1209.5萬`、減災預算合計 `US$11.9萬`。
  - 地圖正確載入 Esri 灰階底圖與點位；由 `InvestmentMemoModal.tsx` 程式確認 `isDemo` 為真時「匯出 PDF / Export Word」按鈕為 `disabled`。
- **T2 上傳洛杉磯郡清單 `demo/la_portfolio.csv`**（`02-uploaded-portfolio-zh.png`）：
  - 黃色示範橫幅消失，左側顯示「10 筆中顯示 10 筆」。
  - 總覽列顯示：物業 `10`、高阻力 `3`、中阻力 `0`、低阻力 `6`、待評估 `1`、高阻力資產價值 `US$1512萬`、減災預算合計 `US$33萬`。
  - 畫面可見前 8 筆分數（`LA-001` 28、`LA-002` 待評估、`LA-003` 67、`LA-004` 80、`LA-005` 27、`LA-006` 19、`LA-007` 20、`LA-008` 79）皆與 `TESTING.md` 預期一致，地圖上紅色 CAL FIRE 野火圖層清楚疊加。
- **T3 選取高阻力物業 `LA-003`**（`03-high-friction-selected-zh.png`）：
  - 右側評分卡顯示「高阻力」、預估保費倍數 `2.2–3.0 倍（可能需轉向 E&S 或 FAIR Plan）`、重置成本 `US$420萬`。
  - 三條物理風險分數條（洪水 18、野火 82、風雹 30）含 45 與 75 門檻刻度線。
  - 減災建議列出 `WF-01`（`US$6,500`）與 `WF-02`（`US$92,500`），且含完整中文承保影響說明。
- **T4 選取無法評估的物業 `LA-002`**（`04-not-assessed-selected-zh.png`）：
  - 右側顯示「尚未評估」與原因「此地址在 Census 查無唯一結果，請在 CSV 提供座標。」、無分數顯示。
  - 頂部「預覽盡職調查附錄」按鈕呈現禁用狀態，頁面未發生錯誤或當機。
- **T5 語言切換**（`05-english.png`）：
  - 切換至英文後，所有 UI、評分卡、減災建議（`WF-01`、`WF-02`）與承保影響均完整切換為英文，按鈕轉為「中文」。
  - *註*：`capture_screens.mjs` 切換英文後未再重新整理頁面，故 `localStorage` 持久化僅依 `i18n.tsx` 程式邏輯確認、未在瀏覽器重整實測。
- **T7 附錄預覽視窗**（`06-dd-appendix-modal-en.png`）：
  - 預覽視窗排版清晰，完整呈現 Verdict、Physical hazards and spatial evidence、Recommended mitigation 表格，以及 `Print or save as PDF`、`Export Word`、`Export PDF` 三個操作按鈕。

---

## 三、問題發現與意見回饋（依嚴重度整理）

### 1. [中] 中文首頁示範資料出現「中英夾雜」的減災建議文字（T1）
- **位置**：[frontend/src/lib/mockData.ts](frontend/src/lib/mockData.ts#L18-L21)、[frontend/src/lib/engineText.ts](frontend/src/lib/engineText.ts#L12-L55)
- **現象**：在 `01-home-demo-zh.png` 中文模式下，`PROP-001`（`Oakwood 24-Unit Apartments`）的 `WF-01` 行動為中文，但下方承保影響卻顯示英文 `Qualifies for California Safer from Wildfires rating discount.`；`WF-02` 的行動與影響更是整段顯示英文。
- **原因**：`engineText.ts` 只針對後端 `risk_engine.py` 產出的固定句型做比對翻譯，而 `mockData.ts` 為早期手寫示意文字，`WF-01` 剛好命中前綴而翻譯了一半、`WF-02` 則完全未命中而原樣輸出英文。雖然這是示範資料，但作為使用者打開網站看到的第一個畫面，中英混雜會影響專業感。
- **建議**：可補上示範資料專用字串的中文對照，或讓 `mockData.ts` 的行動／影響文字對齊引擎標準句型。

### 2. [低] 100 英尺防火緩衝圈在全郡縮放比例下幾乎不可見（T3 / T6）
- **位置**：[frontend/src/components/RiskMapCanvas.tsx](frontend/src/components/RiskMapCanvas.tsx#L37)
- **現象**：預設上傳多個洛杉磯郡分散物業後，地圖縮放約在 10 英里比例尺，此時 `BUFFER_M = 30.48`（100 英尺）的虛線緩衝圈半徑僅約 1–2 像素，完全被半徑 13px 的黑色選取圈遮住，使用者開啟／關閉「100 英尺防火緩衝」核取方塊時幾乎看不出差異。
- **建議**：點選左側清單或地圖物業時，可提供「縮放至該建物（Zoom to property）」小按鈕，或在點選單一物業時選擇性聚焦至建築尺度（例如 zoom 17–18），讓 100 ft 緩衝圈與周邊環境真正發揮視覺檢視作用。

### 3. [中 / 產品設計] 盡職調查附錄匯出僅支援「單筆物業」，無法一次匯出整份投資組合
- **位置**：[frontend/src/lib/api.ts](frontend/src/lib/api.ts#L63-L77)、[frontend/src/components/InvestmentMemoModal.tsx](frontend/src/components/InvestmentMemoModal.tsx#L36-L47)
- **現象**：後端 `/api/export-dd-report` 本身接收整個 `Portfolio`（可同時渲染多筆物業），但前端 `exportDueDiligenceReport` 寫死了 `total_properties: 1` 與 `properties: [property]`，導致使用者在 10 筆（或上百筆）投資組合中只能一筆一筆點開並分別匯出。
- **建議**：在附錄預覽視窗中增加「僅匯出此物業 / 匯出整份已評估投資組合」切換選項，可大幅提升商業不動產盡職調查的工作效率。

### 4. [低 / 環境設定] `frontend/.env.local` 與 `TESTING.md` 的 Host 不一致潛在風險
- **位置**：[frontend/.env.local](frontend/.env.local#L1)、[TESTING.md](TESTING.md#L24)
- **現象**：`TESTING.md` 指示後端以 `--host 127.0.0.1` 啟動（僅綁定 IPv4），但 `frontend/.env.local` 設定為 `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`。在部分系統或網路設定下，若 `localhost` 優先解析為 IPv6 `::1`，可能造成短暫連線逾時或失敗；此外前端使用 `127.0.0.1:3000` 呼叫 `localhost:8000` 屬於跨來源（CORS），雖目前 `main.py` 已開放且可正常運作，仍建議兩端統一使用 `127.0.0.1` 或讓 `uvicorn` 綁定 `localhost`。

### 5. [低 / 文件與腳本] `TESTING.md` 與 `capture_screens.mjs` 的小細節
- `demo/capture_screens.mjs` 預設會將截圖寫回 `demo/screenshots/`；若測試人員直接執行 `node demo/capture_screens.mjs` 而未加 `--out`，會覆蓋原本存放在專案內的截圖檔案，與 `TESTING.md` 第 5 節「不要修改程式碼或資料檔」略有衝突。建議於 `TESTING.md` 方法 A 範例中加上 `--out /tmp/propshield_screens`。
- `TESTING.md` T1 提到「這時按匯出應該不能用」，實際上「預覽盡職調查附錄」按鈕在示範模式下仍可點擊開啟視窗，被禁用的是視窗內的「匯出 PDF / Export Word」按鈕（列印按鈕仍可使用），建議文字上區分「預覽」與「匯出」會更精確。
- `T9` 實測時發現上傳 `demo/real_portfolio.csv`（6 筆）若遇到網路或 Census API 回應較慢時耗時會拉長，前端目前已有轉圈提示（`正在評估…`），體驗良好；若未來支援超過數十筆地址，建議在 UI 上補充「逐筆或批次進度／預估等待時間」提示。

---

## 四、整體評價

PropShield AI 在資料驗證、評分確定性、伺服器 HMAC 簽章防竄改、請求大小串流限制以及前後端錯誤隔離上都做得非常紮實。所有自動化測試（評分引擎 46 項、後端 54 項、前端型別檢查）與 API 邊界防護（403 / 413 / 422）在本次實測中皆全數通過，實際上傳 `la_portfolio.csv` 與 `real_portfolio.csv` 的評估與雙語介面呈現也相當流暢專業。若能補齊上述示範資料中文化、建築尺度縮放與整份組合匯出選項，整體使用體驗會更完整。
