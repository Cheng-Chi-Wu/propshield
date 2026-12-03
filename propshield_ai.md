# PropShield AI — 前端交付報告、檔案位置與本地操作指南

**負責角色：** Gemini（總架構師 & 地理空間前端）  
**交付檔案：** `propshield-frontend.zip`（共 16 個檔案）  
**目標部署路徑：** `~/Desktop/climate/frontend/`  
**更新日期：** 2026-11-22  

---

## 一、 核心交付成果總覽

本次開發已嚴格依據《PropShield AI 產品架構與 4-Agent 開發藍圖》的 `schema.json` 數據契約，完成深色模式商業地產風險工作台（Dark Mode GIS Workstation）：

1. **Mapbox GL JS + Deck.gl 互動地理空間畫布 (`RiskMapCanvas.tsx`)**
   * **FEMA 官方洪泛區圖磚**：直接掛載美國聯邦 FEMA NFHL 公開 WMS 圖層，支援即時開關。
   * **Deck.gl 矢量風險疊加**：透過 `MapboxOverlay` 繪製 **100ft（30.48m）防火緩衝圈**、**CAL FIRE / WUI 野火熱區光暈** 與 **投資組合互動點位**（點擊地圖點位可同步切換右側承保評分卡）。
   * **3D 建築輪廓與截圖擷取**：支援 Mapbox 3D 鄰棟建築輪廓切換，並內建 `captureSnapshot()` 方法，匯出報告時可自動將當前地圖轉為 Base64 圖片傳送至後端。
   * **零報錯自動降級**：若尚未填入 Mapbox Token，畫布會自動切換至離線戰術 GIS 預覽模式，確保介面正常運作不崩潰。

2. **後端 API 串接與工作台狀態管理 (`api.ts`, `page.tsx`)**
   * **後端連線偵測**：啟動時自動呼叫 `GET /health`，並在頂部導覽列顯示 `FastAPI Live`（已連線後端）或 `Demo Data Mode`（離線展示模式）。
   * **批量 CSV 上傳與篩選**：實作 `POST /api/analyze-portfolio`（`multipart/form-data`），具備載入動畫、結構化錯誤提示條，以及保險阻力等級快速篩選（`ALL` / `HIGH` / `ELEVATED` / `LOW`）。
   * **投資備忘錄附錄預覽與匯出 (`InvestmentMemoModal.tsx`)**：提供白底專業報告預覽視窗，支援呼叫 `POST /api/export-dd-report` 匯出 **Word (`.docx`)** 或 **PDF (`.pdf`)**，並內建瀏覽器列印／另存 PDF 備援功能。

3. **容錯保護與內建加州測試集 (`ErrorBoundary.tsx`, `mockData.ts`)**
   * 使用 `ErrorBoundary` 包覆 GIS 地圖畫布，隔離 WebGL 或圖磚載入異常。
   * 內建 5 筆加州商業不動產測試標的（Pasadena 24 戶公寓、Long Beach 倉庫、Malibu 商場、Los Angeles 公寓、San Diego 32 戶公寓），解壓啟動後即可完整展示端到端流程。

---

## 二、 檔案目錄結構與位置

請將 `propshield-frontend.zip` 解壓縮至您桌面的 `climate` 資料夾內，完整檔案位置與用途如下：

```text
~/Desktop/climate/
└── frontend/
    ├── .env.local.example                  # 環境變數範本（後端 API 網址與 Mapbox Token）
    ├── README.md                           # 前端專案開發說明文件
    ├── next.config.mjs                     # Next.js 框架設定檔
    ├── package.json                        # 專案相依套件與啟動腳本定義
    ├── postcss.config.mjs                  # PostCSS 設定檔
    ├── tailwind.config.ts                  # Tailwind CSS 樣式設定檔
    ├── tsconfig.json                       # TypeScript 編譯設定檔
    └── src/
        ├── app/
        │   ├── globals.css                 # 全域樣式與 Tailwind 導入
        │   ├── layout.tsx                  # 全站版面配置與 Metadata
        │   └── page.tsx                    # 三欄式 GIS 風險儀表板主頁面
        ├── components/
        │   ├── ErrorBoundary.tsx           # GIS 地圖畫布錯誤邊界容錯元件
        │   ├── InvestmentMemoModal.tsx     # 投資備忘錄附錄預覽與報告匯出視窗
        │   └── RiskMapCanvas.tsx           # Mapbox GL JS + Deck.gl 空間圖層畫布
        ├── lib/
        │   ├── api.ts                      # FastAPI 串接封裝（health / analyze / export）
        │   └── mockData.ts                 # 內建 5 筆加州商業不動產測試資料集
        └── types/
            └── propshield.ts               # 嚴格對應藍圖 schema.json 的 TypeScript 型別定義
```

---

## 三、 本地安裝與啟動操作步驟

### 步驟 1：放置與解壓縮檔案
1. 下載 `propshield-frontend.zip`。
2. 將壓縮檔移動並解壓縮至 `~/Desktop/climate/`，確認產生 `~/Desktop/climate/frontend/` 資料夾。

### 步驟 2：安裝相依套件
開啟終端機（Terminal），切換至前端目錄並安裝套件：

```bash
cd ~/Desktop/climate/frontend
npm install
```

### 步驟 3：建立環境變數檔
複製範例設定檔以建立本地 `.env.local`：

```bash
cp .env.local.example .env.local
```

開啟 `.env.local` 並依需求填入設定（皆為選填，未填寫仍可進入 Demo 模式運行）：

```env
# GPT 負責的 FastAPI 後端服務位址（預設本機 8000 port）
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000

# Mapbox 公開存取金鑰（填入後將啟用實景地圖與 3D 建築；未填則自動切換離線戰術預覽）
NEXT_PUBLIC_MAPBOX_TOKEN=pk.your_mapbox_public_token_here
```

### 步驟 4：啟動開發伺服器
執行以下指令啟動前端工作台：

```bash
npm run dev
```

啟動成功後，請用瀏覽器開啟：`http://localhost:3000`。

---

## 四、 4-Agent 跨模組對接檢查表

> **權限備註**：由於目前執行環境無法直接讀取您本機 `~/Desktop/climate` 資料夾中其他 Agent 的產出，前端已嚴格按照原始藍圖的 `schema.json` 實作。若其他 Agent 有調整欄位名稱或 API 路徑，請參考以下對接點進行確認：

| 對接 Agent | 對應介面 / 欄位 | 前端實作檔案 | 對接確認事項 |
| :--- | :--- | :--- | :--- |
| **Muse** (空間管線) | `spatial_metrics` (`fema_flood_zone`, `pluvial_ponding_index`, `wildfire_hazard_class`, `nearest_neighbor_ft`, `fema_nri_percentile`) | `src/types/propshield.ts`<br>`src/components/RiskMapCanvas.tsx` | 確認空間指標鍵名與單位（英尺 `ft`、0–100 指數）一致。 |
| **Claude** (評分引擎) | `risk_scores` (`LOW` / `ELEVATED` / `HIGH`) 與 `capex_mitigation_actions` | `src/app/page.tsx`<br>`src/components/InvestmentMemoModal.tsx` | 確認阻力等級字串為全大寫，且 CapEx 預算欄位為純數值 `estimated_capex_usd`。 |
| **GPT** (FastAPI 後端) | `GET /health`<br>`POST /api/analyze-portfolio`<br>`POST /api/export-dd-report` | `src/lib/api.ts` | 1. 確認 FastAPI 已開啟 CORS 允許 `http://localhost:3000`。<br>2. 確認批量上傳接收的 form-data 欄位名稱與回傳 JSON 結構符合契約。 |