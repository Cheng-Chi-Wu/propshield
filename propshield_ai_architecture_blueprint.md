# PropShield AI (CRE Climate & Insurance Underwriting Engine) — 產品架構與 4-Agent 開發藍圖

**版本：** V1.0 MVP Blueprint  
**建立日期：** 2026-11-21  
**產品定位：** 美國中小型商業不動產（Multifamily / Warehouse / Retail）與區域性銀行的平價版氣候物理風險與商業財產險承保預警引擎（Due Diligence Copilot）。  

---

## 一、 核心痛點與市場切入點

1. **真實金融痛點**：美國（特別是加州、佛州、德州）商業物業財產險保費近年暴漲 30%～100%。中小型商業地產投資人（購買 5～50 戶公寓大樓、小型倉庫、零售商場的投資團隊）與區域性銀行在成交盡職調查（Due Diligence）最後階段，常因物業位於洪泛區、地形低窪匯水區或高野火區而面臨保費翻倍或被拒保（被迫轉向高價 E&S 剩餘市場險或 FAIR Plan），導致整筆交易破局。
2. **價格真空帶**：機構級平台（Jupiter Intelligence、Moody's RMS、First Street Enterprise）年費動輒 $50,000～$200,000 美金，中小型投資人與商業房仲完全買不起；傳統 FEMA 地圖又過時且缺乏商業保險可保性轉譯。
3. **產品價值主張**：輸入單筆或批量物業地址清單，10 秒內輸出 **Flood、Wildfire、Severe Wind/Hail** 三大物理風險評分與 **「保險阻力預警（Insurance Friction Index）」**，並一鍵生成可直接放進投資備忘錄（Investment Memo）的專業 PDF/Word 盡職調查附錄。
4. **定價策略**：單次物業評估 $49 / 棟；SaaS 團隊訂閱制 $149～$499 / 月（支援批量投資組合篩選與白標報告匯出）。

---

## 二、 免費、權威空間數據管線（Data Sourcing）

所有底層空間圖層均採用美國聯邦與州政府免費開放數據，無版權侵權與高昂數據採購成本：

| 風險維度 | 資料來源 | 格式與處理方式（GeoPandas / Rasterio / PostGIS） | 核心工程指標 |
| :--- | :--- | :--- | :--- |
| **1. 洪水與內澇匯水風險 (Flood & Pluvial)** | • **FEMA NFHL** (National Flood Hazard Layer)<br>• **USGS 3DEP DEM** (10m/30m 數位高程)<br>• **NOAA Atlas 14** 降雨頻率 | 空間點位疊加（Point-in-Polygon）判斷 FEMA 洪泛區（Zone AE, VE, X）；利用 DEM 計算物業 200m 緩衝區內的相對高程差與匯水窪地指數（TWI）。 | `fema_flood_zone`<br>`bfe_elevation_margin_ft`<br>`pluvial_ponding_index` (0–100) |
| **2. 野火與鄰棟延燒風險 (Wildfire & WUI)** | • **CAL FIRE FHSZ** (加州野火危害分區)<br>• **USFS Wildfire Hazard Potential (WHP)**<br>• **Microsoft US Building Footprints** | 疊加野火危害等級；計算目標建築物輪廓與周邊最近 5 棟建築的距離（Structure-to-Structure Spacing）及 100ft 防火緩衝區建築密度。 | `wildfire_hazard_class`<br>`nearest_neighbor_ft`<br>`structure_density_100ft` |
| **3. 強風、冰雹與歷史災害基準 (Wind, Hail & Baseline)** | • **NOAA Storm Events Database** (近 20 年)<br>• **FEMA National Risk Index (NRI)** | 統計物業半徑 10km 內歷史冰雹（$\ge 1.5\text{ in}$）與強風（$\ge 58\text{ mph}$）事件密度；讀取所屬 Census Tract 的 NRI 預期年損失（EAL）百分位。 | `historical_hail_wind_density`<br>`fema_nri_percentile`<br>`building_age_vulnerability` |

---

## 三、 確定性承保評分與減災建議引擎（White-Box Risk Engine）

為建立銀行與投資人的信任，所有分數均由可解釋的確定性規則引擎（Deterministic Scoring Engine）計算，**不使用 LLM 編造風險分數**：

1. **三維物理風險評分（0–100 分）**：
   * `flood_score`：結合 FEMA 洪泛區權重（60%）+ 地形低窪內澇指數（40%）。
   * `wildfire_score`：結合 WHP/FHSZ 等級（60%）+ 鄰棟結構間距小於 30ft 的延燒懲罰項（40%）。
   * `wind_hail_score`：結合 NOAA 歷史風暴密度（50%）+ 屋齡（Year Built）折舊係數（50%）。
2. **保險阻力預警指數（`insurance_friction_tier`）**：
   * **`LOW`（Standard Market Eligible）**：三項風險皆 $< 45$ 分，一般商業財產險市場可正常承保。
   * **`ELEVATED`（1.5x–2.5x Premium Warning）**：任一項風險介於 $45$～$74$ 分，需預留額外保險營運支出（OpEx）緩衝並提高自負額（Deductible）。
   * **`HIGH`（E&S / FAIR Plan Refusal Risk）**：任一項風險 $\ge 75$ 分（如 Zone AE/VE 或 Very High FHSZ 且鄰棟間距 $< 15\text{ ft}$），極可能遭標準保險公司拒保，必須轉向高價剩餘市場（Excess & Surplus Lines）。
