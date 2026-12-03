# PLAN — PropShield AI `risk_engine.py`（Claude 角色：承保評分與法規引擎）

來源：`propshield_ai_architecture_blueprint.md` 第三、四、五節。Claude 的交付物只有 `risk_engine.py` 與 `test_risk_engine.py`；空間管線（Muse）、前端（Gemini）、API/報告（GPT，`backend/`）不在範圍內。

## Goal

純函式、確定性（無 LLM、無 I/O、無時鐘讀取）的評分引擎：吃 Muse `spatial_lookup()` 的 `spatial_metrics` + `building_attributes`，輸出 schema.json 中 `properties[]` 的 `risk_scores` 與 `capex_mitigation_actions`。

## Acceptance criteria

1. Pydantic v2 模型，`extra="forbid"`、`allow_inf_nan=False`；portfolio 輸出可 `model_dump_json()` → `model_validate_json()` 無損往返。
2. 三維分數、composite、tier、premium multiplier、CapEx 觸發全部依下列規則表計算，同輸入恆得同輸出。
3. **未知、含糊或不支援的**洪水區或野火等級標籤一律 raise `ValueError`，不猜測（承保場景寧可失敗也不低估）。具體接受清單見下。
4. `nearest_neighbor_ft` **必填欄位**（不可省略）；只有明確傳 `null` 才代表「搜尋完成且範圍內無鄰棟」。省略 → ValidationError。
5. `evaluated_at` 由呼叫端傳入，引擎不讀時鐘；以 `utcoffset()` 判斷：aware datetime 一律轉成 UTC 存入報告（保留同一瞬間、讓 JSON 往返無損），naive（含 tzinfo 回傳 None）原樣保留、不套本機時區；無法表示的 UTC 瞬間拋 `RiskInputError`。
6. `python3 -m unittest -v test_risk_engine` 全數通過（環境無 pytest；unittest 寫法 pytest 也能跑）。

## Input contract（交給 Muse 的介面要求）

`SpatialMetrics`（所有 float 必須有限值）：
- `fema_flood_zone: str` — 只接受下表標籤（大小寫不敏感、前後空白忽略、括號內空白正規化）
- `pluvial_ponding_index: float 0–100`
- `wildfire_hazard_class: str` — 只接受下表標籤
- `nearest_neighbor_ft: float ≥ 0 | null`（必填，見 AC4）
- `historical_hail_wind_density: float 0–100`（**必填**，Muse 正規化成 0–100 指數；不 fallback 到 NRI，NRI 是全災害 EAL，會灌水）
- `fema_nri_percentile: float 0–100`（攜帶給報告，不參與評分）
- 選填攜帶欄位：`bfe_elevation_margin_ft`（有限值，−1000…1000）、`structure_density_100ft`（≥0，有限值），不參與評分

`BuildingAttributes` 上限（讓 CapEx 計算永遠可表示）：`year_built` 1700–2100（與 backend `Building` 下限一致）、`stories` 1–200、`total_sqft` 0 < x ≤ 20,000,000、`replacement_cost_usd` 0 < x ≤ 1e11（與 backend `Building` 的 gt=0 一致）。全部必填。

**例外約定**：引擎對所有「預期內的輸入拒絕」（Pydantic `ValidationError`、未知/含糊標籤、超界值）只拋 `ValueError` 子類：模型輸入錯誤拋 `pydantic.ValidationError`，標籤錯誤（在評分時）拋 `RiskInputError(ValueError)`。其他例外視為程式錯誤，不應被吞掉。

### Accepted flood zone labels

| 標籤 | points | SFHA |
|---|---|---|
| `V`, `VE`, `V1`–`V30` | 100 | V |
| `A`, `AE`, `AH`, `AO`, `AR`, `A99`, `A1`–`A30` | 90 | A |
| `X (Shaded)`, `X500`, `B` | 40 | — |
| `D` | 35 | — |
| `X (Unshaded)`, `C` | 10 | — |

