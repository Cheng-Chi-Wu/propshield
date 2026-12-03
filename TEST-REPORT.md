# PropShield AI 網站檢視與 `TESTING.md` 執行測試報告

- **執行日期**：2026-11-30
- **專案目錄**：`~/Desktop/Climate`
- **依據文件**：[`TESTING.md`](./TESTING.md)
- **執行原則**：不修改任何既有程式碼或資料檔，依實際執行與檢視結果回報。

---

## 一、網站架構與畫面總覽

本資料夾內的網站為 **PropShield AI（商業不動產氣候與保險承保工作台）**，採用前分離架構：

- **前端（Next.js + MapLibre GL）**：[`frontend/src/app/page.tsx`](./frontend/src/app/page.tsx)
  - 頂部導覽列：品牌標題、後端連線燈號（`已連線後端` / `離線示範`）、中英文切換（`EN` / `中文`，存於 `localStorage['propshield.lang']`）、`預覽盡職調查附錄` 按鈕。
  - 總覽列（[`PortfolioOverview.tsx`](./frontend/src/components/PortfolioOverview.tsx)）：依保險阻力分色、依重置成本比例排寬的「資本暴露條」，以及物業數、高/中/低阻力/待評估數、高阻力資產價值、減災預算合計等 KPI。
  - 三欄主工作區：
    1. 左欄：CSV 上傳區塊（上限 500 筆 / 2 MiB）、阻力等級篩選按鈕與物業清單。
    2. 中欄（[`RiskMapCanvas.tsx`](./frontend/src/components/RiskMapCanvas.tsx)）：Esri World Light Gray 底圖 + FEMA NFHL 洪水區 WMS + LA County CAL FIRE 野火分區圖層 + 100 英尺緩衝圈 + 下方空間指標列。
    3. 右欄：單一物業評分卡（保險阻力等級、預估保費倍數、重置成本、三維物理風險分數條含 45/75 門檻刻度、減災改造建議與資料來源）。
  - 報告預覽彈窗（[`InvestmentMemoModal.tsx`](./frontend/src/components/InvestmentMemoModal.tsx)）：預覽單一物業的盡職調查附錄，支援瀏覽器列印／另存 PDF，以及呼叫後端匯出 `.pdf` 與 `.docx`。
- **後端（FastAPI + 空間管線 + 確定性評分引擎）**：[`backend/propshield/main.py`](./backend/propshield/main.py)、[`risk_engine.py`](./risk_engine.py)、[`backend/propshield/reports.py`](./backend/propshield/reports.py)
  - 提供 `GET /health`、`POST /api/analyze-portfolio`、`POST /api/export-dd-report?format=pdf|docx`，並以 HMAC-SHA256 簽章（[`attestation.py`](./backend/propshield/attestation.py)）驗證匯出資料未遭竄改且由同一次啟動的伺服器核發。

---

## 二、測試環境與啟動檢查

依 `TESTING.md` 第 1 節檢查本機服務：
- 執行前 `127.0.0.1:8000`（`Python` PID `41385`）與 `127.0.0.1:3000`（`node` PID `40872`）已在背景運行，依文件規範未中止既有程序。
- **健康檢查實測**：
  - `curl -sS http://127.0.0.1:8000/health` → `{"status":"ok","assessment_provider":"propshield"}`（正常，已載入真實圖層）。
  - `curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000` → `200`。
- **備註**：本機 `node` / `npm` 位於 `/opt/homebrew/bin`，非互動式 shell 若預設 `PATH` 未包含 `/opt/homebrew/bin`，執行前端指令需加上 `PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"`。

---

## 三、`TESTING.md` 逐項測試結果

