# PropShield

PropShield is a prototype that screens commercial real estate for climate and insurance risk using public data. You upload a CSV of addresses. For each property it looks up the location, checks it against flood, wildfire, storm and building-footprint layers, scores three hazards, assigns an insurance friction tier, suggests mitigation work with a rough cost, and exports a due-diligence appendix (PDF or Word) with a map drawn from the same data used for scoring.

It is a prototype. The score weights are not calibrated, premium multiples are illustrative ranges, mitigation costs come from simple per-square-foot formulas rather than contractor quotes, and the prepared spatial data covers Los Angeles County only. Do not use it for underwriting decisions.

![Portfolio overview](demo/screenshots/linkedin-en/1-portfolio-overview.png)

| Building-scale map with the 100 ft buffer | Map page in the exported PDF |
| :---: | :---: |
| ![Pacific Palisades at building scale](demo/screenshots/linkedin-en/2-pacific-palisades-building-scale.png) | ![PDF map exhibit](demo/screenshots/linkedin-en/3-pdf-report-map-page.png) |

A full sample report for 10 Los Angeles addresses is in [demo/sample_report_la_portfolio.pdf](demo/sample_report_la_portfolio.pdf). The addresses are real; building ages, sizes and replacement costs are hypothetical.

## What it does

1. Geocodes each address with the US Census geocoder (rows that include `lat` and `lng` skip this step).
2. Looks up spatial evidence for the point:
   - FEMA National Flood Hazard Layer: flood zone and base flood elevation lines
   - CAL FIRE Fire Hazard Severity Zones (via LA County GIS)
   - Microsoft Building Footprints: nearest neighbouring building and structures within 100 ft
   - NOAA Storm Events: hail and severe wind history within 10 km
   - USGS 3DEP elevation: a ponding index from local terrain
   - FEMA National Risk Index: census-tract expected-loss percentile
3. Scores flood, wildfire and wind/hail from 0 to 100 with deterministic rules (`risk_engine.py`, no LLM), and maps them to an insurance friction tier: low, elevated or high.
4. Lists mitigation actions when a hazard score reaches 50, with a cost estimate and the modelled score change for each action.
5. Exports a due-diligence appendix. Every assessment is signed by the server, and the export refuses edited results. Each assessed property gets a two-panel map (site and 4 km surroundings) drawn from the scoring layers, with Census TIGER/Line road centrelines for reference.

The web workstation is bilingual (Traditional Chinese and English).

## Repository layout

| Path | Contents |
| :--- | :--- |
| `risk_engine.py`, `test_risk_engine.py` | Scoring rules, friction tiers, mitigation triggers and cost formulas |
| `backend/propshield/` | FastAPI app, CSV import, geocoding, spatial lookups, report and map rendering |
| `backend/tests/` | Backend tests |
| `frontend/` | Next.js workstation (MapLibre map, portfolio overview, scorecard, appendix preview) |
| `demo/` | Sample CSVs, sample report, screenshots and the screenshot script |
| `TESTING.md` | Manual and automated test guide |
| `PLAN.md`, `PLAN-REVIEW-LOG.md` | Engine plan and the log of review rounds and fixes |

## Running it locally

Requirements: Python 3.9+, Node.js 18+, and a few GB of disk for the spatial layers.

### 1. Backend

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-spatial.txt
```

The spatial layers are not in the repository (about 1.2 GB). Download and prepare them for the Los Angeles area:

```bash
BBOX=-118.95,33.7,-117.65,34.82
.venv/bin/python -m propshield.spatial_layers prep fema_flood --clip-bbox $BBOX
.venv/bin/python -m propshield.spatial_layers prep fema_bfe --clip-bbox $BBOX
.venv/bin/python -m propshield.spatial_layers prep wildfire_fhsz --clip-bbox $BBOX \
  --service-url https://arcgis.gis.lacounty.gov/arcgis/rest/services/LACounty_Dynamic/Hazards/MapServer/19,https://arcgis.gis.lacounty.gov/arcgis/rest/services/LACounty_Dynamic/Hazards/MapServer/18
.venv/bin/python -m propshield.spatial_layers prep buildings --states CA --clip-bbox $BBOX
.venv/bin/python -m propshield.spatial_layers prep census_tracts --states CA --clip-bbox $BBOX
.venv/bin/python -m propshield.spatial_layers prep storm_events
.venv/bin/python -m propshield.spatial_layers prep dem --bbox $BBOX
.venv/bin/python -m propshield.reference_roads prep
```

See `backend/SPATIAL_PIPELINE.md` for what each layer contains. To try the app without downloading anything, start the backend with `PROPSHIELD_USE_SAMPLE_DATA=1`; it then scores against a small synthetic sample world and labels the results as synthetic.

Start the API:

```bash
.venv/bin/uvicorn propshield.main:app --host 127.0.0.1 --port 8000
```

Assessments are signed with a key generated at startup, so results analysed before a restart cannot be exported afterwards. Set `PROPSHIELD_REPORT_KEY` to keep signatures valid across restarts.

### 2. Frontend

```bash
cd frontend
cp .env.local.example .env.local   # points the UI at the API on 127.0.0.1:8000
npm install
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open http://127.0.0.1:3000 and upload `demo/la_portfolio.csv`.

## Tests

```bash
backend/.venv/bin/python -m unittest -q test_risk_engine     # scoring engine
cd backend && .venv/bin/python -m pytest -q                  # backend
cd frontend && npx tsc --noEmit && npm run lint              # frontend
node demo/capture_screens.mjs --out /tmp/propshield_screens  # end-to-end screenshots and keyboard checks
```

The screenshot script needs both servers running and Google Chrome installed.

## How it was built

I built PropShield with three AI tools. Claude Code wrote the code. OpenAI's Codex reviewed plans and finished code in bounded rounds, and every finding and fix is recorded in `PLAN-REVIEW-LOG.md`. Gemini reviewed the interface design and usability (`GEMINI-REVIEW.md`, `GEMINI-DESIGN-REPORT.md`).

## Known limitations

- Score weights, premium multiples and mitigation costs are engineering assumptions, not calibrated against claims, quotes or broker feedback.
- Prepared spatial data covers Los Angeles County; addresses outside it are reported as not assessed.
- Wildfire scoring has no burn-scar or urban conflagration data, so recent fire areas outside mapped hazard zones can score low.
- Census geocoding interpolates along address ranges; it is not a surveyed building location.
- The report map shows road centrelines without street names.
- Reports are in English only.
