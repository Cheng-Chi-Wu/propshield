'use client';
import React, { useCallback, useEffect, useState } from 'react';
import { FileText, Loader2, Upload } from 'lucide-react';
import type { PortfolioAnalysisResponse, PropertyAssessment } from '@/types/propshield';
import { MOCK_PORTFOLIO_DATA } from '@/lib/mockData';
import { analyzePortfolioCsv, checkBackendHealth } from '@/lib/api';
import { useLang } from '@/lib/i18n';
import { actionText, fireClassText, impactParts, premiumText, provenanceKey, uniqueNotes, warningText } from '@/lib/engineText';
import { floodZoneGloss, fmtFeet, fmtNum, fmtUSD } from '@/lib/format';
import { TIER_HEX, TIER_ORDER, TIER_TEXT, scoreHex, tierOf, type TierOrPending } from '@/lib/tier';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { RiskMapCanvas, type MapLayers } from '@/components/RiskMapCanvas';
import { InvestmentMemoModal } from '@/components/InvestmentMemoModal';
import { PortfolioOverview } from '@/components/PortfolioOverview';
import { PortfolioExport } from '@/components/PortfolioExport';

type Filter = 'ALL' | TierOrPending;

export default function PropShieldWorkstation() {
  const { t, lang, setLang } = useLang();
  const [portfolio, setPortfolio] = useState<PortfolioAnalysisResponse>(MOCK_PORTFOLIO_DATA);
  const [selectedId, setSelectedId] = useState(MOCK_PORTFOLIO_DATA.properties[0].property_id);
  const [layers, setLayers] = useState<MapLayers>({ flood: true, fire: true, buffer: true });
  const [filter, setFilter] = useState<Filter>('ALL');
  const [memoOpen, setMemoOpen] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  // Built-in mock data has hand-written scores; real results only come from an upload.
  const [isDemo, setIsDemo] = useState(true);

  useEffect(() => {
    checkBackendHealth().then(setBackendOnline);
  }, []);

  const select = useCallback((id: string) => setSelectedId(id), []);

  const visible = filter === 'ALL' ? portfolio.properties : portfolio.properties.filter((p) => tierOf(p) === filter);
  const selected: PropertyAssessment =
    portfolio.properties.find((p) => p.property_id === selectedId) || portfolio.properties[0];
  const scores = selected.risk_scores;
  const sm = selected.spatial_metrics ?? ({} as PropertyAssessment['spatial_metrics']);
  const totalCapex = selected.capex_mitigation_actions.reduce((acc, a) => acc + (a.estimated_capex_usd ?? 0), 0);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setApiError(null);
    setExportError(null);
    setAnalyzing(true);
    try {
      const result = await analyzePortfolioCsv(file, file.name.replace(/\.csv$/i, ''));
      setPortfolio(result);
      setIsDemo(false);
      setExportError(null);
      setFilter('ALL');
      if (result.properties.length > 0) setSelectedId(result.properties[0].property_id);
      setBackendOnline(true);
    } catch (err) {
      setApiError(t('upload_failed', { msg: err instanceof Error ? err.message : String(err) }));
    } finally {
      setAnalyzing(false);
      e.target.value = '';
    }
  };

  const status =
    backendOnline === null ? t('api_checking') : backendOnline ? t('api_live') : t('api_offline');

  return (
    <div className="flex h-screen w-full flex-col bg-paper text-ink">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-x-5 gap-y-2 border-b border-rule bg-panel px-5 py-2.5">
        <div className="flex min-w-0 items-baseline gap-3">
          <span className="text-lg font-bold tracking-tight">PropShield</span>
          <span className="hidden text-[13px] text-muted sm:inline">{t('brand_tag')}</span>
          <span className="truncate border-l border-rule pl-3 text-[13px] font-medium">
            {portfolio.request_metadata.portfolio_name}
          </span>
        </div>
        <div className="ml-auto flex items-center gap-3">
          <span className="flex items-center gap-1.5 text-[12px] text-muted">
            <span className={`h-2 w-2 rounded-full ${backendOnline ? 'bg-low' : 'bg-pending'}`} />
            {status}
          </span>
          <button
            onClick={() => setLang(lang === 'zh' ? 'en' : 'zh')}
            className="rounded border border-rule px-2.5 py-1 text-[13px] font-medium hover:bg-paper"
            aria-label={lang === 'zh' ? 'Switch to English' : '切換為中文'}
          >
            {t('lang_switch')}
          </button>
        </div>
        {/* Keyed per analysis: a new upload remounts it, dropping late results from an export of the previous upload. */}
        <PortfolioExport
          key={`${portfolio.request_metadata.evaluated_at}|${portfolio.properties.length}`}
          properties={portfolio.properties}
          metadata={portfolio.request_metadata}
          isDemo={isDemo}
          onError={setExportError}
        />
      </header>

      {isDemo && (
        <p className="shrink-0 border-b border-elevated/30 bg-elevated/10 px-5 py-1.5 text-[13px] text-elevated-ink">{t('demo_banner')}</p>
      )}
      <AlertBanner message={apiError} onDismiss={() => setApiError(null)} dismissLabel={t('dismiss')} />
      <AlertBanner message={exportError} onDismiss={() => setExportError(null)} dismissLabel={t('dismiss')} />

      <PortfolioOverview properties={portfolio.properties} selectedId={selected.property_id} onSelect={select} />

      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[280px_minmax(0,1fr)_320px] xl:grid-cols-[300px_minmax(0,1fr)_380px]">
        {/* Property list */}
        <section className="flex min-h-0 flex-col border-r border-rule bg-panel">
          <div className="border-b border-rule p-3">
            <label
              className={`flex cursor-pointer items-center gap-3 rounded border border-dashed px-3 py-2.5 focus-within:border-flood focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-flood ${
                analyzing ? 'border-flood bg-flood/5' : 'border-rule hover:border-flood'
              }`}
            >
              {analyzing ? <Loader2 className="h-5 w-5 animate-spin text-flood" /> : <Upload className="h-5 w-5 text-flood" />}
              <span>
                <span className="block text-[13px] font-semibold">{analyzing ? t('analyzing') : t('upload_title')}</span>
                <span className="block text-[12px] text-muted">{t('upload_hint')}</span>
              </span>
              <input type="file" accept=".csv" disabled={analyzing} className="sr-only" onChange={handleUpload} />
            </label>
            <div className="mt-2.5 flex flex-nowrap gap-1 overflow-x-auto" role="group" aria-label={t('list_filter')}>
              {(['ALL', ...TIER_ORDER] as Filter[]).map((f) => (
                <button
                  key={f}
                  onClick={() => setFilter(f)}
                  aria-pressed={filter === f}
                  className={`shrink-0 whitespace-nowrap rounded px-1.5 py-1 text-[12px] font-medium ${
                    filter === f ? 'bg-ink text-white' : 'text-muted hover:bg-paper hover:text-ink'
                  }`}
                >
                  {f === 'ALL' ? t('filter_all') : t(`filter_${f}`)}
                </button>
              ))}
            </div>
          </div>
          <div className="px-3 pt-2 text-[12px] text-muted">
            {t('list_count', { n: visible.length, total: portfolio.properties.length })}
          </div>
          <ul className="min-h-0 flex-1 overflow-y-auto py-1">
            {visible.map((p) => {
              const tier = tierOf(p);
              const active = p.property_id === selected.property_id;
              return (
                <li key={p.property_id}>
                  <button
                    onClick={() => setSelectedId(p.property_id)}
                    aria-current={active}
                    className={`flex w-full gap-3 border-l-4 px-3 py-2.5 text-left ${active ? 'bg-paper' : 'hover:bg-paper/60'}`}
                    style={{ borderLeftColor: TIER_HEX[tier] }}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[14px] font-semibold">{p.property_name}</span>
                      <span className="block truncate text-[12px] text-muted">{p.address}</span>
                      <span className={`mt-0.5 block text-[12px] font-medium ${TIER_TEXT[tier]}`}>{t(`tier_${tier}`)}</span>
                    </span>
                    <span className="shrink-0 text-right">
                      <span className="block text-lg font-semibold leading-tight">
                        {p.risk_scores ? p.risk_scores.composite_risk_score : '—'}
                      </span>
                      <span className="block text-[11px] text-muted">{p.risk_scores ? t('composite') : t('insufficient')}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>

        {/* Map */}
        <section className="flex min-h-[360px] flex-col border-r border-rule">
          <ErrorBoundary fallbackTitle="Map failed to render">
            <RiskMapCanvas
              properties={portfolio.properties}
              selectedId={selected.property_id}
              onSelect={select}
              layers={layers}
              onChangeLayers={setLayers}
            />
          </ErrorBoundary>
          <dl className="grid shrink-0 grid-cols-2 gap-x-4 gap-y-2 border-t border-rule bg-panel px-4 py-2.5 text-[12px] sm:grid-cols-4">
            <Metric label={t('m_flood_zone')} value={sm.fema_flood_zone ?? '—'} note={floodZoneGloss(sm.fema_flood_zone, lang)} />
            <Metric label={t('m_fire_class')} value={fireClassText(sm.wildfire_hazard_class, lang)} />
            <Metric label={t('m_neighbor')} value={fmtFeet(sm.nearest_neighbor_ft, t('no_neighbor'))} />
            <Metric label={t('m_nri')} value={fmtNum(sm.fema_nri_percentile)} />
          </dl>
        </section>

        {/* Scorecard */}
        <section className="min-h-0 overflow-y-auto bg-panel p-5">
          <h2 className="text-[15px] font-semibold leading-snug">{selected.property_name}</h2>
          <p className="text-[12px] text-muted">{selected.address}</p>
          <button
            onClick={() => setMemoOpen(true)}
            disabled={!scores}
            title={scores ? undefined : t('memo_disabled')}
            className="mt-2.5 flex items-center gap-1.5 rounded border border-flood px-2.5 py-1 text-[13px] font-medium text-flood hover:bg-flood/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-flood disabled:cursor-not-allowed disabled:opacity-40"
          >
            <FileText className="h-4 w-4" />
            {t('open_memo')}
          </button>

          {!scores ? (
            <div className="mt-5 border-l-4 border-pending bg-paper p-4 text-[13px]">
              <div className="font-semibold">{t('pending_title')}</div>
              <p className="mt-1 text-muted">{t('pending_body')}</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {(selected.warnings?.length ? selected.warnings : [t('no_reason')]).map((w) => (
                  <li key={w}>{warningText(w, lang)}</li>
                ))}
              </ul>
            </div>
          ) : (
            <>
              <div className="mt-5">
                <div className="text-[12px] text-muted">{t('friction')}</div>
                <div className={`text-3xl font-bold leading-tight ${TIER_TEXT[scores.insurance_friction_tier]}`}>
                  {t(`tier_${scores.insurance_friction_tier}`)}
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-3 text-[13px]">
                  <div>
                    <dt className="text-[12px] text-muted">{t('premium')}</dt>
                    <dd className="font-medium">{premiumText(scores.estimated_premium_multiplier, lang)}</dd>
                  </div>
                  <div>
                    <dt className="text-[12px] text-muted">{t('replacement')}</dt>
                    <dd className="font-medium">{fmtUSD(selected.building_attributes.replacement_cost_usd, lang)}</dd>
                  </div>
                </dl>
              </div>

              <div className="mt-6 border-t border-hairline pt-4">
                <div className="flex items-baseline justify-between">
                  <h3 className="text-[13px] font-semibold">{t('scores_title')}</h3>
                  <span className="text-[11px] text-muted">{t('scores_hint')}</span>
                </div>
                {/* Threshold labels aligned with the ticks on every bar below. */}
                <div className="relative mt-1 h-3 text-[10px] leading-none text-muted" aria-hidden="true">
                  {[45, 75].map((x) => (
                    <span key={x} className="absolute -translate-x-1/2" style={{ left: `${x}%` }}>
                      {x}
                    </span>
                  ))}
                </div>
                {(
                  [
                    [t('flood'), scores.flood_score],
                    [t('wildfire'), scores.wildfire_score],
                    [t('windhail'), scores.wind_hail_score],
                  ] as [string, number][]
                ).map(([label, score]) => (
                  <ScoreBar key={label} label={label} score={score} />
                ))}
              </div>

              <div className="mt-6 border-t border-hairline pt-4">
                <div className="flex items-baseline justify-between">
                  <h3 className="text-[13px] font-semibold">{t('capex_title')}</h3>
                  {totalCapex > 0 && (
                    <span className="text-[12px] text-muted">{t('capex_budget', { amount: fmtUSD(totalCapex, lang, false) })}</span>
                  )}
                </div>
                {selected.capex_mitigation_actions.length === 0 ? (
                  <p className="mt-2 text-[13px] text-muted">{t('capex_none')}</p>
                ) : (
                  <ul className="mt-2 divide-y divide-hairline">
                    {selected.capex_mitigation_actions.map((a) => (
                      <li key={a.code} className="py-2.5 text-[13px]">
                        <div className="flex items-baseline justify-between gap-3">
                          <span className="font-semibold">{a.code}</span>
                          <span className="font-semibold">{fmtUSD(a.estimated_capex_usd, lang, false)}</span>
                        </div>
                        <p className="mt-0.5">{actionText(a.action, lang)}</p>
                        <p className="mt-1 text-[12px] text-muted">{impactParts(a.underwriting_impact ?? '', lang).main}</p>
                      </li>
                    ))}
                  </ul>
                )}
                {uniqueNotes(selected, lang).map((n) => (
                  <p key={n} className="mt-2 border-t border-hairline pt-2 text-[12px] text-muted">
                    {n}
                  </p>
                ))}
              </div>
            </>
          )}

          {selected.provenance && Object.keys(selected.provenance).length > 0 && (
            <div className="mt-6 border-t border-hairline pt-4 text-[12px]">
              <h3 className="mb-1.5 text-[13px] font-semibold">{t('sources_title')}</h3>
              <dl className="space-y-1.5">
                {Object.entries(selected.provenance).map(([k, v]) => (
                  <div key={k}>
                    <dt className="text-muted">{provenanceKey(k, lang)}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
        </section>
      </main>

      {memoOpen && scores && (
        <InvestmentMemoModal
          property={selected}
          metadata={portfolio.request_metadata}
          isDemo={isDemo}
          onClose={() => setMemoOpen(false)}
        />
      )}
    </div>
  );
}

function AlertBanner({ message, onDismiss, dismissLabel }: { message: string | null; onDismiss: () => void; dismissLabel: string }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex shrink-0 items-center justify-between border-b border-high/30 bg-high/10 px-5 py-1.5 text-[13px] text-high">
      <span>{message}</span>
      <button onClick={onDismiss} className="rounded px-2 py-0.5 hover:bg-high/10">
        {dismissLabel}
      </button>
    </div>
  );
}

function Metric({ label, value, note }: { label: string; value: string; note?: string | null }) {
  return (
    <div className="min-w-0">
      <dt className="text-muted">{label}</dt>
      <dd className="break-words font-medium text-ink">{value}</dd>
      {note && <dd className="text-[11px] leading-snug text-muted">{note}</dd>}
    </div>
  );
}

/** Score bar with ticks at the 45 / 75 thresholds that decide the friction tier. */
function ScoreBar({ label, score }: { label: string; score: number }) {
  return (
    <div className="mt-3">
      <div className="flex items-baseline justify-between text-[13px]">
        <span>{label}</span>
        <span className="font-semibold">{score}</span>
      </div>
      <div className="relative mt-1 h-2 rounded-sm bg-hairline" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={score} aria-label={label}>
        <div className="h-2 rounded-sm" style={{ width: `${score}%`, background: scoreHex(score) }} />
        {[45, 75].map((x) => (
          <span key={x} className="absolute -top-0.5 h-3 w-px bg-ink/50" style={{ left: `${x}%` }} />
        ))}
      </div>
    </div>
  );
}