裸 `X`、`A31`、`V0`、`AE (foo)` 等任何不在表中的字串 → ValueError。Muse 必須依 NFHL `ZONE_SUBTY`（`0.2 PCT ANNUAL CHANCE FLOOD HAZARD` → Shaded）區分 X 的兩種。

### Accepted wildfire class labels

先去掉結尾的 ` (FHSZ)` 或 ` (WHP)` 來源標註，剩餘字串**完全比對**（不是前綴比對）：
`Very High` 100、`High` 75、`Moderate` 45、`Low` 20、`Very Low` 5、`Outside FHSZ` 20（2026-11-22 整合時新增：位於已查詢的 FHSZ 範圍內但不在任何 Moderate+ 分區；未分區 ≠ 不可燃，故比照 Low 而非 0）、`Non-burnable` 0、`Water` 0。其他（如 `Low confidence`、`None`、空字串）→ ValueError。

## Scoring rules

所有分數以 half-up 四捨五入後夾在 0–100 取整數。**精度**：加權計算用 `fractions.Fraction` 精確有理數運算（每個 float 輸入以 `Fraction(repr(x))` 轉換，即其最短十進位表示；權重寫成 `Fraction(3, 5)` 等），half-up 取整為 `floor(x + 1/2)`。不使用 `decimal`，因此不受呼叫端 decimal context（精度、捨入模式）影響，也避免二進位浮點把 44.4999… 算成 44.5。

**flood_score = 0.6 × zone_points + 0.4 × pluvial_ponding_index**，再套 SFHA 法規下限：V 類 ≥ 85、A 類 ≥ 75（聯邦監管放款人在 SFHA 內強制要求洪水險 → 必為 HIGH）。這實現 blueprint「Zone AE/VE → HIGH」；純加權做不到（AE + ponding 0 只有 54）。

**wildfire_score = 0.6 × hazard_points + 0.4 × spacing_penalty**
- spacing_penalty：鄰棟 ≥ 30 ft 或 null → 0；15–<30 ft → 55；< 15 ft → 100
- 延燒懲罰只在 hazard ≥ Moderate (45) 時套用
- 驗算：Very High + 18.5 ft → 60 + 22 = **82**（與 blueprint 範例一致）；Very High + < 15 ft → 100

**wind_hail_score = 0.5 × historical_hail_wind_density + 0.5 × age_points**
- age_points 依 year_built 的規範年代（純函式）：≥2010: 10；2000–2009: 20（IBC 2000）；1990–1999: 35；1980–1989: 50；<1980: 60
- 上限 60：屋齡單獨不能把建築推出 LOW。<1980 建物在 density ≥ **29** 時進 ELEVATED（29 → 44.5 → half-up 45），此門檻由測試釘住。

**composite_risk_score = 0.6 × max(三項) + 0.4 × mean(三項)**（blueprint 未定義；blueprint 原範例 24/82/31 → 67.47 → 67；範例寫 68，差 1 分，屬示意數字）

**insurance_friction_tier**：max ≥ 75 → HIGH；max ≥ 45 → ELEVATED；否則 LOW（與 `backend/propshield/models.py` 的 `Scores.check_tier` 一致）

**estimated_premium_multiplier**：LOW `"1.0x - 1.2x (Standard Market)"`；ELEVATED `"1.5x - 2.5x (Standard Market, Higher Deductible)"`；HIGH `"2.2x - 3.0x (E&S / FAIR Plan Likely)"`

## CapEx mitigation triggers（該危害分數 ≥ 50 觸發）

成本為規劃級估算，footprint = total_sqft / stories，perimeter 以正方形估算，金額 half-up 取整到 $500。線性成本式（FL-02、FL-03、WF-01、WF-02）以 `Fraction(repr(x))` 精確計算到取整；FL-01 含平方根，以 float 計算。