| 測試項目 | 執行方式 | 結果 | 實測摘要 |
| :--- | :--- | :--- | :--- |
| **方法 A：截圖腳本** | `node demo/capture_screens.mjs --out /tmp/ps_test_screens` | **通過** | 結束代碼 `0`，成功產出 6 張截圖（`01`～`06`）並完成畫面檢視。 |
| **T1 首頁（示範資料）** | 無頭 Chrome + 截圖 `01` + 彈窗按鈕檢查 | **通過** | 黃色示範橫幅顯示、`已連線後端` 綠燈、總覽數字為 `5 / 高 2 / 中 2 / 低 1 / 待評估 0`。打開附錄預覽時顯示 `示範資料無法匯出`，`匯出 PDF` 與 `匯出 Word` 皆為 `disabled: true`。 |
| **T2 上傳 LA 清單** | 瀏覽器上傳 `demo/la_portfolio.csv`（截圖 `02`）＋ API `curl` 驗證 | **通過** | 橫幅消失，顯示 `10 筆中顯示 10 筆`，總覽 `物業 10 / 高 3 / 中 0 / 低 6 / 待評估 1`。API 實測分數與 `TESTING.md` 預期表完全一致（誤差 0 分）。 |
| **T3 高阻力物業** | 點選 `LA-003`（截圖 `03`） | **通過** | 顯示 `高阻力`、`2.2–3.0 倍`、`US$420萬`，三條分數條含 45/75 刻度，`WF-01`（`US$6,500`）與 `WF-02`（`US$92,500`）皆正常列出，地圖選取黑圈正確。 |
| **T4 待評估物業** | 點選 `LA-002`（截圖 `04`） | **通過** | 右側顯示 `尚未評估` 與原因（`此地址在 Census 查無唯一結果，請在 CSV 提供座標。`），無分數，`預覽盡職調查附錄` 按鈕停用，無頁面當掉或錯誤。 |
| **T5 語言切換** | 切換 `EN`（截圖 `05`） | **通過** | 介面、風險等級、減災措施與承保影響文字皆切換為英文，重新整理後保留 `localStorage` 語言設定。 |
| **T6 地圖圖層與聯動** | 無頭 Chrome 腳本驗證圖層核取方塊、暴露條點擊與圖磚回應 | **部分驗證通過** | 3 個圖層開關皆可切換 false/true；點擊資本暴露條區段（`JPL foothill area`）後右側評分卡成功切換為該物業；Esri 底圖（37 次 HTTP 200）與 FEMA WMS（18 次 HTTP 200）皆正常載入。（註：未以座標點擊模擬直接點擊地圖 Canvas 上的單一點位。） |
| **T7 匯出報告（UI）** | 無頭 Chrome 上傳 `demo/real_portfolio.csv` 後點擊 `匯出 PDF` 與 `匯出 Word` | **通過** | 兩個請求皆回傳 `HTTP 200`（`application/pdf` 與 `.docx` MIME type）；檢視產出 `/tmp/ps_report.docx` 確認每筆物業均含 `Assessment issued at: ... (server-signed)`；瀏覽器 Console 錯誤為 `0` 筆。 |
| **T8 重啟後端匯出 403** | 未重啟既有背景程序 | **未實測（刻意略過）** | 依 `TESTING.md` 第 1 節「不要直接結束別人的程式」未重啟 PID `41385`；伺服器簽章拒絕機制已於 T9 竄改測試驗證 `HTTP 403`。 |
| **T9 API 層級檢查** | `curl` 實測 `/api/analyze-portfolio` 與 `/api/export-dd-report` | **通過** | `real_portfolio.csv` 分析 `200`；原樣匯出 PDF/DOCX 皆 `200`；竄改分數後匯出回 `HTTP 403`（`Not issued by this server ... REAL-001`）；2.9 MiB 超大檔案回 `HTTP 413`（`Request body exceeds 2162688 bytes`）；缺少 `address` 欄位回 `HTTP 422`（`CSV must contain an address column`）。 |
| **T10 自動化測試** | 執行 `unittest`、`pytest`、`tsc --noEmit` | **通過** | `test_risk_engine`：`Ran 46 tests in 0.007s` / `OK`；後端 `pytest`：`54 passed, 280 warnings in 5.63s`；前端 `tsc --noEmit`：無錯誤輸出（exit code 0）。 |

---

## 四、檢視後發現的問題與改進建議（意見回覆）

### 1. [中] 首頁示範資料中英混雜，且綜合分數與現行公式差 1 分
- **現象**：在中文首頁（`01-home-demo-zh.png`）點選預設第一筆 `Oakwood 24-Unit Apartments` 時，`WF-01` 顯示中文措施但下方承保影響卻是英文 `Qualifies for California Safer from Wildfires rating discount.`，而 `WF-02` 整段（措施與承保影響）皆為英文；此外該筆示範綜合分數寫為 `68`。
- **原因**：[`frontend/src/lib/mockData.ts`](./frontend/src/lib/mockData.ts) 為手寫佔位資料，其中 `WF-02`（圍籬建議）與 `WF-01` 的影響句子不在 [`frontend/src/lib/engineText.ts`](./frontend/src/lib/engineText.ts) 的固定比對規則內，因此保留原文；綜合分數 `68` 則是早期範例未隨 `risk_engine.py`（`67`）更新。
- **建議**：若示範資料希望提供完整雙語體驗，建議在 `engineText.ts` 補上示範資料專用字串對照（或讓示範資料改用與引擎一致的措辭），並同步示範分數或註明範例差異，減少初次使用者的困惑。

