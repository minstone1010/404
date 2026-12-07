import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Button, fmt, PageHeader } from '../components/ui';
import {
  dateRange, downloadMonthlyReport, draftMonthlyReport, fetchMonthlyReport, koreanMonth,
  monthOffset, reportDate, sectionLabels, sourceLabels, yearMonth,
  type MonthlyDraft, type MonthlyReport, type ReportRow, type ReportSection, type ReportSource,
} from '../lib/monthlyReport';
import './monthly-report.css';

const sections = Object.entries(sectionLabels) as [ReportSection, string][];
const initialSections: Record<ReportSection, boolean> = {
  summary: true, topics: true, causes: true, departments: true, recurring: true,
};

function signed(value: number) {
  return `${value > 0 ? '+' : ''}${fmt(value)}`;
}

function changeLabel(row: Pick<ReportRow, 'delta' | 'percent'>) {
  if (row.delta === null) return '—';
  if (row.percent === null) return row.delta > 0 ? `+${fmt(row.delta)}건 (신규)` : '0건';
  return `${signed(row.delta)}건 (${row.percent > 0 ? '+' : ''}${row.percent.toFixed(1)}%)`;
}

function PaperSection({ number, title, children }: {
  number: number; title: string; children: ReactNode;
}) {
  return (
    <section className="monthly-paper__section">
      <h3><span>{number}</span> {title}</h3>
      {children}
    </section>
  );
}

