import { PortfolioAnalysisResponse, PropertyAssessment, RequestMetadata } from '@/types/propshield';

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, '') || 'http://127.0.0.1:8000';

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data?.detail === 'string') return data.detail;
    if (Array.isArray(data?.detail)) {
      return data.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join('; ');
    }
    return data?.message || `HTTP ${res.status} ${res.statusText}`;
  } catch {
    return `HTTP ${res.status} ${res.statusText}`;
  }
}

export async function checkBackendHealth(): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3000);
    const res = await fetch(`${API_BASE_URL}/health`, { method: 'GET', signal: controller.signal });
    clearTimeout(timer);
    return res.ok;
  } catch {
    return false;
  }
}

export async function analyzePortfolioCsv(
  file: File,
  portfolioName?: string
): Promise<PortfolioAnalysisResponse> {
  const formData = new FormData();
  formData.append('file', file);
  if (portfolioName) formData.append('portfolio_name', portfolioName);

  const res = await fetch(`${API_BASE_URL}/api/analyze-portfolio`, {
    method: 'POST',
    body: formData,
  });
  if (!res.ok) throw new ApiError(res.status, await parseErrorDetail(res));

  const data: PortfolioAnalysisResponse = await res.json();
  if (!data || !Array.isArray(data.properties)) {
    throw new ApiError(500, '後端回傳格式不符合 schema.json 契約（缺少 properties 陣列）');
  }
  return data;
}

/**
 * Download the server-rendered appendix for one or more properties. Each
 * property must be exactly as the API returned it (it carries the server's
 * signature); a multi-property export adds a portfolio summary page.
 */
export async function exportDueDiligenceReport(
  properties: PropertyAssessment[],
  metadata: RequestMetadata,
  format: 'pdf' | 'docx' = 'pdf'
): Promise<void> {
  if (properties.length === 0) throw new ApiError(400, 'No properties to export');
  // Backend expects its Portfolio model (extra fields forbidden); format is a query param.
  // The backend does not accept a map snapshot yet, so none is sent.
  const res = await fetch(`${API_BASE_URL}/api/export-dd-report?format=${format}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      request_metadata: { ...metadata, total_properties: properties.length },
      properties,
    }),
  });
  if (!res.ok) throw new ApiError(res.status, await parseErrorDetail(res));

  const blob = await res.blob();
  const safe = (x: string) => x.replace(/[^a-zA-Z0-9_-]/g, '_');
  const stem =
    properties.length === 1
      ? `${properties[0].property_id}_${safe(properties[0].property_name)}`
      : `portfolio_${safe(metadata.portfolio_name)}_${properties.length}`;
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `PropShield_DD_${stem}.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
