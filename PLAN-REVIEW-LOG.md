# Plan Review Log — risk_engine.py

- Host/planner: Claude Code (Opus 5.5). Reviewer: Codex CLI (config default model). Builder: Claude. Inspector: fresh Codex session.
- Mode: review. Plan: PLAN.md. Max rounds: 5. Authorization: user asked to implement Claude's role and to send the plan to Codex for review.
- Note: a draft risk_engine.py exists from before the review request; it will be revised to match the approved plan.

## Round 1 — Codex (effective model gpt-6.2-sol), verdict REVISE
Result: <local scratchpad>/claudex/round1/claudex-wgb918wq/result.json (plan sha fb6c5421…)
Findings: RISK-01 high (lenient label parsing / missing spacing), RISK-02 high (projection ignores SFHA floor & overall tier), RISK-03 med (unconditional discount claims), RISK-04 med (non-finite / overflow), RISK-05 med (input vs output contract), RISK-06 low (composite 67, density threshold 29).
Dispositions:
Round-1 dispositions (host: Claude):
- RISK-01 ACCEPTED: explicit accepted-label tables for flood zones and wildfire classes (exact match after normalization; bare X, A31, V0, "Low confidence" rejected). nearest_neighbor_ft is now a required field; explicit null = completed search, no neighbor.
- RISK-02 ACCEPTED: per-action projection applies the SFHA floor and recomputes the overall tier from the other two perils; impact text separates peril change from overall tier.
- RISK-03 ACCEPTED: CA and SFHA notes rewritten as conditional (verified work, applicable program/insurer criteria, only if a mandatory requirement applies).
- RISK-04 ACCEPTED: allow_inf_nan=False; explicit upper bounds on building dimensions and bfe margin; tests for non-finite, out-of-range and max-size CapEx.
- RISK-05 PARTIALLY ACCEPTED: contract revision documented explicitly in the plan; output-shape fixture added; blueprint example rejection pinned by a test. Split input/output models REJECTED: the field sets are identical, and the only consumer present (backend/propshield/models.py, written by the GPT agent) types spatial_metrics as Dict[str, Any], so extra/null fields do not break it. Added a test that our risk_scores validate against backend Scores.
- RISK-06 ACCEPTED: end-to-end fixture uses composite 67; density threshold 29 documented and tested.

## Round 2 — Codex, verdict REVISE
Result: <local scratchpad>/claudex/round2/claudex-k35vzp0i/result.json (plan sha 136736bc…)
Findings: R2-01 med (backend status mapping), R2-02 med (address not available to provider), R2-03 high (per-property error isolation), R2-04 med (FL-02 assumes BFE), R2-05 low (infeasible example).
Dispositions:
Round-2 dispositions (host: Claude):
- R2-01 ACCEPTED: PortfolioReport declared engine-only; new "Integration handoff to GPT" section makes the adapter own status='evaluated' mapping. Test maps a scored fixture with actions into backend Property/Portfolio and validates (skip if backend absent).
- R2-02 ACCEPTED as handoff: RiskProvider interface change (pass address/state) assigned to the backend owner (GPT) in the handoff section. The actual scoring-to-report path cannot be fixture-tested by Claude until that adapter exists; recorded as a limitation.
- R2-03 ACCEPTED: engine guarantees every expected input rejection is a ValueError subclass (ValidationError or RiskInputError); adapter must translate ValueError to per-property ServiceError and re-raise others; mixed-batch test assigned to backend. year_built lower bound aligned to 1700 to match backend Building.
- R2-04 ACCEPTED: FL-02 wording conditional on BFE availability; fixture added for X (Shaded)+ponding 100 with no BFE.
- R2-05 ACCEPTED: example changed to wildfire 82 -> 72 with overall tier held HIGH by flood >= 75.

