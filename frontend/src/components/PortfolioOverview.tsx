'use client';
import React, { useEffect, useState } from 'react';
import type { PropertyAssessment } from '@/types/propshield';
import { useLang } from '@/lib/i18n';
import { fmtUSD } from '@/lib/format';
import { TIER_HEX, TIER_ORDER, TIER_TEXT, tierOf, type TierOrPending } from '@/lib/tier';

interface Props {
  properties: PropertyAssessment[];
  selectedId: string;
  onSelect: (id: string) => void;
}

/**
 * Capital-exposure strip: every property is one segment, its width the
 * replacement cost, its colour the insurance-friction tier, grouped worst-first.
 * Answers "how much of this portfolio's value faces high insurance friction?"
 */
export function PortfolioOverview({ properties, selectedId, onSelect }: Props) {
  const { t, lang } = useLang();
  // Hover and keyboard focus are tracked separately, so moving the pointer elsewhere does not hide the
  // tooltip of the segment that still has focus. Escape hides it until focus or hover changes.
  const [hovered, setHovered] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const tip = dismissed ? null : hovered ?? focused;
  // Escape closes the tooltip wherever focus is (a hover-only tooltip has no focused segment to receive the key).
  useEffect(() => {
    if (!tip) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setDismissed(true);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [tip]);

  const byTier = (tier: TierOrPending) => properties.filter((p) => tierOf(p) === tier);
  const value = (ps: PropertyAssessment[]) => ps.reduce((s, p) => s + (p.building_attributes.replacement_cost_usd ?? 0), 0);
  const total = value(properties) || 1;
  const ordered = TIER_ORDER.flatMap(byTier);
  const capex = properties.reduce(
    (s, p) => s + p.capex_mitigation_actions.reduce((a, x) => a + (x.estimated_capex_usd ?? 0), 0),
    0
  );
  const highValue = value(byTier('HIGH'));
  // Segment widths and centres in %, for the tooltip position.
  const widths = ordered.map((p) => Math.max(((p.building_attributes.replacement_cost_usd ?? 0) / total) * 100, 1.5));
  const scale = 100 / (widths.reduce((a, b) => a + b, 0) || 1);
  const tipIndex = ordered.findIndex((p) => p.property_id === tip);
  const tipCentre = tipIndex < 0 ? 0 : (widths.slice(0, tipIndex).reduce((a, b) => a + b, 0) + widths[tipIndex] / 2) * scale;
  const tipProp = tipIndex < 0 ? null : ordered[tipIndex];

  return (
    <section aria-label={t('overview_bar')} className="border-b border-rule bg-panel px-5 py-3">
      <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <div className="min-w-[280px] flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="text-[13px] font-semibold text-ink">{t('overview_bar')}</h2>
            <span className="text-[12px] text-muted">{t('overview_bar_hint')}</span>
          </div>
          <div className="relative mt-1.5">
          <div className="flex h-7 w-full overflow-hidden rounded-sm border border-rule bg-hairline">
            {ordered.map((p, i) => {
              const v = p.building_attributes.replacement_cost_usd ?? 0;
              const tier = tierOf(p);
              const selected = p.property_id === selectedId;
              return (
                <button
                  key={p.property_id}
                  type="button"
                  onClick={() => onSelect(p.property_id)}
                  aria-label={`${p.property_name}, ${fmtUSD(v, lang)}, ${t(`tier_${tier}`)}`}
                  aria-pressed={selected}
                  onMouseEnter={() => {
                    setHovered(p.property_id);
                    setDismissed(false);
                  }}
                  onMouseLeave={() => setHovered((cur) => (cur === p.property_id ? null : cur))}
                  onFocus={() => {
                    setFocused(p.property_id);
                    setDismissed(false);
                  }}
                  onBlur={() => setFocused((cur) => (cur === p.property_id ? null : cur))}
                  // Outline (not box-shadow) so the focus ring and the inline selected ring can both show.
                  className="h-full border-r border-panel transition-[filter] last:border-r-0 hover:brightness-110 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-5px] focus-visible:outline-white"
                  style={{
                    width: `${widths[i] * scale}%`,
                    background: TIER_HEX[tier],
                    boxShadow: selected ? 'inset 0 0 0 2px #1B2A35' : undefined,
                  }}
                />
              );
            })}
          </div>
          {/* Outside the clipped strip so it is never cut off. */}
          {tipProp && (
            <div
              role="tooltip"
              className="pointer-events-none absolute top-full z-20 mt-1 w-max max-w-[min(280px,100%)] break-words rounded border border-rule bg-panel px-2.5 py-1.5 text-[12px] text-ink shadow-sm"
              style={{
                left: `${tipCentre}%`,
                transform: `translateX(${tipCentre < 15 ? '0' : tipCentre > 85 ? '-100%' : '-50%'})`,
              }}
            >
              <div className="font-semibold">{tipProp.property_name}</div>
              <div className={TIER_TEXT[tierOf(tipProp)]}>
                {t(`tier_${tierOf(tipProp)}`)} · {fmtUSD(tipProp.building_attributes.replacement_cost_usd, lang)}
              </div>
            </div>
          )}
          </div>
        </div>

        <dl className="flex flex-wrap gap-x-6 gap-y-2">
          <Stat label={t('kpi_properties')} value={String(properties.length)} />
          {TIER_ORDER.map((tier) => (
            <Stat key={tier} label={t(`tier_${tier}`)} value={String(byTier(tier).length)} className={TIER_TEXT[tier]} />
          ))}
          <Stat label={t('kpi_at_risk')} value={fmtUSD(highValue, lang)} className="text-high" />
          <Stat label={t('kpi_capex')} value={fmtUSD(capex, lang)} />
        </dl>
      </div>
    </section>
  );
}

function Stat({ label, value, className = 'text-ink' }: { label: string; value: string; className?: string }) {
  return (
    <div>
      <dt className="text-[12px] text-muted">{label}</dt>
      <dd className={`text-xl font-semibold leading-tight ${className}`}>{value}</dd>
    </div>
  );
}
