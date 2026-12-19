import type {
  Batch,
  Complaint,
  DepartmentRecords,
  DepartmentSummary,
  HistoryEvent,
  SimilarResult,
  Statistics,
  SeasonalReport,
  SourcePage,
  IntakeSummary,
  InboxPage,
  InboxStatus,
} from '../types';
import catalog from '../../config/voc_catalog.json';

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`;
  if (value !== null && typeof value === 'object')
    return `{${Object.entries(value)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
      .map(([k, v]) => `${JSON.stringify(k)}:${stableJson(v)}`)
      .join(',')}}`;
  return JSON.stringify(value);
}
let expectedCatalogHash: Promise<string> | undefined;

export class ReviewerAuthError extends Error {}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = sessionStorage.getItem('vocReviewToken');
  const timeout = !init?.signal && (!init?.method || init.method === 'GET')
    ? new AbortController()
    : undefined;
  const timer = timeout && window.setTimeout(() => timeout.abort(), 10_000);
  try {
    const response = await fetch(`/api${path}`, {
      ...init,
      signal: init?.signal ?? timeout?.signal,
      headers: { ...(token ? { 'X-Review-Token': token } : {}), ...init?.headers },
    });
    const body = await response.json().catch((error: unknown) => {
      if (!(error instanceof SyntaxError)) throw error;
      if ([502, 503, 504].includes(response.status)) {
        throw new Error('백엔드 서버에 연결할 수 없습니다. 서버를 확인한 뒤 다시 연결해 주세요.');
      }
      throw new Error(`서버 응답을 읽을 수 없습니다 (HTTP ${response.status}).`);
    });
    if (response.status === 401) throw new ReviewerAuthError(body?.detail || "검토자 토큰을 확인하세요.");
    if (!response.ok) {
      throw new Error(
        typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? body),
      );
    }
    return body as T;
  } catch (error) {
    if (timeout?.signal.aborted) {
      throw new Error('서버 응답을 10초 동안 받지 못했습니다. 다시 시도해 주세요.');
    }
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}
const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  catalog: async () => {
    const value = await request<{ version: string; hash: string }>('/catalog');
    expectedCatalogHash ??= crypto.subtle
      .digest('SHA-256', new TextEncoder().encode(stableJson(catalog)))
      .then((bytes) =>
        Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, '0')).join(''),
      );
    if ((await expectedCatalogHash) !== value.hash)
      throw new Error('서버와 화면의 분류 기준이 다릅니다. 같은 버전의 설정으로 다시 빌드하세요.');
    return value;
  },
  batches: () => request<Batch[]>('/batches'),
  intakeSummary: () => request<IntakeSummary>('/intake/summary'),
  sourcePage: (id: string, page: number) =>
    request<SourcePage>(`/batches/${encodeURIComponent(id)}/records?page=${page}&pageSize=50`),
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    form.append('useExcelReference', 'false');
    return request<Batch>('/batches', { method: 'POST', body: form });
  },
  seed: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ accepted: boolean }>('/reference-cases', {
      method: 'POST',
      body: form,
    });
  },
  analyze: (id: string, receiptNos?: string[]) =>
    request<Batch>(`/batches/${id}/analyze`, json('POST', { withSimilarity: true, receiptNos })),
  inbox: (page: number, status: InboxStatus, dept: string, query: string) =>
    request<InboxPage>(
      `/review/inbox?${new URLSearchParams({
        page: String(page),
        pageSize: '50',
        status,
        dept,
        query,
      })}`,
    ),
  progress: (id: string) => request<Batch>(`/batches/${encodeURIComponent(id)}/progress`),
  stopBatch: (id: string) => request<Batch>(`/batches/${id}/stop`, { method: 'POST' }),
  resetInbox: () => request<{ status: 'reset' }>('/review/reset', { method: 'POST' }),
  complaints: async () => {
    const items: Complaint[] = [];
    for (let page = 1; ; page += 1) {
      const result = await request<{ items: Complaint[]; total: number }>(
        `/review/complaints?page=${page}&pageSize=200`,
      );
      items.push(...result.items);
      if (items.length >= result.total) return items;
    }
  },
  original: (id: string) =>
    request<NonNullable<Complaint['original']>>(
      `/review/complaints/${encodeURIComponent(id)}/original`,
    ),
  save: (
    c: Complaint,
    classification: Record<string, string> = {},
    confirmations: string[] = [],
    comment = '',
  ) =>
    request<Complaint>(
      `/review/complaints/${encodeURIComponent(c.id)}`,
      json('PATCH', {
        expectedReviewVersion: c.reviewVersion,
        classification,
        confirmations,
        comment,
      }),
    ),
  approve: (items: Complaint[]) =>
    request<Complaint[]>(
      '/review/approve',
      json('POST', {
        items: items.map((c) => ({ id: c.id, expectedReviewVersion: c.reviewVersion })),
      }),
    ),
  transition: (c: Complaint, action: 'hold' | 'reopen', reason: string) =>
    request<Complaint>(
      `/review/complaints/${encodeURIComponent(c.id)}/${action}`,
      json('POST', { expectedReviewVersion: c.reviewVersion, reason }),
    ),
  adopt: (c: Complaint) =>
    request<Complaint>(
      `/review/complaints/${encodeURIComponent(c.id)}/adopt`,
      json('POST', { expectedReviewVersion: c.reviewVersion, analysisId: c.latestAnalysisId }),
    ),
  recommendation: (id: string) =>
    request<{
      recommendation: NonNullable<Complaint['recommendation']>;
      similarCases: SimilarResult;
    }>(`/review/complaints/${encodeURIComponent(id)}/recommendation`),
  departments: () => request<DepartmentSummary[]>('/review/departments?summary=true'),
  departmentRecords: (dept: string, page?: number) =>
    request<DepartmentRecords>(
      `/review/departments/${encodeURIComponent(dept)}/records${page == null ? '' : `?page=${page}`}`,
    ),
  history: () => request<HistoryEvent[]>('/review/history'),
  deliveries: () =>
    request<{ id: string; status: string; dept: string; count: number; at: string }[]>(
      '/review/deliveries',
    ),
  resolveDelivery: (id: string, status: string, reason: string) =>
    request(`/review/deliveries/${id}/resolve`, json('POST', { status, reason })),
  seasonalStats: () => request<SeasonalReport>("/stats/seasonal"),
  stats: (start: string, end: string, scope: string) =>
    request<Statistics>(`/stats?start=${start}&end=${end}&scope=${scope}`),
  send: (metadata: unknown, attachment: Blob, fileName: string) => {
    const form = new FormData();
    form.append('metadata', JSON.stringify(metadata));
    form.append('attachment', attachment, fileName);
    return request<{ status: string; sentAt: string }>('/review/mail/send', {
      method: 'POST',
      body: form,
    });
  },
};