## Round 3 — Codex, verdict REVISE
Result: <local scratchpad>/claudex/round3/claudex-w0te34tq/result.json (plan sha a17bbb47…)
Findings: R3-01 med (provenance overwrite), R3-02 med (catch too broad), R3-03 low (float rounding below threshold).
Dispositions:
Round-3 dispositions (host: Claude):
- R3-01 ACCEPTED as handoff: provenance must be merged (geocoding disclosure preserved); assigned to backend with a backend export test. The engine itself produces no provenance dict, so there is no engine-side fixture.
- R3-02 ACCEPTED: adapter catches only ValidationError around input-model construction and RiskInputError around evaluate_property(); mapping/output validation outside; backend test distinguishes rejected label vs unexpected ValueError. Engine test now asserts the exact exception type per rejection class.
- R3-03 ACCEPTED: weighted scoring uses Decimal(repr(x)) with ROUND_HALF_UP; test added for 28.999999999999996 -> LOW.

## Round 4 — Codex, verdict REVISE
Result: <local scratchpad>/claudex/round4/claudex-9nobwux6/result.json (plan sha 8c4931dc…)
Findings: R4-01 med (Decimal inherits caller context).
Dispositions:
Round-4 dispositions (host: Claude):
- R4-01 ACCEPTED: replaced Decimal with exact rational arithmetic (fractions.Fraction(repr(x)), Fraction weights, half-up as floor(x + 1/2)); no decimal context is read. Added regression fixture rerunning the boundary input inside a caller localcontext(prec=3, ROUND_HALF_EVEN) and asserting identical scores and tiers.

## Round 5 — Codex, verdict APPROVED (no findings)
Result: <local scratchpad>/claudex/round5/claudex-xcvsnnrm/result.json (plan sha 1acf27c2…)
Limitations stated by reviewer: static review; revised engine, tests, backend adapter and Muse producer not yet available.

## Post-approval erratum (host, before build)
- Arithmetic correction only: 0.6×82 + 0.4×(137/3) = 67.47 → 67, not 68 as the plan (and reviewer R1 RISK-06) stated. Plan lines 65 and 148 corrected. No rule or behaviour changed. Round cap (5) reached, so no further plan round; the final fresh Codex inspection covers the corrected plan.

