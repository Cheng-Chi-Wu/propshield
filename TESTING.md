# PropShield AI 測試步驟（給測試用的 agent）

最後更新：2026-11-30。專案根目錄：`~/Desktop/Climate`。

這份文件讓你在本機把網站跑起來、看到實際操作的畫面，並逐項核對結果。請照順序做，每一步都附有預期結果。發現問題時，依最後一節的格式回報。

## 0. 系統在做什麼

使用者上傳一份商業不動產清單（CSV，每列一個地址）。系統依序做這些事：
1. 後端把地址轉成座標（呼叫美國 Census 地理編碼服務，需要網路）。
2. 用洛杉磯郡的真實圖層查詢空間資料：FEMA 洪水區、CAL FIRE 野火分區、建築輪廓、NOAA 風暴紀錄、FEMA NRI、USGS 高程。
3. 用 `risk_engine.py` 算出三種災害分數（洪水、野火、強風冰雹）和保險阻力等級（低、中、高），再加上減災工程建議。
4. 前端顯示地圖、總覽儀表板和評分卡，並可匯出 PDF 或 Word 格式的盡職調查附錄。

資料只涵蓋洛杉磯郡（經度 −118.95 到 −117.65、緯度 33.70 到 34.82，不含 Catalina 島）。範圍外的地址會顯示「待評估」，不會給分數。

## 1. 啟動

需要兩個終端機，各跑一個程式，不要關掉。

後端 API（port 8000，啟動時載入約 318 萬棟建築，要等 30 到 60 秒）：

```bash
cd ~/Desktop/Climate/backend && .venv/bin/uvicorn propshield.main:app --host 127.0.0.1 --port 8000
```

前端（port 3000）：

```bash
cd ~/Desktop/Climate/frontend && npm run dev -- --hostname 127.0.0.1 --port 3000
```

確認兩邊都起來了：

```bash
curl -s http://127.0.0.1:8000/health
```

預期回應是 `{"status":"ok","assessment_provider":"propshield"}`。如果是 `not_configured`，代表圖層沒載入，後面的評分都不會出來。

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000
```

預期回應是 `200`。

注意：如果 port 已經被占用，代表程式可能已經在跑了。先用上面兩個指令確認，不要直接結束別人的程式。

## 2. 看到網站畫面的三種方法

### 方法 A：截圖腳本（不用安裝任何東西，最推薦）

用本機的 Google Chrome（無頭模式）實際操作網站，並把每一步截成 PNG：

```bash
cd ~/Desktop/Climate && node demo/capture_screens.mjs --out /tmp/propshield_screens
```

截圖會存在 `--out` 指定的資料夾（上例是 `/tmp/propshield_screens`）。不加 `--out` 會寫到 `demo/screenshots/`，覆蓋專案裡的範例截圖，測試時請一定要加。截圖用看圖工具（例如 Read）打開即可。腳本會做這些步驟，任何一步沒有出現預期畫面就會印出 `FAILED` 並以代碼 1 結束：

| 檔案 | 畫面 |
| :--- | :--- |
| `01-home-demo-zh.png` | 首頁，內建示範資料，頂部有黃色橫幅說明地點資料是示意值 |
| `02-uploaded-portfolio-zh.png` | 上傳 `demo/la_portfolio.csv` 後的 10 筆結果，地圖縮放到這些地址 |
| `03-high-friction-selected-zh.png` | 選取一筆高阻力物業：評分卡、分數條、減災建議 |
| `03b-zoomed-to-property-zh.png` | 用鍵盤按地圖下方的「放大到街區尺度才看得到 100 英尺緩衝圈」提示後的建築尺度地圖 |
| `04-not-assessed-selected-zh.png` | 選取無法評估的物業：顯示原因，沒有分數 |
| `05-english.png` | 切換成英文後的同一份結果 |
| `06-dd-appendix-modal-en.png` | 盡職調查附錄預覽視窗，有 Export PDF、Export Word、列印按鈕 |
| `07-portfolio-report-header-en.png` | 頁首右側的「Portfolio report (N properties)」PDF / Word 按鈕 |
| `10-narrow-1024-en.png` | 1024×768 視窗，地圖圖層面板展開，不擋到縮放鈕和比例尺 |

腳本另外用真的鍵盤事件檢查（步驟 1b、3、7）：上傳區有焦點框、示範資料時整份報告按鈕停用且旁邊有說明文字、Enter 可以開關圖層面板、資本暴露條的區段聚焦時有提示且 Esc 可關掉、附錄視窗裡 Tab / Shift+Tab 不會跑出視窗且關掉後焦點回到開啟按鈕、緩衝圈提示按下後焦點移到「放大到選取的物業」按鈕、頁首 PDF 之後 Tab 到 Word。

其他參數：`--csv <檔案>` 換一份清單，`--out <資料夾>` 換輸出位置，`--chrome <路徑>` 指定 Chrome 位置。

### 方法 B：Claude Code 內建瀏覽器（可以互動）

用 `mcp__Claude_Browser__navigate` 開 `http://127.0.0.1:3000`。

