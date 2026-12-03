# 報告地圖是否需要加入本地道路圖層：技術與產品評估

- **評估日期**：2026-12-02
- **相關檔案**：[`backend/propshield/report_map.py`](./backend/propshield/report_map.py)、[`backend/propshield/spatial.py`](./backend/propshield/spatial.py)、[`backend/data/processed/manifest.json`](./backend/data/processed/manifest.json)、[`08-report-map-exhibit-page.png`](./demo/screenshots/08-report-map-exhibit-page.png)

---

## 一、結論先行

1. **現階段需不需要加？**  
   **不是必要（Nice-to-have，非優先事項）。** 如果目前定位是內部初篩、產品展示或架構驗證，現有的雙尺度地圖（`08-report-map-exhibit-page.png`）已經完整達成「佐證承保評分」的目的，**不需要現在就加**；只有當這份 PDF 報告要正式交給**不開網頁、只看紙本／PDF 的外部貸款委員會、承保商或投資人**時，才需要補上街道作為空間對照。
2. **如果要加，要不要完全照「Geofabrik OSM 畫道路線＋主要路名」這個方式做？**  
   **原則方向正確，但實作細節不建議照單全收。** 原提案對「不抓線上圖磚」的三個理由完全成立；但若真的要實作，有三個工程陷阱（PIL 畫路名排版、`3.0 GB` 記憶體峰值、`layer_revision` 誤殺舊報告）需要先避開，而且美國本地用 **US Census TIGER/Line** 或 **OSM 只畫淡色路網不強求文字標籤** 會比一次做完整「路名＋OSM 全加州檔」划算得多。

---

## 二、對「不抓線上底圖」三個理由的判斷

原說明中放棄抓取 Esri / OSM 線上圖磚的三個理由**全部成立且判斷非常正確**：

