# PropShield AI — GPT 後端交付

依 propshield_ai_architecture_blueprint.md 第五節 GPT 分工實作。此目錄包含 FastAPI、CSV 批量匯入、Census 地址解析、Word/PDF 匯出、資料契約與測試。原始藍圖未修改。

## 啟動

在此 backend 目錄執行（Python 3.9+）：

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn propshield.main:app --host 127.0.0.1 --port 8000
```

開啟 http://127.0.0.1:8000/docs 可操作 API。這是本機開發服務，未配置帳號、持久化儲存或正式部署。

```sh
curl -F 'file=@examples/portfolio.csv' -F 'portfolio_name=SoCal Acquisition' http://127.0.0.1:8000/api/analyze-portfolio -o examples/analysis.json
curl -H 'Content-Type: application/json' --data-binary @examples/analysis.json 'http://127.0.0.1:8000/api/export-dd-report?format=docx' -o examples/report.docx
curl -H 'Content-Type: application/json' --data-binary @examples/analysis.json 'http://127.0.0.1:8000/api/export-dd-report?format=pdf' -o examples/report.pdf
.venv/bin/python -m pytest -q
```

## CSV

UTF-8（可含 BOM），最多 2 MiB / 500 筆。必填 address；其餘欄位見 examples/portfolio.csv。逗號地址需雙引號。lat/lng 必須同時提供，否則呼叫 Census。空白的建物欄位保留未知，不自動猜屋齡。重複 ID、非法座標、欄位及格式錯誤會回傳 422。地址失敗逐筆標記 error，其餘繼續處理。最多同時處理 5 筆。

## 與其他角色整合

目前資料夾只有藍圖，沒有 Muse 空間資料或 Claude 評分引擎，因此預設 risk_scores=null、status=pending_data；不會使用範例分數或把缺值當低風險。schema.json 是可驗證的正式 JSON Schema，保留藍圖主要欄位，另加 status/warnings/provenance，並允許缺資料的座標與分數為 null。範例地點來自藍圖，未驗證物業或建築用途。

在 propshield/services.py 的 RiskProvider 實作 async evaluate(coordinates, building)，串接 Muse spatial_lookup 與 Claude 確定性規則；回傳 spatial_metrics、risk_scores、capex_mitigation_actions、provenance。資料不齊全或圖層無涵蓋時拋出 ServiceError。於 main.py 的 get_risk_provider 回傳該實例。同步且耗時的空間查詢應移到執行緒。provider 的程式缺陷會顯示服務錯誤，不會偽裝成資料缺失。

尚未驗證 50ms 空間查詢或 10 秒完整分析；Census 每筆請求最長 15 秒，批次會更長。真正端到端的五筆加州物業驗證需等上述模組與資料到位。

## 報告

報告包含各物業狀態、分數卡、來源、警告、地圖截圖佔位、CapEx 建議表。PDF 使用 ReportLab（降低 WeasyPrint 系統依賴），Word 使用 python-docx。PDF 目前使用內建西文字型，英文報告內容可用；中文名稱若需要正式 PDF 排版需另配置中文字型。沒有圖層時不產生虛構地圖。API 接受的報告內容由呼叫端提供，需由整合方確保來源可信；不是簽章或獨立驗證報告。

藍圖中的保費倍數與「可承保」說法不能視為實際報價、承保資格或已驗證折扣；本模組不推算這些值，若評分供應器提供倍數會標為未驗證情境。CapEx 費用同樣保留估算標示。

## 官方介面參考

- Census: https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html
- FastAPI 檔案上傳: https://fastapi.tiangolo.com/tutorial/request-files/