| code | 觸發 | 動作 | 成本式 | 模型降分 (credit) |
|---|---|---|---|---|
| FL-01 | flood ≥ 50 | 可拆式防洪閘門 | perimeter × 25% × $450/ft | 10 |
| FL-02 | flood ≥ 50 | 機電設備墊高至設計洪水高程以上 1 ft（有 `bfe_elevation_margin_ft` 時寫 BFE；無則寫明需先以 Elevation Certificate / 測量確立設計洪水高程） | $15k + $1.5/sf | 8 |
| FL-03 | flood ≥ 50 | 地下空間自動抽水泵 + 備援電池 + 逆止閥 | $6k + $0.2/footprint sf | 4 |
| WF-01 | wildfire ≥ 50 | 1/8 吋金屬網防火星通風口 + 0–5 ft 不可燃區 | $3k + $0.25/sf | 10 |
| WF-02 | wildfire ≥ 50 | Class A 防火屋頂 | footprint × 1.1 × $12/sf | 12 |

**單項情境投影**（每個 action 獨立計算，不疊加）：
- 投影後危害分數 = max(0, 該危害分數 − credit)，**flood 仍套 SFHA 下限**（zone 不因減災改變）。
- 用投影後危害分數 + 其他兩項原分數重算**整體 tier**。
- `underwriting_impact` 分兩段標示，例：
  `Modeled wildfire score 82 -> 72 (peril HIGH -> ELEVATED); overall tier stays HIGH.`（另一項 flood ≥ 75 時）
  受 SFHA 下限卡住時：`Modeled flood score 75 -> 75 (SFHA floor; zone unchanged); overall tier stays HIGH.`

**條件式附註**（不斷言折扣必然成立）：
- SFHA flood actions：`If the loan carries a mandatory flood insurance requirement, mitigation does not remove it; verified floodproofing may reduce flood premium subject to insurer criteria.`
- 地址結尾為 `<州> <ZIP>`（大小寫不敏感；州位於開頭或前有空白/逗號；州與 ZIP 之間只能是空白）且州為 CA 的 wildfire actions：`May support a California Safer from Wildfires discount once work is completed, verified, and the insurer's program applies.`

## Data contract revision（與 blueprint §IV 範例的差異，需通知 GPT/Gemini/Muse）

- `spatial_metrics` 新增必填 `historical_hail_wind_density`（blueprint §II 已定義此指標，§IV 範例漏列），以及必填可為 null 的 `nearest_neighbor_ft`。
- 報告輸出的 `spatial_metrics` 會包含這些欄位與選填欄位（值可為 null）。GPT 的 `backend/propshield/models.py` 將 `spatial_metrics` 定義為 `Dict[str, Any]`，可直接接收。
- 不拆成兩個 input/output 模型：兩者欄位相同，拆開只會產生漂移；改以測試釘住輸出形狀（見 Verification）。
- blueprint §IV 範例原樣**會**被拒（缺 `historical_hail_wind_density`）——這是刻意的，測試會釘住此行為。

## Integration handoff to GPT（backend RiskProvider adapter，非 Claude 交付物）

`PortfolioReport` / `PropertyAssessment` 是**引擎專用結果**，不是可直接 POST 給 `/api/export-dd-report` 的 payload。GPT 的 adapter 負責：
1. **地址傳遞**：目前 `RiskProvider.evaluate(coordinates, building)` 拿不到地址，CA 附註無法產生。需改介面傳入 property 的 `address`（或已驗證的 state），再組 `PropertyInput` 呼叫 `evaluate_property()`。
2. **status 映射**：成功評分的 property 設 `status='evaluated'`，把 `risk_scores`、`capex_mitigation_actions`、`spatial_metrics` 放入 backend `Property`。
3. **逐筆錯誤隔離**：只在兩個窄範圍內 catch——建構 `PropertyInput`（及子模型）時的 `pydantic.ValidationError`、呼叫 `evaluate_property()` 時的 `risk_engine.RiskInputError`——轉成該筆的 `ServiceError`（property 保持未評分並帶 warning）。結果映射與 backend 輸出驗證放在 catch 之外，其他例外（含內部 `ValueError`）照拋；避免單筆壞資料經 `asyncio.gather()` 讓整批上傳失敗。backend `Building` 的 None 欄位同樣轉 `ServiceError`。
4. **provenance 合併**：provider 回傳的 provenance（圖層來源、`risk_engine` 版本）與 backend 既有的 geocoding provenance **合併**，不覆蓋；尤其保留「使用者自填座標未驗證」的揭露。
5. backend 測試（GPT）：混合批次（一筆有效、一筆標籤被拒）、被拒標籤 vs 非預期 `ValueError` 的區分、匯出報告同時保留 geocoding 與 provider provenance。