檔案選擇視窗沒辦法用工具操作，所以要用 JavaScript 上傳。先產生上傳用的程式碼（會把 CSV 內容嵌進去）：

```bash
cd ~/Desktop/Climate && python3 -c "import json;print('const csv='+json.dumps(open('demo/la_portfolio.csv').read())+';const i=document.querySelector(\"input[type=file]\");const d=new DataTransfer();d.items.add(new File([csv],\"p.csv\",{type:\"text/csv\"}));i.files=d.files;i.dispatchEvent(new Event(\"change\",{bubbles:true}));\"uploaded\"')"
```

把印出來的整行貼進 `mcp__Claude_Browser__javascript_tool` 執行，等 5 到 10 秒，再用 `read_page` 或 `get_page_text` 讀畫面。

已知問題：內建瀏覽器的截圖有時抓不到地圖（WebGL canvas 是空白的），但地圖其實有畫出來。要看地圖請用方法 A。

### 方法 C：一般瀏覽器

直接在 Chrome 打開 `http://127.0.0.1:3000`，點「上傳物業清單」選 `demo/la_portfolio.csv`。畫面沒更新的話，按 `Cmd+Shift+R` 強制重新整理。

## 3. 測試案例

### T1 首頁（示範資料）
- 頂部有黃色橫幅：「目前顯示內建示範資料……」。
- 右上角顯示「已連線後端」、「EN」語言切換按鈕，以及「整份清單報告（N 筆）」和 PDF / Word 按鈕。右側評分卡的物業名稱下方有「預覽此物業附錄」按鈕。
- 總覽列有資本暴露條（每段一棟物業）和數字摘要：物業 5、高 2、中 2、低 1、待評估 0。
- 地圖有灰色底圖、紅色的 CAL FIRE 野火分區和 FEMA 洪水區圖層。
- 選取 Oakwood 24-Unit Apartments：綜合分數 67、高阻力；減災建議 WF-01、WF-02 的措施和承保影響在中文模式下全部是中文，沒有夾雜英文。
- 「預覽此物業附錄」按鈕可以點開預覽，但視窗裡的「匯出 PDF」「匯出 Word」是停用的，並顯示「示範資料不能下載 PDF 或 Word」；預覽內容最上方有一段「示範資料：地點資料是示意值……」的說明，列印出來也看得到。「列印或另存 PDF」仍可用。示範資料沒有伺服器簽章，系統刻意不讓它匯出。

### T2 上傳洛杉磯郡清單
上傳 `demo/la_portfolio.csv`。預期結果：
- 黃色橫幅消失，列表顯示「10 筆中顯示 10 筆」。
- 總覽數字：物業 10、高 3、中 0、低 6、待評估 1。
- 每筆的結果大致如下（分數取決於 Census 地理編碼，誤差 ±2 分屬正常；等級不應改變）：

