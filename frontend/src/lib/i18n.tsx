'use client';
import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';

export type Lang = 'zh' | 'en';

const en = {
  brand_tag: 'CRE climate & insurance underwriting',
  api_live: 'Backend connected',
  api_offline: 'Offline demo',
  api_checking: 'Checking backend',
  open_memo: "Preview this property's appendix",
  memo_disabled: 'This property has not been assessed yet',
  demo_banner:
    'Showing built-in demo data. The site data is illustrative, not looked up from real map layers, so these scores do not describe the real buildings. Upload a CSV to run a real assessment.',
  upload_title: 'Upload property list',
  upload_hint: 'CSV, one address per row, up to 500. Rows with both lat and lng filled in skip the address lookup, which is the slowest step.',
  analyzing: 'Assessing…',
  upload_failed: 'CSV assessment failed: {msg}',
  dismiss: 'Dismiss',
  filter_all: 'All',
  list_filter: 'Filter by friction tier',
  tier_HIGH: 'High friction',
  tier_ELEVATED: 'Elevated',
  tier_LOW: 'Low',
  tier_PENDING: 'Not assessed',
  filter_HIGH: 'High',
  filter_ELEVATED: 'Elevated',
  filter_LOW: 'Low',
  filter_PENDING: 'Not assessed',
  list_count: '{n} of {total} properties',
  composite: 'Composite',
  insufficient: 'Insufficient data',
  year_unknown: 'Year unknown',
  built_in: 'built {year}',
  overview_bar: 'Replacement value by insurance friction',
  overview_bar_hint: 'Each segment is one property, sized by replacement cost',
  kpi_properties: 'Properties',
  kpi_at_risk: 'Value facing high friction',
  kpi_capex: 'Mitigation budget',
  friction: 'Insurance friction',
  premium: 'Estimated premium multiple',
  replacement: 'Replacement cost',
  not_provided: 'Not provided',
  scores_title: 'Physical risk scores',
  scores_hint: 'Ticks mark the tier thresholds',
  flood: 'Flood & ponding',
  wildfire: 'Wildfire & spread',
  windhail: 'Wind & hail',
  capex_title: 'Mitigation CapEx',
  capex_budget: 'Budget {amount}',
  capex_none: 'All three scores are below 50, so no mitigation is triggered.',
  sources_title: 'Data sources',
  pending_title: 'Not assessed',
  pending_body: 'Missing data does not mean low risk. Reason:',
  no_reason: 'The backend gave no reason.',
  m_flood_zone: 'FEMA flood zone',
  m_ponding: 'Ponding index',
  m_fire_class: 'Fire hazard zone',
  m_neighbor: 'Nearest building',
  m_nri: 'NRI expected-loss percentile',
  m_storm: 'Storm event density',
  no_neighbor: 'None within 1 km',
  layers_title: 'Map layers',
  layer_flood: 'FEMA flood zones',
  layer_fire: 'CAL FIRE hazard zones (LA County)',
  layer_buffer: '100 ft defensible buffer',
  zoom_to_property: 'Zoom to selected property',
  layers_show: 'Show map layers',
  layers_hide: 'Hide map layers',
  buffer_hint: 'Zoom in to see the 100 ft buffer',
  memo_demo_print: 'Demo data: site inputs are illustrative, not looked up from real map layers. These scores do not describe the real building at this address.',
  export_scope: 'Downloads cover this property only and add a map exhibit. For every property, use Portfolio report at the top of the page.',
  portfolio_export_title: 'Portfolio report ({n} properties)',
  portfolio_export_title_pending: 'Portfolio report ({n} properties, {m} not assessed)',
  portfolio_export_demo: 'Upload a CSV to download a report.',
  portfolio_export_failed: 'Portfolio report failed: {msg}. Try the download again.',
  memo_title: 'Climate & insurance due-diligence appendix',
  memo_verdict: 'Underwriting verdict',
  memo_hazards: 'Physical hazards and spatial evidence',
  memo_capex: 'Recommended mitigation',
  th_hazard: 'Hazard',
  th_score: 'Score',
  th_evidence: 'Spatial evidence',
  th_code: 'Code',
  th_action: 'Action',
  th_capex: 'CapEx',
  th_impact: 'Underwriting impact',
  memo_no_capex: 'No mitigation is triggered for this property.',
  print: 'Print this preview',
  export_word: 'Export Word',
  export_pdf: 'Export PDF',
  close: 'Close',
  export_failed: 'Export failed: {msg}. Use Print this preview to save this property as a PDF.',
  export_unsigned: 'The server no longer recognises these results (the API restarted or the data was changed). Upload the CSV again, then export.',
  memo_demo: 'PDF and Word downloads are off for demo data. Upload a CSV to get a server-issued assessment.',
  ponding_short: 'ponding {v}',
  nri_short: 'NRI P{v}',
  lang_switch: '中文',
} as const;

export type Key = keyof typeof en;