Claude 端提供的驗證：測試中以最小映射（加 `status='evaluated'`）把引擎輸出轉成 backend `Property`/`Portfolio` 並 `model_validate()`；backend 不存在時 skip。

## Public API

```python
compute_risk_scores(m: SpatialMetrics, b: BuildingAttributes) -> RiskScores
mitigation_actions(m, b, scores, address) -> list[CapexMitigationAction]
evaluate_property(p: PropertyInput) -> PropertyAssessment
evaluate_portfolio(portfolio_name: str, properties: list[PropertyInput], evaluated_at: datetime) -> PortfolioReport
# 可單測：score_flood / score_wildfire / score_wind_hail / composite_score / friction_tier / parse_flood_zone / parse_wildfire_class
```

## Deviations from the blueprint example numbers（刻意、已知）

- 範例 flood_score 24：依上表 X (Unshaded) + ponding 28.4 = 17。
- 範例 wind_hail 31 對 1974 建物：需 storm density = 2（0.5×2 + 30 = 31）。
- 因此端到端 fixture（density 2）為 17 / 82 / 31 → composite **67**（66.53 → half-up 67）、tier HIGH。

## Non-goals

空間查詢、地理編碼、API、報告排版、前端、精算級保費預測、真實承包商報價、GPT 的 RiskProvider adapter（由 GPT 接）。

## Risks

- 權重與成本係數是無實證校準的工程假設，需在 Day 5–7 用真實物業 / 經紀人回饋校準。
- Muse 尚未交付 `spatial_lookup()`，目前只能用手寫樣本驗證；整合時需用 Muse 真實輸出重跑。

## Verification

```bash
python3 -m unittest -v test_risk_engine
```
預期全數 OK。測試涵蓋：
- 接受清單中每個 zone/class 標籤；被拒樣本：裸 `X`、`A31`、`V0`、`Low confidence`、`""`
- 省略 `nearest_neighbor_ft` → ValidationError；明確 null → 無懲罰
- SFHA 下限（AE+0 → 75、VE+0 → 85、AE+100 → 94）
- 間距懲罰邊界 14.9/15/29.9/30、低危害區不套懲罰
- 屋齡年代邊界、<1980 density 28 → LOW / 28.999999999999996 → LOW / 29 → ELEVATED；在呼叫端 `decimal.getcontext()` 設為 prec=3、ROUND_HALF_EVEN 的 `localcontext` 內重跑同一 boundary fixture，分數與 tier 完全相同
- tier 邊界 44/45/74/75、composite（24/82/31 → 67、17/82/31 → 67）
- CapEx：49 不觸發 / 50 觸發；FL-02 在無 BFE（`X (Shaded)` + ponding 100 → 64）時使用「先確立設計洪水高程」措辭；SFHA 下限使投影卡在 75；wildfire 降級但整體 tier 因 flood 仍 HIGH 的訊息；CA 附註有無；SFHA 附註
- 非有限值（inf/nan）與超界尺寸被拒；最大合法尺寸觸發 CapEx 不溢位
- 端到端 fixture（17/82/31/67/HIGH/含 WF-01、WF-02）；blueprint §IV 原範例被拒
- 輸出形狀：`PropertyAssessment.model_dump()` 的頂層鍵與 `risk_scores`/`capex_mitigation_actions[]` 鍵集合符合 blueprint §IV；JSON 往返相等；同輸入兩次結果相等
- 完整映射後（含 mitigation actions、`status='evaluated'`）的 property 與 portfolio 能通過 backend `Property` / `Portfolio.model_validate()`（backend 存在則跑，否則 skip）
- 標籤錯誤拋 `RiskInputError`；模型輸入錯誤（超界、inf、缺欄位、`year_built=1699`）拋 `ValidationError`