## Build (Claude) and inspection
- Builder: Claude (sole author of risk_engine.py and test_risk_engine.py). Proof: python3 -m unittest -v test_risk_engine → 37 OK; backend/.venv pytest → 37 passed.
- Runner inspect mode refused (requires --base git commit; folder is not a git repo and creating one needs user authorization and would include the other agent's live backend/). Ran fresh Codex sessions manually with the runner's exact safety flags (read-only sandbox, apps/plugins/notify off, codegraph/node_repl MCP off, --skip-git-repo-check, same output schema). Full-file inspection, no diff baseline.
- Inspection attempt 1: BLOCKED — host prompt error ("You cannot run commands" stopped Codex from reading files). Not counted as a review. Artifacts: <local scratchpad>/claudex/inspect-manual/
- Inspection 1: REVISE. Artifacts: <local scratchpad>/claudex/inspect-manual2/reply.txt
  R1 med structure_density upper bound → ACCEPTED, removed.
  R2 med replacement_cost 0 fails backend → ACCEPTED, engine now gt=0 (aligned with backend Building); plan updated.
  R3 med datetime round trip → ACCEPTED, aware datetimes canonicalized to UTC; plan updated.
  R4 med CA address regex too strict → ACCEPTED, case-insensitive, optional comma; plan updated.
  R5 low CapEx float rounding → ACCEPTED, linear formulas exact via Fraction; plan updated.
  R6 low test gaps → ACCEPTED, all numbered zones, wildfire 49/50 via public function, non-empty action asserts.
  Also corrected plan verification note 56 → 64 (reviewer limitation note).
- Plan SHA after fix round: ae92d4fd1f66bcd6…
- Proof after fixes: unittest 43 OK; backend/.venv pytest 43 passed.
- Inspection 2 (fresh session): REVISE. Artifacts: <local scratchpad>/claudex/inspect-manual3/reply.txt
  RISK-01 med datetime naive-by-utcoffset & year-1 overflow → ACCEPTED: utcoffset() check, overflow → RiskInputError; plan updated.
  RISK-02 low CA regex comma-after-state / bare "CA 91107" → ACCEPTED; plan updated.
  RISK-03 low "High(WHP)" accepted → ACCEPTED: whitespace required before annotation.
  RISK-04 low shape test subset-only → ACCEPTED: full spatial_metrics key set + value/null survival.
- Inspection budget (2) exhausted. The RISK-01..04 fixes above are UNREVIEWED by an independent inspector.
- Final proof: unittest 45 OK; backend/.venv pytest 45 passed. Plan SHA 084c6bef3512c7d6…

## Integration pass (2026-11-22, Claude, at user request)
- Installed backend/requirements-spatial.txt into backend/.venv (geopandas etc.).
- Fixed in risk_engine.py: removed `from __future__ import annotations` — the backend adapter loads the engine by file path without sys.modules, which made every Pydantic model fail ("not fully defined"). Added test TestLoadedLikeBackendAdapter. Engine tests: 46 OK.
- Fixed in backend (other agents' files; originals copied to Claude's scratchpad):
  - services.py: pass property address to provider; merge provenance instead of overwriting the geocoding disclosure.
  - risk_provider.py: catch ValidationError / RiskInputError → ServiceError (one bad property no longer fails the batch); forward address (CA note); label synthetic sample-data provenance honestly.
  - main.py: CORS for http://localhost:3000 (Gemini frontend).
  - tests: test_api fake accepts address; test_risk_provider / test_spatial load the engine via the production loader (no longer skipped); 2 new regression tests. Backend: 36 passed, 0 skipped.
- E2E with PROPSHIELD_USE_SAMPLE_DATA=1: demo/sample_portfolio.csv → demo/analysis.json, demo/propshield-dd-report.pdf/.docx.
- Gemini frontend: only propshield_ai.md delivered; propshield-frontend.zip / frontend/ not found on disk.

## Frontend integration (2026-11-22, Claude, at user request)
- Created frontend/ by running Gemini's script (~/Downloads/gemini-code-1795341242031.sh; reviewed first: mkdir + heredocs only). npm install; next 14.2.15 → 14.2.35 (security advisory). .env.local from example (no Mapbox token → offline "Tactical Sim" map).
- Fixes: export payload now matches backend Portfolio ({request_metadata, properties}) — previously always 422; risk_scores nullable (pending_data properties crashed the page); demo-data banner + export disabled for hand-written mock scores; status/warnings/provenance shown; null-vs-missing neighbor distance; number formatting (src/lib/format.ts).
- Verified in browser: health → "FastAPI Live"; CSV upload → 6 properties (4 scored, 2 pending with reasons); pending selection no crash, memo disabled; PDF export request 200 application/pdf (download intercepted, not saved). tsc --noEmit clean.

## Real-layer run (2026-11-22, Claude, at user request)
- Area: Pasadena/Altadena bbox -118.20,34.12,-118.05,34.23. Data in backend/data/ (~800 MB raw).
- Fixed in backend/propshield/spatial_layers.py (Muse; original in Claude scratchpad): NFHL URL (404) → hazards.fema.gov/arcgis/...; ArcGIS queries now server-side bbox-filtered (was nationwide where=1=1) with per-layer OID paging; NOAA storm dir (404) → pub/data/swdi/stormevents/csvfiles/; NRI static zip (redirected away) → FEMA NRI census-tract FeatureServer (EAL_SCORE, Dec 2025); FHSZ accepts comma-separated layer URLs (used LA County Hazards MapServer/19 SRA 2024 + /18 LRA rev. 2025-08); buildings read with bbox; empty BFE skipped; NonWildland → "Outside FHSZ"; unknown fire labels kept verbatim (engine rejects); manifest records query_bbox.
- Fixed in spatial.py: lookups outside a layer's query_bbox → LayerCoverageError (FHSZ, buildings); missing buildings layer → LayerCoverageError (was None = "no neighbor").
- risk_engine.py: new label "Outside FHSZ" = 20 pts (like Low). PLAN.md updated. Engine 46 OK; backend 39 passed.
- Result: demo/real_portfolio.csv → demo/real_analysis.json, demo/real-dd-report.pdf/.docx. 6/6 evaluated.

## UI redesign + LA County expansion (2026-11-22, Claude, at user request)
- Frontend redesign (frontend/src): zh/EN toggle (lib/i18n.tsx, persisted in localStorage; engine/backend strings translated by exact pattern in lib/engineText.ts, unknown text shown verbatim); MapLibre real basemap (Esri World Light Gray, token-less; CARTO rejected browser requests) + FEMA NFHL WMS + LA County CAL FIRE FHSZ overlays, tier-coloured markers, 100 ft buffer; portfolio overview with capital-exposure bar (segments sized by replacement cost, coloured by tier) and KPIs; light "federal hazard map" visual system (Public Sans + Noto Sans TC; tier colours red/ochre/survey-green); score bars with 45/75 threshold ticks. mapbox-gl and deck.gl removed. tsc clean; verified in browser (zh + EN, memo modal, map renders — pane screenshots sometimes miss the WebGL canvas).
- LA County data (bbox -118.95,33.70,-117.65,34.82): 3,179,410 buildings, 8,772 NFHL polygons (geometry generalized ~3 m server-side — full-resolution pages returned HTTP 500), 3,659 BFE lines, 266 FHSZ zones, 3,055 NRI tracts, 4 DEM tiles. Pasadena-only layers backed up in backend/data/processed_pasadena_backup/.
- spatial_layers.py: ArcGIS paging retry on 5xx (halving page size); NFHL small pages + maxAllowableOffset; manifest annotation for generalization.
- Result: demo/la_portfolio.csv → demo/la_analysis.json, demo/la-dd-report.pdf/.docx. 9/10 evaluated; 1 Census geocode miss (3500 Wilshire) reported as error with reason.

## Codex whole-project review + fixes (2026-11-30, Claude, at user request)
- Codex (read-only, codex-cli 0.166.0) verdict NEEDS_CHANGES. Reply: Claude scratchpad codex-review2/reply.txt.
- Frontend had been overwritten on 2026-11-29 15:37 by Gemini's original script output (Mapbox/deck.gl, no zh/EN, `\;` in api.ts → tsc TS1127). Codex F01/F03/F08/F13 described that version. Restored the 2026-11-22 redesign by replaying this session's recorded edits onto the script baseline; deps back to maplibre-gl 4.7.1 + next 14.2.35 (mapbox-gl, deck.gl removed). Pre-restore files kept in scratchpad restore/pre_restore_backup.
- Backend fixes (originals in scratchpad backend_backup_1130/):
  - F05 storms: NOAA wind MAGNITUDE is knots → threshold 50 kt (= 58 mph), was 58 kt. Re-prepped: 403,225 national events 2006–2026 (was 127,929). Density now divides by downloaded year count (manifest observation_years) instead of the qualifying-event year span.
  - F05/F11 pre-filters: `_search_box` latitude-aware envelope for storms (10 km), building neighbours (1 km) and BFE (500 ft); a 9 km-east event was dropped before.
  - F06 BFE: margin is now site − BFE (positive = above flood level, as documented); LEN_UNIT converted to feet, V_DATUM kept, non-NAVD88 lines give no margin. LA BFE layer: 3,659 lines, all NAVD88.
  - F10 ArcGIS paging: empty page while exceededTransferLimit=true now raises instead of saving a partial layer.
- New tests (tests/test_spatial.py, 6): east-side storm, observed-year normalisation, knots constant, BFE sign, NGVD29 BFE → None, ArcGIS empty-page error. The 4 spatial ones fail on the old spatial.py.
- Proof: engine unittest 46 OK; backend pytest 45 passed; frontend tsc clean. `next lint` has no ESLint config in this project (prompts for setup) — not run.
- Re-run: demo/la_analysis.json, demo/real_analysis.json. Wind/hail scores +0–3 points; no tier changed.
- Browser: LA CSV upload 10/10 listed, PDF and DOCX export both 200, EN toggle works, pending LA-002 selection no crash, no console errors.
- NOT fixed (open): F02 wildfire false-LOW (needs fire-perimeter/WUI data), F04 WHP raster CRS (layer unused), F07 export trusts client scores, F09 upload limit after multipart parse, F11 geocode/footprint confidence + DEM tile seams, F12 health vs scoring readiness, F14 premium multiplier wording, BFE line applicability (nearest line, no flood-source check), current partial year (2026) counted as a full year.

## Export integrity + request limits + test guide (2026-11-30, Claude, at user request)
- F07: new backend/propshield/attestation.py. /api/analyze-portfolio signs every property (HMAC-SHA256 over the full property JSON + issued_at; numbers canonicalised so JS 30 vs 30.0 still verifies). /api/export-dd-report returns 403 unless every property verifies. Key from PROPSHIELD_REPORT_KEY, else random per process (re-run analysis after a restart). Report header now says "Report generated at" (server time) and each property shows "Assessment issued at … (server-signed)".
- F09: BodyLimitMiddleware in main.py caps request bodies while they stream in (analyze: 2 MiB + 64 KiB multipart overhead; export: 4 MiB), before FastAPI spools/parses them; chunked bodies without Content-Length also get 413. models.py bounds free text (2000 chars), metric strings (500), lists/dicts (actions 20, warnings 50, metrics 50, provenance 50). reports.py strips XML-invalid control characters (DOCX would fail on them).
- Frontend: PropertyAssessment.attestation type; export 403 shows a zh/EN "re-upload the CSV" message.
- Tests: 9 new in tests/test_api.py (signed export OK, edited scores/provenance/missing attestation → 403, JS number formatting OK, single-property export OK, chunked oversize upload → 413, oversize export → 413, unbounded text → 422, control chars in DOCX).
- Proof: engine 46 OK; backend 54 passed; tsc clean. Live: 3 MB upload → 413; browser export 200, after API restart → 403 with the message shown; tampered curl export → 403.
- TESTING.md (root) for other agents + demo/capture_screens.mjs (headless Chrome over CDP, Node built-ins only) → demo/screenshots/01–06 PNG; ran clean.

## 2026-12-02: Tester reports (TEST-REPORT.md, TESTING-REPORT.md) + Codex review

Fixed from the tester reports:
- Demo portfolio (`frontend/src/lib/mockData.ts`) regenerated from real `risk_engine.py` output: zh translation now covers every action/impact; Oakwood composite 67 (was hand-written 68). Banner text no longer claims scores are hand-written.
- Report: float metrics/attributes rounded to <=2 decimals; `[MAP PLACEHOLDER]` replaced by "Map exhibit: not embedded"; PDF embeds a TrueType CJK font (env `PROPSHIELD_CJK_FONT`, else system candidates, glyph coverage checked), ASCII first-page notes for undrawable characters (code points, capped at 20) or a non-embedded fallback font.
- Map: "Zoom to selected property" button (zoom 17) so the 100 ft buffer is visible.
- Favicon (`src/app/icon.svg`); frontend API URL `127.0.0.1:8000` to match the backend bind.
- Upload hint: rows with lat+lng skip address lookup. Memo: export-scope note (selected property only); demo notice inside the printable area.
- TESTING.md: screenshot command uses `--out`, T1/T3/T6/T7 wording, new known limitations; screenshot script adds step 03b and verifies the zoom via the scale bar.

Codex rounds: R1-R5 (font coverage, print notice, export scope, script false pass, hint wording) -> fixed; R6-R7 (notes must be ASCII, fallback font notice) -> fixed; R8 (note length cap) -> fixed; round 4 APPROVED. Codex sandbox `test_limits` 400 vs 413 confirmed as its missing temp dir (multipart spooling), not a code defect.

Not done: whole-portfolio export, per-row analysis progress, embedded map image.
Verification: unittest 46 OK, pytest 60 passed, tsc clean, capture script 7/7, live zh PDF/DOCX 200, tampered 403.

## 2026-12-02: Whole-portfolio export + Codex review

- Backend `reports.py`: multi-property exports get "Summary of properties in this export" (tier counts, replacement cost, HIGH-friction value, CapEx; missing amounts summed as known-only with coverage, never shown as 0) and a one-row-per-property table (`NOT ASSESSED` rows); each property starts a new page. Header shows "Portfolio (name as submitted)" because the name is not signed.
- Frontend: `PortfolioExport.tsx` in the list panel (PDF/Word for every property in the upload, works with any selection or an all-unassessed upload); keyed per analysis so a re-upload clears old errors. Appendix modal is single-property again ("Print this preview").
- Codex: R1 missing amounts as zero, R2 unsigned name heading the summary, R3 print fallback changed scope, R4 no export path for unassessed uploads -> fixed; R5 stale error after re-upload -> fixed (a StrictMode remount bug in the first fix was caught in the browser); round 3 APPROVED.
- Verification: unittest 46 OK, pytest 65 passed, tsc clean, capture script 8/8; browser: 10-property LA upload -> portfolio Word request with 10 properties, 200; all-unassessed upload -> PDF 200; restart -> 403 alert -> re-upload clears it -> export 200. 500-property export ~1 s per format.

## 2026-12-02: Map exhibit in DD reports + Codex review (5 rounds)

- Server-drawn map per assessed property (`backend/propshield/report_map.py`, Pillow): site panel (footprints, assessed building, 100 ft buffer, nearest-building line, BFE lines, flood/fire fills; widens up to 2 km so the assessed footprint is visible) and 4 km surroundings panel. Same layers and the same footprint selection (`SpatialIndex.footprint_selection`, shared with `building_metrics`) as the score; drawn only at signed coordinates and only when the assessment's signed `provenance.layer_revision` (sha256 of the prepared files) matches the loaded layers. Caption lists sources with download dates, gaps, hatched areas outside full hazard coverage, off-panel buildings, coordinates not on a footprint, BFE rule, grid north, no street basemap. Synthetic sample layers are labelled as synthetic.
- Export: maps built lazily (API-only install still starts and exports with a reason), max 100 render attempts per export, 2 concurrent renders, per-property failure isolation with logging.
- Codex: R1 neighbour mismatch vs score (426.5 vs 951.4 ft repro) -> shared selection; R2 import-time GIS dependency; R3 provenance/synthetic labelling; R4 extent masking; R5 cap/concurrency; R6 error isolation; R7 grid north; R8 off-panel target; R9 revision = content hash; R10 hatch wording; R11 BFE wording; R12 large footprint; R13 label cases; R14/R15 in-memory revision uniqueness and stability. Round 5 APPROVED.
- Found during my own timing run: an invalid NFHL polygon raised GEOSException; fixed with clip_by_rect + make_valid (100 maps 231 s -> 9.1 s).
- Verification: unittest 46 OK, pytest 84 passed, tsc clean, capture script 8/8; live LA export PDF 200 (531 KB, 9 maps), DOCX 200 (9 images); LA-003 map shows 29.5 ft = scored nearest_neighbor_ft. Two concurrent 100-map PDFs: 15.3 s; ru_maxrss stayed at the 3.0 GB layer-load peak.
- Gemini design/usability brief: GEMINI-REVIEW.md.

## 2026-12-03: Gemini design fixes (D1-D10) + road centrelines in the report map

Inputs: `GEMINI-DESIGN-REPORT.md` (D1-D10), `ROAD-LAYER-DECISION.md` (compromise: faint road centrelines, no names, TIGER/Line, outside the scored revision).

Plan review (Codex, capped at 3 rounds by the user): round 1 REVISE (pin road file + manifest, query by actual panel bounds and measure, map controls at narrow widths, export feedback a11y, contrast/keyboard on changed surfaces); round 2 REVISE (signing key across restart, atomic parquet publish, numeric perf budget, partial-coverage caption + legend sizing, dialog focus trap and composed focus ring, flood-zone gloss limited to what the label guarantees, lint not installed); round 3 REVISE (never overwrite a revision path, all-or-nothing roads across panels, focus handoff from the buffer hint, stale copy and capture selectors). Round cap reached; round-3 findings folded into the plan before implementation.

Implemented:
- `backend/propshield/reference_roads.py`: TIGER/Line 2024 LA County roads (S1100/S1200/S1400/S1630) published to `data/reference/roads-<sha16>.parquet` (os.link, never overwritten; manifest replaced atomically; full schema validated and sha256 checked at load, otherwise roads disabled with a warning). Reads only overlapping row groups (cached ParquetFile + row-group bbox stats, exact row filter after). Download staged and zip-validated before it replaces the cached file.
- `report_map.py`: roads above the hazard tint and below buildings, both panels staged then composited only if both reads succeed; property marker white disc + ink ring; legend adds "Site panel extent" and roads; legend layout computed before painting and the canvas height follows the rows; caption names the road revision separately from the scored layers. PDF map 6.8 in wide so map + CapEx table share a page (20 pages for the LA portfolio).
- Frontend: lg grid 280/1fr/320; collapsible layer panel (default collapsed under 560 px map width) kept clear of zoom/scale; attribution starts collapsed; metric values wrap; upload focus-within outline; `elevated-ink #8F5D00` and muted for tier text; portfolio export in the header (visible demo instruction, errors in an alert banner); single-property appendix button on the scorecard; locate button under +/- and a buffer hint that hands focus to it; zh compact USD with 2 decimals; flood-zone gloss; English arrows; 45/75 tick labels; program notes shown once; short filter labels in one row; exposure-bar tooltip (hover and focus tracked separately, Esc, width capped); dialog focus trap and focus return.
- `demo/capture_screens.mjs`: keyboard assertions in demo mode and after upload, buffer-hint focus handoff, header export Tab order, 1024x768 overlap check in both languages.

Code review (Codex, round 1 REVISE): partial download reuse, loose manifest schema, tooltip hidden while focused / unbounded width, RSS budget not measured as roads-on vs roads-off, keyboard coverage after upload and zh narrow check -> all fixed.
Code review round 2 (final allowed) REVISE: damaged zip member raised zlib.error out of `_zip_ok`; Escape did not close a hover-only tooltip; capture script did not test Shift+Tab wrap from Close -> all fixed and covered (new unit test, global Escape listener, script assertions). Not re-reviewed: review rounds used up.

Verification: unittest 46 OK; pytest 106 passed; tsc clean; capture script 9 steps incl. keyboard checks passed. Performance, same LA-derived 100-map workload: render roads-off 11.8 s vs roads-on 14.6 s (in-process); two concurrent renders, peak RSS roads-off 2339 / 2316 MB vs roads-on 2316 / 2301 MB (no increase; growth during a run up to +148 MB); via API: single 100-map PDF 15.7 s, two concurrent 20.9 s. Live LA export PDF 200 (628 KB, 20 pages), DOCX 200.
Not done: street names; roads outside LA County.
ESLint (added on the user's approval): `eslint@8.57.1` + `eslint-config-next@14.2.35` dev dependencies, `frontend/.eslintrc.json` extends `next/core-web-vitals`; `npm run lint` -> No ESLint warnings or errors (14 files; a probe file with a missing `key` was reported as an error, then removed).
