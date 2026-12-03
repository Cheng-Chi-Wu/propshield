/** Display helpers shared by the workstation components. */
import type { Lang } from './i18n';

export function fmtFeet(ft: number | null | undefined, noNeighbor: string): string {
  if (ft === undefined) return '—'; // no spatial data at all
  if (ft === null) return noNeighbor; // lookup completed, no neighbor in range
  return `${ft.toFixed(1)} ft`;
}

export function fmtNum(x: number | null | undefined, digits = 1): string {
  if (x === null || x === undefined) return '—';
  return Number.isInteger(x) ? String(x) : x.toFixed(digits);
}

export function fmtUSD(x: number | null | undefined, lang: Lang, compact = true): string {
  if (x === null || x === undefined) return '—';
  return new Intl.NumberFormat(lang === 'zh' ? 'zh-TW' : 'en-US', {
    style: 'currency',
    currency: 'USD',
    notation: compact ? 'compact' : 'standard',
    // zh compact counts in 萬 (10^4): two decimals keep US$32.95萬 equal to $329.5K.
    maximumFractionDigits: compact ? (lang === 'zh' ? 2 : 1) : 0,
  }).format(x);
}

/**
 * Short explanation of a normalized FEMA zone label. Only states what the label
 * guarantees: "X (Unshaded)" also covers reduced-risk records, so it says only
 * that the site is outside the SFHA.
 */
export function floodZoneGloss(zone: string | null | undefined, lang: Lang): string | null {
  if (!zone) return null;
  const z = zone.trim().toUpperCase();
  const zh = lang === 'zh';
  if (z === 'X (UNSHADED)') return zh ? 'X 區：不在特殊洪水危害區（SFHA）內' : 'Zone X: outside the SFHA';
  if (z === 'X (SHADED)') return zh ? 'X 區（加陰影）：0.2% 年機率洪水區，不在 SFHA 內' : 'Zone X shaded: 0.2% annual chance, outside the SFHA';
  if (/^(A|AE|AH|AO|AR|A99|V|VE)$/.test(z)) return zh ? '特殊洪水危害區（SFHA，1% 年機率）' : 'Special Flood Hazard Area (1% annual chance)';
  if (z === 'D') return zh ? '洪水風險未判定' : 'Flood hazard undetermined';
  return null;
}