const zh: Record<Key, string> = {
  brand_tag: '商業不動產氣候與保險承保',
  api_live: '已連線後端',
  api_offline: '離線示範',
  api_checking: '檢查連線中',
  open_memo: '預覽此物業附錄',
  memo_disabled: '此物業尚未評估，無法產生附錄',
  demo_banner: '目前顯示內建示範資料：地點資料是示意值，不是從真實圖層查到的，所以分數不代表這些建物的實際風險。上傳 CSV 取得實際評估。',
  upload_title: '上傳物業清單',
  upload_hint: 'CSV 格式，每列一個地址，最多 500 筆。lat 和 lng 都有填的列會跳過地址查詢（最慢的步驟）。',
  analyzing: '評估中…',
  upload_failed: 'CSV 評估失敗：{msg}',
  dismiss: '關閉',
  filter_all: '全部',
  list_filter: '依保險阻力篩選',
  tier_HIGH: '高阻力',
  tier_ELEVATED: '中阻力',
  tier_LOW: '低阻力',
  tier_PENDING: '待評估',
  filter_HIGH: '高阻力',
  filter_ELEVATED: '中阻力',
  filter_LOW: '低阻力',
  filter_PENDING: '待評估',
  list_count: '{total} 筆中顯示 {n} 筆',
  composite: '綜合',
  insufficient: '資料不足',
  year_unknown: '年份未知',
  built_in: '{year} 年建',
  overview_bar: '依保險阻力的重置成本暴露',
  overview_bar_hint: '每一段代表一棟物業，寬度為重置成本',
  kpi_properties: '物業',
  kpi_at_risk: '高阻力資產價值',
  kpi_capex: '減災預算合計',
  friction: '保險阻力',
  premium: '預估保費倍數',
  replacement: '重置成本',
  not_provided: '未提供',
  scores_title: '物理風險分數',
  scores_hint: '刻度為阻力等級門檻',
  flood: '洪水與內澇',
  wildfire: '野火與延燒',
  windhail: '強風與冰雹',
  capex_title: '減災改造建議',
  capex_budget: '預算 {amount}',
  capex_none: '三項風險皆低於 50 分，不需額外減災改造。',
  sources_title: '資料來源',
  pending_title: '尚未評估',
  pending_body: '資料不足不代表風險低。原因：',
  no_reason: '後端未提供原因。',
  m_flood_zone: 'FEMA 洪水區',
  m_ponding: '內澇指數',
  m_fire_class: '野火分區',
  m_neighbor: '最近鄰棟',
  m_nri: 'NRI 預期損失百分位',
  m_storm: '風暴事件密度',
  no_neighbor: '1 公里內無鄰棟',
  layers_title: '地圖圖層',
  layer_flood: 'FEMA 洪水區',
  layer_fire: 'CAL FIRE 野火分區（洛杉磯郡）',
  layer_buffer: '100 英尺防火緩衝',
  zoom_to_property: '放大到選取的物業',
  layers_show: '顯示地圖圖層',
  layers_hide: '收起地圖圖層',
  buffer_hint: '放大到街區尺度才看得到 100 英尺緩衝圈',
  memo_demo_print: '示範資料：地點資料是示意值，不是從真實圖層查到的，分數不代表此地址建物的實際風險。',
  export_scope: '下載的檔案只包含這一筆物業，並附上地圖。要下載全部物業，請用頁面頂端的「整份清單報告」。',
  portfolio_export_title: '整份清單報告（{n} 筆）',
  portfolio_export_title_pending: '整份清單報告（{n} 筆，含 {m} 筆尚未評估）',
  portfolio_export_demo: '上傳 CSV 後才能下載報告。',
  portfolio_export_failed: '整份報告下載失敗：{msg}。請再試一次。',
  memo_title: '氣候與保險盡職調查附錄',
  memo_verdict: '承保結論',
  memo_hazards: '物理風險與空間依據',
  memo_capex: '減災改造建議',
  th_hazard: '風險',
  th_score: '分數',
  th_evidence: '空間依據',
  th_code: '代碼',
  th_action: '措施',
  th_capex: '預算',
  th_impact: '承保影響',
  memo_no_capex: '此物業未觸發任何減災建議。',
  print: '列印此預覽',
  export_word: '匯出 Word',
  export_pdf: '匯出 PDF',
  close: '關閉',
  export_failed: '後端匯出失敗：{msg}。可先用「列印此預覽」把這一筆存成 PDF。',
  export_unsigned: '伺服器無法確認這份結果（後端重新啟動過，或資料被修改）。請重新上傳 CSV 再匯出。',
  memo_demo: '示範資料不能下載 PDF 或 Word。請上傳 CSV 取得伺服器核發的評估結果。',
  ponding_short: '內澇 {v}',
  nri_short: 'NRI 第 {v} 百分位',
  lang_switch: 'EN',
};

const DICTS: Record<Lang, Record<Key, string>> = { en, zh };

interface LangCtx {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: Key, vars?: Record<string, string | number>) => string;
}

const Ctx = createContext<LangCtx | null>(null);
const STORAGE_KEY = 'propshield.lang';

export function LangProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>('zh');

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === 'en' || saved === 'zh') setLangState(saved);
    } catch {
      /* storage unavailable: keep default */
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-Hant' : 'en';
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      window.localStorage.setItem(STORAGE_KEY, l);
    } catch {
      /* ignore */
    }
  }, []);

  const t = useCallback(
    (key: Key, vars?: Record<string, string | number>) => {
      let s = DICTS[lang][key] ?? en[key];
      if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, String(v));
      return s;
    },
    [lang]
  );

  return <Ctx.Provider value={{ lang, setLang, t }}>{children}</Ctx.Provider>;
}

export function useLang(): LangCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error('useLang must be used inside <LangProvider>');
  return c;
}
