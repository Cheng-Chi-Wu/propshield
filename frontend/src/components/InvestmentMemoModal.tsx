'use client';
import React, { useEffect, useRef, useState } from 'react';
import { Download, Loader2, Printer, X } from 'lucide-react';
import type { PropertyAssessment, RequestMetadata } from '@/types/propshield';
import { ApiError, exportDueDiligenceReport } from '@/lib/api';
import { useLang } from '@/lib/i18n';
import { actionText, fireClassText, impactParts, premiumText, uniqueNotes } from '@/lib/engineText';
import { fmtFeet, fmtNum, fmtUSD } from '@/lib/format';
import { TIER_TEXT } from '@/lib/tier';

interface Props {
  property: PropertyAssessment;
  metadata: RequestMetadata;
  isDemo: boolean;
  onClose: () => void;
}

export function InvestmentMemoModal({ property, metadata, isDemo, onClose }: Props) {
  const { t, lang } = useLang();
  const [exporting, setExporting] = useState<'pdf' | 'docx' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    // Return focus to whatever opened the dialog (the scorecard button) when it closes.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !dialogRef.current) return;
      // Keep Tab / Shift+Tab inside the dialog.
      const focusable = Array.from(
        dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])')
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const inside = dialogRef.current.contains(document.activeElement);
      if (e.shiftKey && (document.activeElement === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      if (opener && opener.isConnected) opener.focus();
    };
  }, [onClose]);

  const s = property.risk_scores;
  if (!s) return null; // only opened for assessed properties
  const sm = property.spatial_metrics;
  const b = property.building_attributes;

  const handleExport = async (format: 'pdf' | 'docx') => {
    setError(null);
    setExporting(format);
    try {
      await exportDueDiligenceReport([property], metadata, format);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setError(t('export_unsigned'));
      else setError(t('export_failed', { msg: err instanceof Error ? err.message : String(err) }));
    } finally {
      setExporting(null);
    }
  };

  const notes = uniqueNotes(property, lang);
  const rows: [string, number, string][] = [
    [t('flood'), s.flood_score, `${sm.fema_flood_zone ?? '—'}, ${t('ponding_short', { v: fmtNum(sm.pluvial_ponding_index) })}`],
    [t('wildfire'), s.wildfire_score, `${fireClassText(sm.wildfire_hazard_class, lang)}, ${t('m_neighbor')} ${fmtFeet(sm.nearest_neighbor_ft, t('no_neighbor'))}`],
    [
      t('windhail'),
      s.wind_hail_score,
      `${b.year_built ? t('built_in', { year: b.year_built }) : t('year_unknown')}, ${t('nri_short', { v: fmtNum(sm.fema_nri_percentile) })}`,
    ],
  ];

  return (
    <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="memo-title" className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4 sm:p-8">
      <div className="flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded border border-rule bg-panel">
        <div className="flex items-center justify-between border-b border-rule px-5 py-3">
          <h2 id="memo-title" className="font-semibold text-ink">{t('memo_title')}</h2>
          <button ref={closeRef} onClick={onClose} aria-label={t('close')} className="rounded p-1 text-muted hover:bg-paper hover:text-ink">
            <X className="h-5 w-5" />
          </button>
        </div>

        {(isDemo || error) && (
          <p className="border-b border-elevated/30 bg-elevated/10 px-5 py-2 text-[13px] text-elevated-ink" role={error ? 'alert' : undefined}>{isDemo ? t('memo_demo') : error}</p>
        )}

        <article id="memo-print" className="flex-1 overflow-y-auto px-8 py-7 text-ink">
          {isDemo && (
            <p className="mb-4 border border-elevated px-3 py-2 text-[13px] font-semibold text-elevated-ink">{t('memo_demo_print')}</p>
          )}
          <header className="border-b-2 border-ink pb-4">
            <h1 className="text-2xl font-bold leading-tight">{property.property_name}</h1>
            <p className="mt-1 text-sm text-muted">{property.address}</p>
            <p className="mt-1 text-[13px] text-muted">
              {property.property_id} · {t('replacement')} {fmtUSD(b.replacement_cost_usd, lang, false)}
            </p>
          </header>

          <section className="mt-6">
            <h3 className="text-sm font-semibold">{t('memo_verdict')}</h3>
            <div className="mt-2 flex flex-wrap items-baseline gap-x-6 gap-y-1">
              <span className={`text-3xl font-bold ${TIER_TEXT[s.insurance_friction_tier]}`}>{t(`tier_${s.insurance_friction_tier}`)}</span>
              <span className="text-sm">{premiumText(s.estimated_premium_multiplier, lang)}</span>
              <span className="text-sm text-muted">
                {t('composite')} {s.composite_risk_score}/100
              </span>
            </div>
          </section>

          <section className="mt-7">
            <h3 className="text-sm font-semibold">{t('memo_hazards')}</h3>
            <table className="mt-2 w-full border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-rule text-left text-muted">
                  <th className="py-1.5 pr-3 font-medium">{t('th_hazard')}</th>
                  <th className="py-1.5 pr-3 font-medium">{t('th_score')}</th>
                  <th className="py-1.5 font-medium">{t('th_evidence')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(([label, score, ev]) => (
                  <tr key={label} className="border-b border-hairline">
                    <td className="py-2 pr-3 font-medium">{label}</td>
                    <td className="py-2 pr-3">{score}/100</td>
                    <td className="py-2 text-muted">{ev}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="mt-7">
            <h3 className="text-sm font-semibold">{t('memo_capex')}</h3>
            {property.capex_mitigation_actions.length === 0 ? (
              <p className="mt-2 text-[13px] text-muted">{t('memo_no_capex')}</p>
            ) : (
              <table className="mt-2 w-full border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-rule text-left text-muted">
                    <th className="py-1.5 pr-3 font-medium">{t('th_code')}</th>
                    <th className="py-1.5 pr-3 font-medium">{t('th_action')}</th>
                    <th className="py-1.5 pr-3 text-right font-medium">{t('th_capex')}</th>
                    <th className="py-1.5 font-medium">{t('th_impact')}</th>
                  </tr>
                </thead>
                <tbody>
                  {property.capex_mitigation_actions.map((a) => (
                    <tr key={a.code} className="border-b border-hairline align-top">
                      <td className="py-2 pr-3 font-medium">{a.code}</td>
                      <td className="py-2 pr-3">{actionText(a.action, lang)}</td>
                      <td className="py-2 pr-3 text-right">{fmtUSD(a.estimated_capex_usd, lang, false)}</td>
                      <td className="py-2 text-muted">{impactParts(a.underwriting_impact ?? '', lang).main}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {notes.length > 0 && (
              <ul className="mt-2 space-y-1 text-[12px] text-muted">
                {notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </section>
        </article>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule px-5 py-3">
          <button onClick={() => window.print()} className="flex items-center gap-1.5 rounded border border-rule px-3 py-1.5 text-[13px] text-ink hover:bg-paper">
            <Printer className="h-4 w-4" />
            {t('print')}
          </button>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[12px] text-muted">{t('export_scope')}</span>
            <button
              disabled={exporting !== null || isDemo}
              onClick={() => handleExport('docx')}
              className="flex items-center gap-1.5 rounded border border-flood px-3 py-1.5 text-[13px] font-medium text-flood hover:bg-flood/5 disabled:opacity-40"
            >
              {exporting === 'docx' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
              {t('export_word')}
            </button>
            <button
              disabled={exporting !== null || isDemo}
              onClick={() => handleExport('pdf')}
              className="flex items-center gap-1.5 rounded bg-flood px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-flood/90 disabled:opacity-40"
            >
              {exporting === 'pdf' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
              {t('export_pdf')}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

