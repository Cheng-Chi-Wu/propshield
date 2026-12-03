'use client';
import React, { useEffect, useRef, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import type { PropertyAssessment, RequestMetadata } from '@/types/propshield';
import { ApiError, exportDueDiligenceReport } from '@/lib/api';
import { useLang } from '@/lib/i18n';

interface Props {
  properties: PropertyAssessment[];
  metadata: RequestMetadata;
  isDemo: boolean;
  /** Shown by the page in its alert banner; null clears it. */
  onError: (message: string | null) => void;
}

/**
 * Header control: one appendix for every property in the current upload,
 * assessed or not, whichever property is selected. Keyed by the page per
 * analysis, so a newer upload remounts it and late results of an export of
 * the previous upload are dropped (the mounted guard below).
 */
export function PortfolioExport({ properties, metadata, isDemo, onError }: Props) {
  const { t } = useLang();
  const [exporting, setExporting] = useState<'pdf' | 'docx' | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true; // set again on remount (React StrictMode mounts effects twice in dev)
    return () => {
      mounted.current = false;
    };
  }, []);
  const pending = properties.filter((p) => !p.risk_scores).length;

  const run = async (format: 'pdf' | 'docx') => {
    onError(null);
    setExporting(format);
    try {
      await exportDueDiligenceReport(properties, metadata, format);
    } catch (err) {
      if (!mounted.current) return; // a newer upload replaced this one
      if (err instanceof ApiError && err.status === 403) onError(t('export_unsigned'));
      else onError(t('portfolio_export_failed', { msg: err instanceof Error ? err.message : String(err) }));
    } finally {
      if (mounted.current) setExporting(null);
    }
  };

  const base =
    'flex items-center gap-1 rounded px-2.5 py-1 text-[13px] font-medium focus-visible:outline focus-visible:outline-2 ' +
    'focus-visible:outline-offset-2 focus-visible:outline-flood disabled:cursor-not-allowed disabled:opacity-40';
  const style = { pdf: `${base} bg-flood text-white hover:bg-flood/90`, docx: `${base} border border-flood text-flood hover:bg-flood/5` };

  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-labelledby="portfolio-export-label">
      <span id="portfolio-export-label" className="text-[13px] font-medium text-ink">
        {pending > 0
          ? t('portfolio_export_title_pending', { n: properties.length, m: pending })
          : t('portfolio_export_title', { n: properties.length })}
      </span>
      <span className="flex gap-1.5">
        {(['pdf', 'docx'] as const).map((f) => (
          <button
            key={f}
            disabled={isDemo || exporting !== null}
            onClick={() => run(f)}
            aria-describedby={isDemo ? 'portfolio-export-demo' : undefined}
            className={style[f]}
          >
            {exporting === f ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
            {f === 'pdf' ? 'PDF' : 'Word'}
          </button>
        ))}
      </span>
      {isDemo && (
        <span id="portfolio-export-demo" className="text-[12px] text-muted">
          {t('portfolio_export_demo')}
        </span>
      )}
    </div>
  );
}
