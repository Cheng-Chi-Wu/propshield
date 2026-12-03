/**
 * Chinese rendering of the English strings produced by risk_engine.py and the
 * backend. Only exact engine phrasings are translated; anything unrecognised
 * (e.g. the hand-written demo data) is shown verbatim rather than guessed.
 */
import type { Lang } from './i18n';
import type { InsuranceFrictionTier, PropertyAssessment } from '@/types/propshield';

const TIER_ZH: Record<InsuranceFrictionTier, string> = { HIGH: '高阻力', ELEVATED: '中阻力', LOW: '低阻力' };
const tz = (t: string) => TIER_ZH[t as InsuranceFrictionTier] ?? t;

const ACTIONS: [prefix: string, zh: string][] = [
  ['Install deployable flood barriers', '於一樓出入口、卸貨門與車庫開口安裝可拆式防洪閘門。'],
  ['Add automatic sump pumps', '為地下空間加裝附備援電池的自動抽水泵與逆止閥。'],
  ['Install 1/8-inch metal mesh', '安裝 1/8 英吋金屬網防火星通風口，並清出建物周邊 0–5 英尺不可燃區。'],
  ['Upgrade to a Class A fire-rated roof', '升級為 Class A 防火屋頂。'],
];

export function actionText(text: string, lang: Lang): string {
  if (lang === 'en') return text;
  if (text.startsWith('Elevate MEP equipment')) {
    return text.includes('no BFE')
      ? '將機電設備（配電盤、空調、熱水器）墊高至設計洪水高程以上至少 1 英尺；目前無 BFE 資料，需先以高程證明（Elevation Certificate）或現場測量確立。'
      : '將機電設備（配電盤、空調、熱水器）墊高至基準洪水高程（BFE）以上至少 1 英尺。';
  }
  return ACTIONS.find(([p]) => text.startsWith(p))?.[1] ?? text;
}

const SFHA_NOTE_EN = 'If the loan carries a mandatory flood insurance requirement';
const CA_NOTE_EN = 'May support a California Safer from Wildfires discount';
const SFHA_NOTE_ZH = '若貸款附有強制洪水保險要求，減災不會免除該要求；經驗證的防洪工程可能依保險公司標準降低保費。';
const CA_NOTE_ZH = '工程完成並經驗證、且保險公司適用該方案時，可能符合加州 Safer from Wildfires 折扣。';

const IMPACT_RE =
  /^Modeled (flood|wildfire) score (\d+) -> (\d+) \(([^)]*)\); overall tier (?:stays (\w+)|(\w+) -> (\w+))\.(.*)$/;

/**
 * An action's underwriting impact split into the score change (`main`) and the
 * program notes appended to it (`notes`), so a list of actions can show each
 * note once. Text the engine did not produce is returned whole as `main`.
 */
export function impactParts(text: string, lang: Lang): { main: string; notes: string[] } {
  const m = text.match(IMPACT_RE);
  if (!m) return { main: text, notes: [] };
  const rest = m[8].trim();
  if (lang === 'en') {
    const main = text.slice(0, text.length - m[8].length).replace(/ -> /g, ' → ');
    return { main, notes: rest ? [rest] : [] };
  }
  const notes = [rest.includes(SFHA_NOTE_EN) ? SFHA_NOTE_ZH : '', rest.includes(CA_NOTE_EN) ? CA_NOTE_ZH : ''].filter(Boolean);
  if (rest && notes.length === 0) notes.push(rest); // unknown note: shown untranslated rather than dropped
  return { main: impactText(text.slice(0, text.length - m[8].length), lang), notes };
}

export function impactText(text: string, lang: Lang): string {
  if (lang === 'en') return text.replace(/ -> /g, ' → ');
  const m = text.match(IMPACT_RE);
  if (!m) return text;
  const [, hz, from, to, peril, stays, oFrom, oTo, rest] = m;
  const hazard = hz === 'flood' ? '洪水' : '野火';
  let perilZh = peril;
  if (peril.startsWith('SFHA floor')) perilZh = '受 SFHA 下限限制，洪水區不變';
  else if (peril.startsWith('peril stays ')) perilZh = `維持${tz(peril.slice(12))}`;
  else {
    const pm = peril.match(/^peril (\w+) -> (\w+)$/);
    if (pm) perilZh = `${tz(pm[1])} → ${tz(pm[2])}`;
  }
  const overall = stays ? `維持${tz(stays)}` : `${tz(oFrom)} → ${tz(oTo)}`;
  const notes = [rest.includes(SFHA_NOTE_EN) ? SFHA_NOTE_ZH : '', rest.includes(CA_NOTE_EN) ? CA_NOTE_ZH : '']
    .filter(Boolean)
    .join('');
  return `模型估計${hazard}分數 ${from} → ${to}（${perilZh}）；整體保險阻力${overall}。${notes}`;
}

const PREMIUM_ZH: Record<string, string> = {
  '1.0x - 1.2x (Standard Market)': '1.0–1.2 倍（一般市場可承保）',
  '1.5x - 2.5x (Standard Market, Higher Deductible)': '1.5–2.5 倍（一般市場，自負額提高）',
  '2.2x - 3.0x (E&S / FAIR Plan Likely)': '2.2–3.0 倍（可能需轉向 E&S 或 FAIR Plan）',
};

export function premiumText(text: string, lang: Lang): string {
  return lang === 'en' ? text : PREMIUM_ZH[text] ?? text;
}

export function warningText(text: string, lang: Lang): string {
  if (lang === 'en') return text;
  let m = text.match(/^Building inputs required by the scoring engine are missing: (.*)$/);
  if (m) return `評分所需的建物資料缺漏：${m[1]}`;
  if (/layer was only prepared for bbox|does not cover this point|No DEM tile covers/.test(text))
    return '此地點不在已下載的空間圖層範圍內，請先下載該區域的圖層。';
  m = text.match(/^Scoring input not recognized by risk_engine: (.*)$/);
  if (m) return `評分引擎無法辨識的輸入：${m[1]}`;
  if (text.startsWith('Address has no unique Census match')) return '此地址在 Census 查無唯一結果，請在 CSV 提供座標。';
  if (text.startsWith('Census geocoding unavailable')) return 'Census 地理編碼服務暫時無法使用，請稍後再試或提供座標。';
  return text;
}

const FIRE_ZH: Record<string, string> = {
  'Very High': '極高',
  High: '高',
  Moderate: '中',
  Low: '低',
  'Very Low': '極低',
  'Outside FHSZ': '不在野火分區內',
  'Non-burnable': '不可燃',
  Water: '水域',
};

export function fireClassText(text: string | undefined, lang: Lang): string {
  if (!text) return '—';
  if (lang === 'en') return text;
  const base = text.replace(/\s*\((FHSZ|WHP)\)$/i, '');
  return FIRE_ZH[base] ?? text;
}

const PROVENANCE_ZH: Record<string, string> = {
  geocoding: '地理編碼',
  spatial: '空間資料',
  layers: '圖層',
  scoring: '評分',
};

export function provenanceKey(key: string, lang: Lang): string {
  return lang === 'en' ? key : PROVENANCE_ZH[key] ?? key;
}

/** Program notes (mandatory flood insurance, Safer from Wildfires) once each, in action order. */
export function uniqueNotes(property: PropertyAssessment, lang: Lang): string[] {
  const seen: string[] = [];
  for (const a of property.capex_mitigation_actions)
    for (const n of impactParts(a.underwriting_impact ?? '', lang).notes) if (!seen.includes(n)) seen.push(n);
  return seen;
}