1. **條款與穩定性**：OpenStreetMap 官方圖磚服務條款明確禁止伺服器大量抓取與轉散佈；Esri 底圖同樣不適合在無企業授權下隨每份 PDF 匯出大量擷取。單次匯出最多 100 張圖，仰賴線上圖磚不僅違反規範，也容易被限流。
2. **版本稽核一致性**：[`report_map.py`](./backend/propshield/report_map.py#L450-L453) 目前以 `p.provenance.get('layer_revision') != index.revision` 確保報告附圖與評分當下使用的是同一份資料；線上底圖隨時靜默更新，無法被簽章鎖定。
3. **離線零依賴與效能**：目前本機純以 `Shapely` + `PIL` 繪圖，100 張地圖約 9 秒完成（兩份併發 100 張 PDF 約 15.3 秒）；若改為匯出時發數千次外部 HTTP 請求，只要外部服務變慢或斷線，報告匯出就會一起失敗。

---

## 三、到底「需不需要」在 PDF 地圖上看到街道？

### 什麼情況下「不需要」（現在可以先不做）
- **核心使用場景已滿足**：PropShield 的主要工作台是互動網頁（[`03b-zoomed-to-property-zh.png`](./demo/screenshots/03b-zoomed-to-property-zh.png) 中 Esri 街道底圖與路名如 `EMBURY ST` 已經非常清楚），分析師平時看網頁即可對照街口。
- **PDF 附圖的本質是「評分證據」而非導航地圖**：目前 `08-report-map-exhibit-page.png` 左圖（`Site, 300 m across`）顯示建物輪廓、100 英尺緩衝圈與最近鄰棟距離線（`29.5 ft`），右圖（`Surroundings, 4 km across`）顯示災害分區範圍，其實從灰色鄰棟排列已經能隱約看出街廓方向，**不加路網完全不影響承保分數的可信度與查核性**。

### 什麼情況下「需要」（何時值得做）
- **要驗證 Census 地理編碼是否「插錯條街」時**：本系統使用美國 Census 地址範圍內插座標，偶爾會落在錯誤一側或鄰近街區。目前沒有道路線時，只看建物輪廓較難一眼判斷紅點是「落在路中央」還是「落在正確建物門前」。
- **PDF 會被獨立轉寄給不登入系統的決策者**：對投資委員會（IC）或保險經紀人而言，沒有街道線和主要路名（例如知道就在 `Sunset Blvd` 旁），單看色塊與方框確實比較像技術診斷圖，不像正式盡職調查附錄的地理圖面。

---

## 四、如果決定要做：原提案（Geofabrik OSM + 路名）的工程風險與更佳做法

原提案提到「工作量大約是一個圖層的下載與前處理、繪圖和圖說修改，再加上測試」，實際對照現有程式碼後，有**四個容易被低估的成本與地雷**需要納入考量：

### 1. 用 `PIL.ImageDraw` 畫「主要路名」比畫「道路線」難得多
- 目前 [`report_map.py`](./backend/propshield/report_map.py#L64-L68) 是直接用 `Pillow` 的 `ImageDraw` 搭配 `Vera.ttf` / `VeraBd.ttf` 畫 PNG，沒有使用 Mapnik、QGIS 或任何向量地圖文字引擎。
- 畫線段（`LineString`）只需要幾十行程式碼；但**畫路名**在實務上會遇到：
  - OSM 道路每過一個路口就會被拆成一段段小 `LineString`，若不先依路名做 `linemerge`，同一條街會重複印出好幾次路名或被截斷。
  - `PIL` 原生只支援水平文字，斜向街道的文字角度旋轉、文字外框白底（halo）與**碰撞避讓**（避免路名壓到 `29.5 ft` 距離標籤、`BFE` 標註、物業紅點或另一條路名）都需要額外寫排版邏輯，否則很容易變成一團重疊字。
- 右側 `4 km` 小圖寬度僅 `548 px`（每像素約 `7.3 m`），若把一般住宅街道全畫上去會變成密密麻麻的灰線網，必須只畫高速公路／主要幹道（`motorway` / `trunk` / `primary`）。

### 2. 記憶體峰值與啟動時間（現已達 `3.0 GB`）
- 目前 [`backend/data/processed/`](./backend/data/processed) 光是 `buildings.parquet` 就佔 `258 MB`（約 318 萬筆），啟動載入與建置記憶體 `STRtree` 約需 **30–60 秒**，實測記憶體峰值已達 **3.0 GB**（見 [`PLAN-REVIEW-LOG.md`](./PLAN-REVIEW-LOG.md#L154)）。
- Geofabrik 的 `california-latest.osm.pbf` 超過 1 GB，全洛杉磯郡含大量服務巷道、人行道與車道；若把完整道路再做成常駐記憶體的 `SpatialIndex` 圖層，會進一步墊高啟動時間與 RAM 消耗（若同時開多 worker 或容器部署容易 OOM）。
- **解法**：道路圖層不參與即時評分，**不應常駐載入評分記憶體**，而是只在匯出繪圖時透過空間索引從磁碟讀取目標範圍（例如 GeoParquet bbox 讀取），或只預處理保留命名的車行道路（去掉 `footway` / `service` / `track`）。

### 3. `layer_revision` 不應把「視覺底圖」和「評分圖層」綁死
- [`report_map.py`](./backend/propshield/report_map.py#L450-L453) 目前只要 `p.provenance.get('layer_revision') != index.revision` 就會**拒絕畫整張地圖**。
- 如果把純粹拿來看的「道路圖層」也算進同一個 `index.revision`，未來只要調整道路過濾規則或更新道路檔，所有先前已評分但分數完全沒變的舊報告（例如 `demo/la_analysis.json`）都會因為版本不符而整張圖畫不出來。
- **建議設計**：即使加了道路圖層，也應保留「評分圖層雜湊（`scoring_revision`）」不變；底圖道路層可單獨標示版本於圖說中，不應因底圖微調而讓既有評分失去視覺化證據。

### 4. 授權與資料來源替代方案：**US Census TIGER/Line 道路圖層**
- 原提案選擇 OSM（ODbL 授權，需標註 `© OpenStreetMap contributors`），這在靜態產出圖片（Produced Work）上合規可行。
- 但考量本專案目前資料範圍僅限美國洛杉磯郡，且地址地理編碼本身就是用 **US Census**（`Public_AR_Current`），其實也可以優先考慮 **US Census TIGER/Line Roads（LA County `tl_YYYY_06037_roads`）**：
  - **美國聯邦政府公領域（Public Domain）**，完全沒有 ODbL 或商業轉散佈授權顧慮；
  - 只抓單一郡（Los Angeles County）的檔案極小，不需要下載整份全加州 OSM PBF 再裁切；
  - 道路幾何與路名直接和 Census 地理編碼器同源。
  - （註：若未來要擴展到美國以外地區，或需要更精細的城市小路，則 OSM 較通用。）

---

## 五、最終建議方案

| 階段 / 情境 | 建議做法 | 原因 |
| :--- | :--- | :--- |
| **現在（MVP / 驗證期）** | **先不加** | 網頁版已有完整街圖與路名；PDF 報告目前核心目標是「可稽核的承保空間證據」，不加路網不影響功能與正確性，可把開發重心留在高價值風險資料（例如 F02 火災範圍／WUI 補充）與介面易用性。 |
| **若要低成本改善 PDF 可讀性（推薦折衷方案）** | **只畫淡色道路中心線（不畫或極簡標註路名）** | 在左圖 `300 m` 與右圖 `4 km`（僅主幹道）鋪一層極淺灰/白底線（例如 TIGER/Line 或過濾後的 OSM 道路），**先不寫複雜的 `PIL` 沿線文字旋轉與碰撞避讓**。這樣工作量極小、無排版地雷，又能立刻看出建物是否臨路、Census 有無插錯街區。 |
| **正式對外商業交付版** | **完整道路線 + 主幹道路名** | 若確定要把 PDF 當作獨立交付物寄給外部機構，再實作「主幹道簡化標籤 + 碰撞檢查」，並將道路檔設計為「按需從磁碟讀取、不進評分 `layer_revision`」。 |
