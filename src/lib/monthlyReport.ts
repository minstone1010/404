import { request } from './api';

export type ReportSource = 'registered' | 'preview';
export type ReportSection = 'summary' | 'topics' | 'causes' | 'departments' | 'recurring';

interface ReportPeriod {
  month: string;
  start: string;
  endExclusive: string;
  registered: number;
  reference: number;
  received: number;
  approved: number;
}

interface Change {
  delta: number | null;
  percent: number | null;
}

export interface ReportRow extends Change {
  label: string;
  current: number;
  previous: number | null;
}

export interface MonthlyReport {
  source: ReportSource;
  preparedAt: string;
  provisional: boolean;
  current: ReportPeriod;
  comparison: ReportPeriod | null;
  change: Change;
  topics: ReportRow[];
  causes: ReportRow[];
  departments: ReportRow[];
  recurring: { label: string; current: number; history: { year: number; count: number }[] }[];
  facts: string[];
}

export interface MonthlyDraft {
  summary: string[];
  suggestions: string[];
  model: string;
}

export const sourceLabels = {
  registered: '등록 민원',
  preview: '등록 민원 + 과거 참고 (시연용)',
} satisfies Record<ReportSource, string>;

export const sectionLabels = {
  summary: '한눈에 보기',
  topics: '민원 주제별 증감',
  causes: '1차 원인별 건수',
  departments: '처리부서별 건수',
  recurring: '반복 민원과 제안',
} satisfies Record<ReportSection, string>;

export const yearMonth = (value: string) => {
  const [year, month] = value.split('-').map(Number);
  return `${year}년 ${month}월`;
};

export function reportDate(value: string) {
  return new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul',
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value));
}

export function dateRange(period: ReportPeriod, provisional: boolean) {
  if (provisional) return `${period.start.slice(0, 10)} ~ ${reportDate(period.endExclusive)} 미만`;
  const last = new Date(Date.parse(period.endExclusive) - 1).toISOString().slice(0, 10);
  return `${period.start.slice(0, 10)} ~ ${last}`;
}

export function monthOffset(month: string, offset: number) {
  const [year, number] = month.split('-').map(Number);
  return new Date(Date.UTC(year, number - 1 + offset, 1)).toISOString().slice(0, 7);
}

export function koreanMonth() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    year: 'numeric', month: '2-digit', timeZone: 'Asia/Seoul',
  }).formatToParts(new Date());
  return `${parts.find(p => p.type === 'year')?.value}-${parts.find(p => p.type === 'month')?.value}`;
}

export function fetchMonthlyReport(
  month: string, compare: string, source: ReportSource, signal: AbortSignal,
) {
  const query = new URLSearchParams({ month, source });
  if (compare) query.set('compare', compare);
  return request<MonthlyReport>(`/stats/monthly-report?${query}`, { signal });
}

export function draftMonthlyReport(
  month: string, compare: string, source: ReportSource, signal: AbortSignal,
) {
  const query = new URLSearchParams({ month, source });
  if (compare) query.set('compare', compare);
  return request<{ report: MonthlyReport; draft: MonthlyDraft }>(
    `/stats/monthly-report/draft?${query}`, { method: 'POST', signal },
  );
}

export async function downloadMonthlyReport(
  report: MonthlyReport,
  sections: Record<ReportSection, boolean>,
  summary: string,
  suggestions: string,
) {
  const { default: ExcelJS } = await import('exceljs');
  const workbook = new ExcelJS.Workbook();
  workbook.creator = 'KORAIL VOC';
  const intro = workbook.addWorksheet('보고서');
  intro.addRow([`${yearMonth(report.current.month)} VOC 민원 보고서`]);
  intro.addRow(['작성 시각 (한국시간)', reportDate(report.preparedAt)]);
  intro.addRow(['집계 범위', sourceLabels[report.source]]);
  intro.addRow(['기준 기간', dateRange(report.current, report.provisional)]);
  if (report.comparison) intro.addRow(['비교 기간', dateRange(report.comparison, report.provisional)]);
  intro.addRow(['구분', '전체 접수', '등록 민원', '과거 참고', '승인 민원']);
  for (const period of [report.current, report.comparison]) {
    if (period) intro.addRow([yearMonth(period.month), period.received, period.registered, period.reference, period.approved]);
  }
  if (report.provisional) intro.addRow(['월중 잠정 집계']);
  if (sections.summary) {
    intro.addRow([]);
    intro.addRow([sectionLabels.summary]);
    for (const line of summary.split('\n').filter(line => line.trim())) intro.addRow([line]);
  }
  if (sections.recurring) {
    const sheet = workbook.addWorksheet(sectionLabels.recurring);
    sheet.addRow(['주제', '기준 월 건수', '과거 같은 달 건수']);
    for (const row of report.recurring) {
      sheet.addRow([row.label, row.current, row.history.map(item => `${item.year}년 ${item.count}건`).join(' · ')]);
    }
    sheet.addRow([]);
    sheet.addRow(['점검 제안']);
    for (const line of suggestions.split('\n').filter(line => line.trim())) sheet.addRow([line]);
  }
  for (const key of ['topics', 'causes', 'departments'] as const) {
    if (!sections[key]) continue;
    const sheet = workbook.addWorksheet(sectionLabels[key]);
    sheet.addRow(['구분', yearMonth(report.current.month), report.comparison ? yearMonth(report.comparison.month) : '비교 기간 없음', '증감 건수', '증감률 (%)']);
    for (const row of report[key]) {
      sheet.addRow([row.label, row.current, row.previous, row.delta, row.percent]);
    }
    if (key !== 'topics') sheet.addRow(['승인된 민원 기준', report.current.approved, report.comparison?.approved]);
  }
  workbook.eachSheet(sheet => {
    sheet.getRow(1).font = { bold: true, color: { argb: 'FF1767B9' } };
    sheet.columns.forEach((column, index) => { column.width = index === 0 ? 54 : 28; });
    sheet.getColumn(1).alignment = { wrapText: true };
  });

  const buffer = await workbook.xlsx.writeBuffer();
  const file = new Blob([buffer], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const url = URL.createObjectURL(file);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `${report.current.month}_VOC_민원_보고서.xlsx`;
  document.body.append(anchor);
  try { anchor.click(); }
  finally {
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
}