| ID | 地點 | 洪水 | 野火 | 風雹 | 綜合 | 阻力 |
| :--- | :--- | --: | --: | --: | --: | :--- |
| LA-001 | 市中心 | 17 | 12 | 33 | 28 | 低 |
| LA-002 | 3500 Wilshire | — | — | — | — | 待評估（Census 查無唯一結果） |
| LA-003 | Pacific Palisades | 18 | 82 | 30 | 67 | 高 |
| LA-004 | Malibu | 17 | 100 | 30 | 80 | 高 |
| LA-005 | Marina del Rey | 12 | 12 | 32 | 27 | 低 |
| LA-006 | Long Beach | 21 | 12 | 18 | 19 | 低 |
| LA-007 | Santa Clarita | 22 | 12 | 18 | 20 | 低 |
| LA-008 | 伊頓峽谷 | 14 | 100 | 30 | 79 | 高 |
| LA-009 | Lancaster | 24 | 12 | 13 | 21 | 低 |
| LA-010 | Compton | 43 | 12 | 31 | 37 | 低 |

完整的後端回應存在 `demo/la_analysis.json`，可以拿來比對。

### T3 選取高阻力物業
點 LA-003 或 LA-004：
- 右側評分卡顯示「高阻力」、預估保費倍數、重置成本。
- 三條分數條上有 45 和 75 分的門檻刻度。
- 「減災改造建議」列出 WF-01、WF-02，各有成本和承保影響說明。
- 地圖上選取的點有黑圈。全郡縮放時地圖下方會出現「放大到街區尺度才看得到 100 英尺緩衝圈」，按它或縮放鈕下方的定位按鈕（放大到選取的物業），地圖會放大到建築尺度，這時看得到橘色虛線的 100 英尺緩衝圈。圖層面板可以收起，視窗較窄（地圖寬度小於 560 px）時預設收起。

### T4 選取無法評估的物業
點 LA-002：
- 評分卡顯示「尚未評估」和原因，不顯示任何分數。
- 「預覽此物業附錄」按鈕變成不能點。
- 頁面不能當掉或出現「Render error」。

### T5 語言切換
- 按右上角「EN」，介面改成英文，按鈕變成「中文」。
- 減災建議和承保影響也要一起變成英文。
- 重新整理頁面，語言應該維持上次的選擇。

### T6 地圖圖層
- 左上角的「地圖圖層」面板可以分別關掉 FEMA 洪水區、CAL FIRE 野火分區、100 英尺緩衝。
- 點地圖上的物業點，列表和評分卡會跟著選到該筆。
- 點總覽資本暴露條的任一段，也會選到該筆。
- 「放大到選取的物業」在選到「尚未評估」且沒有座標的物業時是停用的。

