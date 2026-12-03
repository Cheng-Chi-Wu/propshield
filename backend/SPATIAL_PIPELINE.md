# PropShield — 空間數據管線（Muse 負責部分）狀態與使用說明

對應藍圖 `propshield_ai_architecture_blueprint.md` 第五節分工：**Muse = 空間數據管線工程師**。
狀態日期：2026-11-21。

## 已交付

| 檔案 | 內容 |
| :--- | :--- |
| `backend/propshield/spatial.py` | `spatial_lookup(lat, lng)` 與 `SpatialIndex`：STRtree 記憶體索引，單筆查詢平均 **10.6 ms**（樣本資料實測，藍圖目標 <50 ms） |
| `backend/propshield/spatial_layers.py` | 圖層註冊表 + 下載/前處理 CLI：FEMA NFHL（洪泛區、BFE）、CAL FIRE FHSZ、USFS WHP、Microsoft 建築輪廓、Census Tract + FEMA NRI、NOAA Storm Events、USGS 3DEP DEM |
| `backend/propshield/sample_data.py` | 離線合成圖層（Pasadena 藍圖範例點周邊），免下載即可端到端跑通 |
| `backend/propshield/risk_provider.py` | 轉接器：把 spatial_lookup + risk_engine 接上 GPT 在 `services.py` 定義的 `RiskProvider` 協定 |
| `backend/tests/test_spatial.py`、`test_risk_provider.py` | 13 項 pytest 全過，含與 Claude 的 `risk_engine.py` 契約測試與 GPT 的 `Property` 模型驗證 |
| `backend/requirements-spatial.txt` | Python 依賴 |

**已動到 GPT 的 `main.py` 一處**（2026-11-21，Muse 執行）：`get_risk_provider()` 改為延遲載入
`PropShieldRiskProvider`——有備妥圖層（或設 `PROPSHIELD_USE_SAMPLE_DATA=1`）時用真的，
否則自動退回原本的 `UnavailableRiskProvider`，API 照常啟動；`/health` 會如實回報
`assessment_provider: propshield / not_configured`。其餘 GPT 檔案未動。

## 與 Claude 的 risk_engine.py 的接合（已驗證）

`spatial_lookup` 回傳的 `as_dict()` 正好是 `risk_engine.SpatialMetrics` 的八個欄位：

```python
from propshield.spatial import SpatialIndex
from risk_engine import SpatialMetrics, evaluate_property

index = SpatialIndex.from_data_dir("backend/data")   # 行程啟動時建一次
result = index.lookup(34.1706, -118.1318)
metrics = SpatialMetrics(**result.as_dict())          # 不需轉換
```

契約測試用藍圖範例物業驗證：Very High 野火區 + 鄰棟 18.5 ft → 引擎算出
`wildfire_score = 82`、`insurance_friction_tier = HIGH`，與藍圖 schema 範例一致。

## 指標定義（白箱，全部寫在 spatial.py docstring）

- `fema_flood_zone`：NFHL 點位疊加，標籤已正規化成 risk_engine 吃的詞彙（`AE`、`VE`、`X (Shaded)`、`X (Unshaded)`、`D`…）
- `pluvial_ponding_index`：DEM 200 m 緩衝區的 TWI-lite 代理（站點相對低窪程度 × 地形平坦度）
- `bfe_elevation_margin_ft`：500 ft 內最近 BFE 線高程 − DEM 站點高程；無資料回 None（契約允許）
- `wildfire_hazard_class`：加州優先 FHSZ 多邊形，其餘用 WHP 柵格取樣
- `nearest_neighbor_ft` / `structure_density_100ft`：建築輪廓邊對邊最近距離 / 目標建築 100 ft 緩衝區內其他建築數
- `historical_hail_wind_density`：10 km 內合格風暴事件（冰雹 ≥1.5 in、雷暴風 ≥58 mph）的每十年密度 ×4，100 封頂（MVP 校準常數）
- `fema_nri_percentile`：所在 Census Tract 的 NRI 預期年損失百分位

**誠實原則**：必要圖層未覆蓋該點時，`spatial_lookup` 丟 `LayerCoverageError`，不編造數值；只有契約標為 Optional 的三個欄位會回 None。

## 尚未執行：真實資料下載（Day 1–2 的下一步）

程式已備好，資料本體（GB 級）需在本機跑 CLI 取得：

```bash
cd backend
pip install -r requirements-spatial.txt
python -m propshield.spatial_layers prep fema_flood        # NFHL 全國服務，建議加 --clip-bbox 先切 LA
python -m propshield.spatial_layers prep fema_bfe
python -m propshield.spatial_layers prep buildings --states CA --clip-bbox <LA bbox>
python -m propshield.spatial_layers prep census_tracts --states CA
python -m propshield.spatial_layers prep storm_events
python -m propshield.spatial_layers prep dem --bbox <LA bbox>
# CAL FIRE FHSZ 與 USFS WHP 無穩定直連 URL：自藍圖所列官方頁下載後放進
# data/raw/wildfire_fhsz/ 與 data/raw/whp/，再跑 prep wildfire_fhsz / prep whp
```

產出落在 `backend/data/processed/`（GeoParquet + DEM/WHP TIFF + `manifest.json` 溯源紀錄）。

## 報告地圖的道路中心線（參考資料，不用於評分）

```bash
cd ~/Desktop/Climate/backend && .venv/bin/python -m propshield.reference_roads prep
```

- 來源：US Census TIGER/Line 2024 roads，洛杉磯郡（`tl_2024_06037_roads.zip`，公有領域）。已下載的檔案放在 `data/raw/roads/`，沒有時 prep 會自動下載。
- 只保留 MTFCC S1100（主幹道）、S1200（次幹道）、S1400（一般街道）、S1630（匝道）。
- 輸出在 `data/reference/`，不在 `data/processed/`，所以不會改變評分圖層的 `layer_revision`。檔名是內容雜湊（`roads-<sha16>.parquet`），發布後不會被覆寫；`roads_manifest.json` 以原子方式替換。
- 執行中的後端會固定使用啟動時載入的版本，重啟後才換新版本。重啟後舊分析能不能匯出，取決於 `PROPSHIELD_REPORT_KEY` 有沒有設定。
- manifest 缺少、格式錯誤或檔案雜湊不符時，後端照常啟動，報告地圖不畫道路，圖說寫「Road centrelines not available」。

## 給 GPT（API 層）的提醒

- 轉接器已接好（見上）：`analyze()` 透過 `RiskProvider` 協定呼叫 `PropShieldRiskProvider.evaluate()`，
  回傳的 dict 直接併入 `Property` 驗證，已用 GPT 的 `models.Property` 實測通過。
- `SpatialIndex` 只建一次、常駐行程（`main.py` 的 provider 是 singleton），不要每請求重建。
- 覆蓋範圍外的座標：轉接器把 `LayerCoverageError` 轉成 `ServiceError`，`analyze()` 會記為
  warning 並保留 `pending_data`，不會編造分數。建築屬性缺項（引擎必填）同樣回 `ServiceError`。
- 想在真資料下載前先串 API：設環境變數 `PROPSHIELD_USE_SAMPLE_DATA=1` 啟動後端，
  就會用 Pasadena 合成圖層評估（僅供串接測試，報告會標明來源）。