3. **CapEx 減災改造建議觸發器（Mitigation Action Items）**：
   * 若 `flood_score >= 50`：自動觸發建議安裝防洪閘門（Deployable Flood Barriers）、墊高機電設備（MEP Elevation）及增設地下室自動抽水泵，並估算可降低的保費阻力級距。
   * 若 `wildfire_score >= 50`：自動觸發 Class A 防火屋頂升級、屋簷通風口加裝 1/8 英吋防火星金屬網（Ember-Resistant Vents）及清除 0–5ft 易燃物（Zone 0 Defensible Space）。

---

## 四、 統一數據契約（`schema.json`）

所有前後端與 Agent 模組皆嚴格遵守以下 JSON 介面規範：

```json
{
  "request_metadata": {
    "portfolio_name": "SoCal Multifamily Acquisition Q4",
    "evaluated_at": "2026-11-21T23:40:00Z",
    "total_properties": 1
  },
  "properties": [
    {
      "property_id": "PROP-001",
      "property_name": "Oakwood 24-Unit Apartments",
      "address": "1420 N Altadena Dr, Pasadena, CA 91107",
      "coordinates": {
        "lat": 34.1706,
        "lng": -118.1318
      },
      "building_attributes": {
        "building_type": "Multifamily",
        "year_built": 1974,
        "stories": 2,
        "total_sqft": 21500,
        "replacement_cost_usd": 5375000
      },
      "spatial_metrics": {
        "fema_flood_zone": "X (Unshaded)",
        "pluvial_ponding_index": 28.4,
        "wildfire_hazard_class": "Very High (FHSZ)",
        "nearest_neighbor_ft": 18.5,
        "fema_nri_percentile": 84.2
      },
      "risk_scores": {
        "flood_score": 24,
        "wildfire_score": 82,
        "wind_hail_score": 31,
        "composite_risk_score": 68,
        "insurance_friction_tier": "HIGH",
        "estimated_premium_multiplier": "2.2x - 3.0x (E&S / FAIR Plan Likely)"
      },
      "capex_mitigation_actions": [
        {
          "code": "WF-01",
          "hazard": "Wildfire",
          "action": "Install 1/8-inch metal mesh ember-resistant attic/crawlspace vents and clear 0-5ft non-combustible zone.",
          "estimated_capex_usd": 8500,
          "underwriting_impact": "Qualifies for California Safer from Wildfires rating discount."
        }
      ]
    }
  ]
}
```

---

## 五、 4-Agent 並行開發分工架構

| Agent 角色 | 負責模組與技術棧 | 核心交付物（Deliverables） |
| :--- | :--- | :--- |
| **Muse** (空間數據管線工程師) | Python, GeoPandas, Shapely, Rasterio, DuckDB Spatial / PostGIS | 1. 建立加州/德州/佛州空間圖層索引管線。<br>2. 實作 `spatial_lookup(lat, lng)` 函式，確保單筆物業空間疊加與緩衝區計算在 50ms 內完成。 |
| **Claude** (承保評分與法規引擎) | Python, Pydantic (`risk_engine.py`, `test_risk_engine.py`) | 1. 實作純函式確定性評分引擎（計算三維分數與 Insurance Friction Tier）。<br>2. 撰寫 CapEx 減災建議觸發規則與完整單元測試。 |
| **Gemini** (總架構師 & 地理空間前端) | Next.js, Tailwind CSS, Mapbox GL JS / Deck.gl | 1. 打造深色模式商業地產風險工作台（Dark Mode GIS Workstation）。<br>2. 支援地圖切換 FEMA 洪水、野火分區與鄰棟建築輪廓圖層，並提供內建投資報告預覽視窗。 |
| **GPT** (後端 API & 報告生成器) | FastAPI, Census/Mapbox Geocoding API, `python-docx` / WeasyPrint | 1. 串接批量 CSV 上傳與地址地理編碼 API（`/api/analyze-portfolio`）。<br>2. 生成投資盡職調查氣候附錄報告（`/api/export-dd-report`），含風險評分卡、地圖截圖佔位與 CapEx 建議表。 |

---

## 六、 7 天 MVP 執行路線圖

* **Day 1–2**：Muse 完成加州（LA / Bay Area / San Diego）FEMA 洪水、CAL FIRE 野火與 Microsoft 建築輪廓資料前處理；Claude 完成 `risk_engine.py` 與單元測試。
* **Day 3–4**：GPT 完成 FastAPI 批量地址解析與 Word/PDF 盡職調查報告匯出；Gemini 完成前端三欄式 GIS 風險儀表板（左側批量上傳、中間互動風險地圖、右側承保評分卡）。
* **Day 5–7**：導入 5 筆真實加州多戶住宅（Multifamily）標的地址測試端到端流程，並向洛杉磯商業地產經紀人與小型投資團隊進行首輪訪談驗證。