### T7 匯出報告
選一筆已評估的物業，打開「預覽此物業附錄」：
- 附錄預覽視窗只處理選取的那一筆：按鈕旁寫「下載的檔案只包含這一筆物業」，列印按鈕叫「列印此預覽」。視窗開著時 Tab 只在視窗內移動，按 Esc 關掉後焦點回到「預覽此物業附錄」按鈕。
- 整份清單：頁首右側有「整份清單報告（N 筆）」和 PDF / Word 兩個按鈕（有待評估物業時會寫「含 M 筆尚未評估」）。不論目前選到哪一筆、就算全部都待評估，都可以下載。示範資料時按鈕停用，旁邊寫「上傳 CSV 後才能下載報告」。下載失敗時，錯誤訊息出現在頁首下方的紅色橫幅。
- 下載整份報告：檔名是 `PropShield_DD_portfolio_…`，第一頁有「Summary of properties in this export」（各等級數量、重置成本、減災預算合計；金額有缺的會寫「sum of known amounts; X of N … have one」或「unavailable」，不會當成 0），和每筆一列的總表，待評估的列寫 `NOT ASSESSED`；之後每筆物業從新的一頁開始。
- 按「匯出 PDF」和「匯出 Word」，兩者的後端請求都應回 HTTP 200，瀏覽器會下載檔案。
- 用 `read_network_requests`（篩選 `export-dd-report`）確認狀態碼。
- 報告每筆物業有一行「Assessment issued at: …（server-signed）」。
- 報告裡的 Metric 數值最多兩位小數（例如 `nearest_neighbor_ft: 25.26`），不會出現一長串小數。
- 每筆已評估物業有「Map exhibit」：左邊是建物尺度（深色是評估的建物、橘色虛線是 100 英尺緩衝、紅線和數字是最近鄰棟距離），右邊是周邊 4 公里的洪水區和野火分區。圖上的最近鄰棟距離要和報告裡的 `nearest_neighbor_ft` 一致。白色線是道路中心線（Census TIGER/Line 2024，洛杉磯郡，只有線沒有路名），右圖的黑框是左圖範圍，物業位置是白底黑圈加黑點。地圖下方列出圖層來源和下載日期，道路另外寫 road revision，並註明只供參考、不用於評分。資料範圍外的區域會畫灰色斜線；北方箭頭標「Grid N」（UTM 格網北）。圖層檔案更新後，之前的分析結果匯出時地圖會寫「Not available: the map layers on this server differ…」，重新分析即可。
- 尚未評估的物業，Map exhibit 寫「Not available: the property was not assessed…」。
- 物業名稱是中文時（CSV 的 `property_name` 填中文），PDF 裡的中文要正常顯示，不能是空白方框。

### T8 後端重啟後匯出（預期會被拒絕）
這是刻意的安全設計：每筆評估結果都帶有伺服器簽章，後端重啟後會換一把新的金鑰。
1. 上傳 CSV。
2. 重啟後端（在後端終端機按 Ctrl+C 再重新啟動）。
3. 不重新上傳，直接按匯出。

預期結果：請求回 HTTP 403，畫面顯示「伺服器無法確認這份結果（後端重新啟動過，或資料被修改）。請重新上傳 CSV 再匯出。」重新上傳之後就可以匯出。

如果想讓簽章在重啟後仍然有效，啟動後端前先設定環境變數 `PROPSHIELD_REPORT_KEY`。

道路圖層（`backend/data/reference/`）更新後要重啟後端才會用新版本。道路不算在評分圖層版本（layer revision）裡，所以更新道路不會讓舊的分析結果畫不出地圖；但重啟後舊結果能不能匯出，一樣取決於有沒有設定 `PROPSHIELD_REPORT_KEY`。

### T9 API 層級檢查（不需要瀏覽器）

先存一份正常的分析結果：

```bash
cd ~/Desktop/Climate && curl -s -F "file=@demo/real_portfolio.csv" http://127.0.0.1:8000/api/analyze-portfolio -o /tmp/ps_result.json
```

原樣匯出，預期回 `HTTP 200`：

```bash
curl -s -o /tmp/ps_report.pdf -w "HTTP %{http_code}\n" -H "content-type: application/json" --data-binary @/tmp/ps_result.json "http://127.0.0.1:8000/api/export-dd-report?format=pdf"
```

竄改分數後匯出，預期回 `HTTP 403`，訊息是 `Not issued by this server ...`：

```bash
python3 -c "import json;d=json.load(open('/tmp/ps_result.json'));p=[x for x in d['properties'] if x['risk_scores']][0];s=p['risk_scores'];s['wildfire_score']=10;s['composite_risk_score']=10;pk=max(s['flood_score'],s['wildfire_score'],s['wind_hail_score']);s['insurance_friction_tier']='HIGH' if pk>=75 else 'ELEVATED' if pk>=45 else 'LOW';json.dump(d,open('/tmp/ps_tampered.json','w'))" && curl -s -w "  HTTP %{http_code}\n" -H "content-type: application/json" --data-binary @/tmp/ps_tampered.json "http://127.0.0.1:8000/api/export-dd-report?format=pdf"
```

上傳超過大小上限的檔案，預期回 `HTTP 413`（上限約 2 MiB，後端在解析之前就會拒絕）：