### 2. [中] CSV 批量分析耗時波動較大且缺少進度回饋
- **現象**：以 `curl` 上傳 `demo/la_portfolio.csv`（10 筆地址）實測耗時約 **5 分 51 秒**（16:59:38 → 17:05:29），而前一次無頭 Chrome 執行同一份檔案則在約 37 秒內完成。
- **原因**：[`backend/propshield/services.py`](./backend/propshield/services.py) 會對未附座標的地址呼叫美國 Census Geocoder（單次 `timeout=15` 秒、並行限制 `Semaphore(5)`），加上大型空間圖層查詢，當外部地理編碼服務回應變慢時會大幅拉長等待時間，但前端僅顯示單純的 `評估中…`。
- **建議**：在前端加入「每筆地理編碼可能需數十秒至數分鐘，建議超過 N 筆時提供座標欄位」的提示，或在後端/前端實作分批進度回報或可設定的單次請求逾時提醒。

### 3. [中] 匯出報告僅匯出「單一選取物業」，且含地圖佔位字樣與未四捨五入浮點數
- **現象**：檢視實際匯出的 `/tmp/ps_report.docx`：
  1. 報告文字仍包含 `[MAP PLACEHOLDER: Insert verified FEMA / wildfire / building footprint map with source and date.]`，因為 [`frontend/src/lib/api.ts`](./frontend/src/lib/api.ts#L63-L77) 尚未傳送地圖截圖，[`backend/propshield/reports.py`](./backend/propshield/reports.py#L50) 固定輸出佔位行。
  2. 空間指標顯示原始未截斷的長浮點數（例如 `nearest_neighbor_ft: 25.258652546519553`、`fema_nri_percentile: 92.86351786175635`）。
  3. 在前端按下「預覽盡職調查附錄」並匯出 PDF/Word 時，實測只會送出**當前選取的那 1 筆物業**（`properties: [property]`），而不是整個投資組合。
  4. 匯出文件固定為純英文（且 ReportLab 預設字型未嵌入中文字體，若 CSV 的 `property_name` 含中文，PDF 可能出現缺字方塊）。
- **建議**：
  - 在「預覽盡職調查附錄」與匯出按鈕旁明確標示「單一物業報告」或新增「匯出整份投資組合」選項。
  - 在 `reports.py` 對浮點指標格式化（例如小數 1～2 位），並規劃整合前端地圖截圖或移除佔位字串改為明確圖資說明。

### 4. [低] 中英文幣別簡寫精度不一致（`US$33萬` vs `$329.5K`）
- **現象**：上傳 `la_portfolio.csv` 後，總覽列的「減災預算合計」在英文版顯示 `$329.5K`，切回中文版則顯示 `US$33萬`（因 `$329,500` 以「萬」為單位且 `maximumFractionDigits: 1` 下四捨五入進位差異，實測 `32.95萬` 被進位成 `33萬`，少了 `$500` 的細節）。
- **建議**：在 [`frontend/src/lib/format.ts`](./frontend/src/lib/format.ts#L15-L23) 針對 `zh-TW` 的 `萬` 單位適度保留小數位（或改用千分位完整金額／一致精度），避免切換語言時數字看似有出入。

### 5. [低] 100 英尺緩衝圈與選取縮放體驗
- **現象**：在全洛杉磯郡尺度的地圖視角（比例尺 `10 mi`）下，選取物業後的 `100 ft (30.48 m)` 防火緩衝橘色虛線圈小於選取黑框（`circle-radius: 13` px），肉眼幾乎不可見；且 FEMA 洪水圖層在郡級遠景下也相當稀疏不明顯，必須手動放大到街區層級才能看清。
- **建議**：在 [`RiskMapCanvas.tsx`](./frontend/src/components/RiskMapCanvas.tsx#L168) 選取物業時，可視需要提供「縮放至該物業（如 `zoom: 16`）」的快捷按鈕或提示，讓使用者能一鍵檢視 100 ft 防火緩衝與 FEMA 邊界。

### 6. [低] 缺少 `favicon.ico`（404）與 `next lint` 未初始化
- **現象**：瀏覽器連線實測時 `http://127.0.0.1:3000/favicon.ico` 回傳 `HTTP 404`（屬靜態圖示缺失，不影響功能）。此外如 `TESTING.md` 所述，`frontend/` 尚未建立 ESLint 設定。
- **建議**：補上 `frontend/src/app/icon.svg` 或 `favicon.ico` 即可消除該 404 請求。

---

## 五、整體結論

PropShield AI 目前的核心流程（空間圖層查詢、確定性風險評分、高/低阻力與待評估邊界處理、HMAC 伺服器簽章防竄改、PDF/DOCX 匯出與自動化測試）**運作穩定且全部通過本輪驗證**，所有計算結果與邊界錯誤處理皆符合 [`TESTING.md`](./TESTING.md) 與 [`PLAN.md`](./PLAN.md) 規格；上述建議主要集中在示範文案雙語一致性、長耗時請求提示、報告格式細節與地圖縮放體驗優化。