function FigureTable({ rows, report }: { rows: ReportRow[]; report: MonthlyReport }) {
  if (!rows.length) return <p className="monthly-muted">집계된 자료가 없습니다.</p>;
  return (
    <div className="monthly-table-wrap">
      <table className="monthly-table">
        <thead>
          <tr>
            <th scope="col">항목</th>
            {report.comparison && <th scope="col">{yearMonth(report.comparison.month)}</th>}
            <th scope="col">{yearMonth(report.current.month)}</th>
            {report.comparison && <th scope="col">증감</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map(row => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              {report.comparison && <td>{row.previous === null ? '—' : fmt(row.previous)}</td>}
              <td>{fmt(row.current)}</td>
              {report.comparison && <td className={row.delta && row.delta > 0 ? 'monthly-increase' : undefined}>{changeLabel(row)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Paragraphs({ text }: { text: string }) {
  const lines = text.split('\n').filter(line => line.trim());
  return lines.length ? (
    <ul className="monthly-paper__bullets">
      {lines.map((line, index) => <li key={index}>{line.trim().replace(/^[•·-]\s*/, '')}</li>)}
    </ul>
  ) : <p className="monthly-muted">작성된 문장이 없습니다.</p>;
}

function ReportPaper({ report, include, summary, suggestions }: {
  report: MonthlyReport;
  include: Record<ReportSection, boolean>;
  summary: string;
  suggestions: string;
}) {
  const { current, comparison } = report;
  const order = sections.filter(([key]) => include[key]).map(([key]) => key);
  const number = (key: ReportSection) => order.indexOf(key) + 1;
  const departments = report.departments.filter(row => row.current > 0);
  const max = Math.max(1, ...departments.map(row => row.current));
  return (
    <article className="monthly-paper" aria-label="월간 보고서 미리 보기">
      <div className="monthly-paper__meta">
        <span>KORAIL · VOC 업무 자동화</span>
        <span>{reportDate(report.preparedAt)} 작성</span>
      </div>
      <h2>{yearMonth(current.month)} VOC 민원 보고서</h2>
      <dl className="monthly-paper__periods">
        <div><dt>기준 기간</dt><dd>{dateRange(current, report.provisional)}</dd></div>
        <div><dt>비교 기간</dt><dd>{comparison ? dateRange(comparison, report.provisional) : '선택 안 함'}</dd></div>
        <div><dt>집계 범위</dt><dd>{sourceLabels[report.source]}</dd></div>
      </dl>
      {report.provisional && <p className="monthly-paper__notice">월중 잠정 집계 · 비교 기간도 같은 시점까지 집계합니다.</p>}
      {(current.reference > 0 || Boolean(comparison?.reference)) && (
        <p className="monthly-paper__notice">과거 참고 자료를 포함한 시연용 비교입니다.</p>
      )}
      <div className="monthly-paper__totals">
        <div>
          <span>기준 월 접수</span>
          <strong>{fmt(current.received)}<small>건</small></strong>
          <span>등록 {fmt(current.registered)} · 참고 {fmt(current.reference)}</span>
        </div>
        <div>
          <span>비교 월 접수</span>
          <strong>{comparison?.received ? <>{fmt(comparison.received)}<small>건</small></> : '—'}</strong>
          {comparison && <span>{comparison.received ? `등록 ${fmt(comparison.registered)} · 참고 ${fmt(comparison.reference)}` : '비교 자료 없음'}</span>}
        </div>
        <div>
          <span>접수 증감</span>
          <strong className={report.change.delta && report.change.delta > 0 ? 'monthly-increase' : undefined}>
            {changeLabel(report.change)}
          </strong>
          <span>승인 {fmt(current.approved)}건 · 기준 월</span>
        </div>
      </div>
      {include.summary && <PaperSection number={number('summary')} title={sectionLabels.summary}><Paragraphs text={summary} /></PaperSection>}
      {include.topics && (
        <PaperSection number={number('topics')} title={sectionLabels.topics}>
          <p className="monthly-muted">접수 민원을 대표 주제로 집계한 상위 {Math.min(5, report.topics.length)}개입니다.</p>
          <FigureTable rows={report.topics.slice(0, 5)} report={report} />
        </PaperSection>
      )}
      {include.causes && (
        <PaperSection number={number('causes')} title={sectionLabels.causes}>
          <p className="monthly-muted">승인 민원 기준 · 기준 월 {fmt(current.approved)}건{comparison && ` · 비교 월 ${fmt(comparison.approved)}건`}</p>
          <FigureTable rows={report.causes} report={report} />
        </PaperSection>
      )}
      {include.departments && (
        <PaperSection number={number('departments')} title={sectionLabels.departments}>
          <p className="monthly-muted">기준 월 승인 {fmt(current.approved)}건 기준</p>
          {departments.length ? (
            <ul className="monthly-paper__bars">
              {departments.map(row => (
                <li key={row.label}>
                  <span>{row.label}</span>
                  <div className="monthly-paper__track" aria-hidden="true">
                    <i style={{ width: `${row.current / max * 100}%` }} />
                  </div>
                  <strong>{fmt(row.current)}건</strong>
                </li>
              ))}
            </ul>
          ) : <p className="monthly-muted">승인된 부서 집계가 없습니다.</p>}
        </PaperSection>
      )}
      {include.recurring && (
        <PaperSection number={number('recurring')} title={sectionLabels.recurring}>
          <p className="monthly-muted">기준 월과 최근 2개년 중 같은 달에 모두 나타난 주제입니다.</p>
          {report.recurring.length ? (
            <ul className="monthly-paper__bullets">
              {report.recurring.map(row => (
                <li key={row.label}><b>{row.label}</b> {fmt(row.current)}건 <span className="monthly-muted">· {row.history.map(item => `${item.year}년 ${fmt(item.count)}건`).join(' · ')}</span></li>
              ))}
            </ul>
          ) : <p className="monthly-muted">비교할 같은 달의 반복 기록이 없습니다.</p>}
          {suggestions.trim() && <><h4>점검 제안</h4><Paragraphs text={suggestions} /></>}
        </PaperSection>
      )}
    </article>
  );
}

interface Options {
  month: string;
  comparison: 'lastYear' | 'previous' | 'custom' | 'none';
  custom: string;
  source: ReportSource;
}

type Content = { key: string; report: MonthlyReport } & (
  { draftStatus: 'ready'; draft: MonthlyDraft } |
  { draftStatus: 'writing' | 'empty' | 'error' }
);

function MonthSelect({ label, value, max, min, onChange }: {
  label: string; value: string; max: string; min: string; onChange: (month: string) => void;
}) {
  const [firstYear, firstMonth] = min.split('-').map(Number);
  const [lastYear, lastMonth] = max.split('-').map(Number);
  const count = (lastYear - firstYear) * 12 + lastMonth - firstMonth + 1;
  return (
    <label>{label}
      <select className="input" value={value} onChange={event => onChange(event.target.value)}>
        {!value && <option value="" disabled>월 선택</option>}
        {Array.from({ length: count }, (_, index) => monthOffset(max, -index)).map(month => (
          <option key={month} value={month}>{yearMonth(month)}</option>
        ))}
      </select>
    </label>
  );
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : '요청을 완료하지 못했습니다.';
}

export function MonthlyReportPage() {
  const currentMonth = koreanMonth();
  const [options, setOptions] = useState<Options>(() => ({
    month: monthOffset(currentMonth, -1), comparison: 'lastYear', custom: '', source: 'preview',
  }));
  const [include, setInclude] = useState(initialSections);
  const [content, setContent] = useState<Content>();
  const [load, setLoad] = useState(0);
  const [error, setError] = useState<{ key: string; text: string }>();
  const [exportError, setExportError] = useState<{ key: string; text: string }>();
  const [exporting, setExporting] = useState(false);

  const { month, comparison, custom, source } = options;
  const compare = comparison === 'lastYear' ? monthOffset(month, -12)
    : comparison === 'previous' ? monthOffset(month, -1) : comparison === 'custom' ? custom : '';
  const issue = comparison === 'custom' && !compare ? '비교할 월을 선택하세요.'
    : compare && compare >= month ? '비교 기간은 기준 월보다 이전이어야 합니다.' : '';
  const key = `${month}/${compare}/${source}/${load}`;
  const currentContent = content?.key === key && !issue ? content : undefined;
  const report = currentContent?.report;
  const generating = currentContent?.draftStatus === 'writing';
  const draft = currentContent?.draftStatus === 'ready' ? currentContent.draft : undefined;
  const summary = draft?.summary.join('\n') ?? report?.facts.slice(0, 3).join('\n') ?? '';
  const suggestions = draft?.suggestions.join('\n') ?? '';

  useEffect(() => {
    if (issue) return;
    const controller = new AbortController();
    const { signal } = controller;

    async function loadReport() {
      let figures: MonthlyReport;
      try {
        figures = await fetchMonthlyReport(month, compare, source, signal);
      } catch (cause) {
        if (!signal.aborted) setError({ key, text: errorText(cause) });
        return;
      }
      if (signal.aborted) return;
      const hasReceipts = figures.current.received > 0;
      setContent({ key, report: figures, draftStatus: hasReceipts ? 'writing' : 'empty' });
      if (!hasReceipts) return;

      try {
        const { report: updated, draft } = await draftMonthlyReport(month, compare, source, signal);
        if (signal.aborted) return;
        setContent({ key, report: updated, draftStatus: 'ready', draft });
      } catch {
        if (!signal.aborted) setContent({ key, report: figures, draftStatus: 'error' });
      }
    }

    void loadReport();
    return () => controller.abort();
  }, [month, compare, source, issue, key]);

  function select(next: Partial<Options>) {
    setLoad(value => value + 1);
    setOptions(previous => ({ ...previous, ...next }));
  }

  async function saveExcel() {
    if (!report || exporting) return;
    setExporting(true);
    setExportError(undefined);
    try {
      await downloadMonthlyReport(report, include, summary, suggestions);
    } catch {
      setExportError({ key, text: '엑셀을 저장하지 못했습니다. 다시 시도하세요.' });
    } finally {
      setExporting(false);
    }
  }

  function savePdf() {
    if (!report) return;
    const title = document.title;
    document.title = `${report.current.month} VOC 민원 보고서`;
    try { window.print(); }
    finally { document.title = title; }
  }

  const errorMessage = error?.key === key ? error.text : '';
  return (
    <main className="page monthly-page">
      <div className="monthly-page__header">
        <PageHeader
          title="월간 보고서 만들기"
          desc="비교할 기간과 항목을 고르고, 작성한 보고서를 미리 본 뒤 저장하세요."
        />
        <Link className="btn monthly-back" to="/stats">← 통계로</Link>
      </div>
      <div className="monthly-workspace">
        <div className="monthly-preview">
          {report ? <ReportPaper report={report} include={include} summary={summary} suggestions={suggestions} /> : (
            <div className="monthly-placeholder" role={issue || errorMessage ? 'alert' : 'status'}>
              <h2>{yearMonth(month)} VOC 민원 보고서</h2>
              <p>{issue || errorMessage || '보고서 집계를 불러오는 중입니다.'}</p>
              {errorMessage && !issue && <Button variant="secondary" onClick={() => setLoad(value => value + 1)}>다시 시도</Button>}
            </div>
          )}
        </div>
        <aside className="card monthly-settings" aria-labelledby="monthly-settings-title">
          <h2 id="monthly-settings-title">보고서 설정</h2>
          <div className="monthly-settings__fields">
            <MonthSelect label="기준 기간" value={month} min="2001-01" max={currentMonth}
              onChange={value => select({ month: value, custom: custom && custom < value ? custom : '' })} />
            <label>비교 기간
              <select className="input" value={comparison} onChange={event => select({ comparison: event.target.value as Options['comparison'] })}>
                <option value="lastYear">{yearMonth(monthOffset(month, -12))} (전년 같은 달)</option>
                <option value="previous">{yearMonth(monthOffset(month, -1))} (전월)</option>
                <option value="custom">직접 선택</option>
                <option value="none">비교 없이 작성</option>
              </select>
            </label>
            {comparison === 'custom' && <MonthSelect label="비교할 월" value={custom}
              min="2000-01" max={monthOffset(month, -1)} onChange={value => select({ custom: value })} />}
            <label>집계 자료
              <select className="input" value={source} onChange={event => select({ source: event.target.value as ReportSource })}>
                {Object.entries(sourceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>
          <fieldset className="monthly-settings__sections">
            <legend>들어갈 항목</legend>
            {sections.map(([id, label]) => (
              <label key={id}><input type="checkbox" checked={include[id]} onChange={event => {
                const checked = event.target.checked;
                setInclude(previous => ({ ...previous, [id]: checked }));
              }} />{label}</label>
            ))}
          </fieldset>
          {generating && <p className="monthly-settings__hint" role="status">Qwen3가 보고서 초안을 작성 중이에요…</p>}
          {currentContent?.draftStatus === 'empty' && <p className="monthly-settings__hint" role="status">선택한 기준 월에 접수 자료가 없습니다.</p>}
          {currentContent?.draftStatus === 'error' && <p role="alert" className="monthly-error">초안을 불러오지 못해 집계와 기본 요약을 표시했어요.</p>}
          {exportError?.key === key && <p role="alert" className="monthly-error">{exportError.text}</p>}
          <div className="monthly-settings__exports">
            <Button fill variant="secondary" disabled={!report || exporting || generating} onClick={() => void saveExcel()}>
              {exporting ? '엑셀 준비 중…' : 'Excel로 저장'}
            </Button>
            <Button fill disabled={!report || generating} onClick={savePdf}>PDF로 만들기</Button>
          </div>
        </aside>
      </div>
    </main>
  );
}