```bash
head -c 3000000 /dev/zero | tr '\0' 'x' > /tmp/ps_big.csv && curl -s -w "  HTTP %{http_code}\n" -F "file=@/tmp/ps_big.csv" http://127.0.0.1:8000/api/analyze-portfolio
```

上傳沒有 address 欄位的 CSV，預期回 `HTTP 422`，訊息是 `CSV must contain an address column`：

```bash
printf 'foo\na\n' | curl -s -w "  HTTP %{http_code}\n" -F "file=@-;filename=x.csv" http://127.0.0.1:8000/api/analyze-portfolio
```

### T10 自動化測試

評分引擎，預期結果是 `Ran 46 tests ... OK`：

```bash
cd ~/Desktop/Climate && backend/.venv/bin/python -m unittest -q test_risk_engine
```

後端，預期結果是 `106 passed`（warning 可以忽略）：

```bash
cd ~/Desktop/Climate/backend && .venv/bin/python -m pytest -q
```

前端型別檢查，預期沒有任何輸出：

```bash
cd ~/Desktop/Climate/frontend && ./node_modules/.bin/tsc --noEmit
```

前端 lint（ESLint 8 + `next/core-web-vitals`，設定在 `frontend/.eslintrc.json`），預期結果是 `✔ No ESLint warnings or errors`：

```bash
cd ~/Desktop/Climate/frontend && npm run lint
```

注意：要用 `backend/.venv` 裡的 Python。系統 Python 沒有 pydantic，會出現 import 錯誤。

## 4. 已知限制（請不要當成新 bug 回報）

- **野火分數偏低**：2260 N Lake Ave, Altadena 位在 2025 年 1 月伊頓大火的燒毀範圍內，但因為不在 CAL FIRE 野火分區內，野火只有 12 分。模型目前沒有火災範圍和城市延燒資料。
- **建物屬性是假設的**：CSV 裡的年份、面積、重置成本都是測試用的假資料。分數權重和減災成本也還沒校準。
- **保費倍數不是報價**：只是依等級對照的示意範圍。
- **FEMA 洪水區邊界有簡化**：精度約 3 公尺。物業剛好在邊界 3 公尺內時，判斷可能會有誤差。
- **地理編碼要連網**：Census 服務查不到或沒有回應時，該筆物業會變成「待評估」並附上原因。
- **2026 年只有部分資料**：風暴密度把 2026 當成完整一年計算，分數會稍微偏低。
- **報告上的投資組合名稱沒有簽章**：每筆物業有伺服器簽章，但名稱是匯出時送來的，報告上標成「name as submitted」。
- **報告地圖只有道路線、沒有路名和地名**：道路來自 Census TIGER/Line 2024 洛杉磯郡檔案，只涵蓋洛杉磯郡，只畫主幹道、次幹道、一般街道和匝道；右側 4 公里圖只畫主幹道和次幹道。報告是英文版。
- **一次匯出最多畫 100 張地圖**：超過 100 筆已評估物業時，第 101 筆起寫「Not included…」，請分批匯出。
- **分析沒有逐筆進度**：沒附座標的地址要逐一查 Census，慢的時候 10 筆可能要好幾分鐘，畫面只顯示「評估中」。CSV 附上 lat/lng 會快很多。
- **尚未修的審查意見**：WHP 網格座標轉換（這個圖層目前沒有使用）、地址比對到建築的信心值、DEM 圖磚接縫、health 檢查不區分「已連線」和「可評分」。詳見 `PLAN-REVIEW-LOG.md` 最後一節。

## 5. 回報格式

每個問題請附上：
1. 測試案例編號（例如 T4）。
2. 重現步驟。
3. 預期結果和實際結果。
4. 證據：截圖路徑、指令和原始輸出，或瀏覽器 console 錯誤。
5. 嚴重程度：高（結果錯誤、當掉、安全問題）、中（誤導使用者）、低（外觀問題）。

不要修改程式碼或資料檔，只回報問題。
