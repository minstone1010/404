// [AI] Codex(OpenAI), 2026-12-07. 민원 분석 최종 HTML 디자인 적용. 기록부 #28
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, fmt } from '../components/ui';
import { SEASONS, type Season } from '../data/seasons';
import { RESPONSE_GUIDES } from '../data/responseGuides';
import { api } from '../lib/api';
import type { SeasonalReport } from '../types';
import { ChangeTopics, MonthDetail } from './insight/AnalysisExtras';
import { ExportButton } from './insight/ExportButton';
import './insight.css';

const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);
const RECURRING_THRESHOLD = 20;

interface Topic {
  name: string;
  counts: number[];
  total: number;
}

export interface Summary {
  year: number;
  counts: number[];
  total: number;
  topics: Topic[];
}

function summarize(data: SeasonalReport, year: number): Summary | undefined {
  if (!data.years.includes(year)) return undefined;
  const counts = Array<number>(12).fill(0);
  const topics = new Map<string, Topic>();
  for (const cell of data.cells) {
    if (!cell.month.startsWith(`${year}-`)) continue;
    const month = Number(cell.month.slice(5)) - 1;
    const topic = topics.get(cell.topic) ?? { name: cell.topic, counts: Array<number>(12).fill(0), total: 0 };
    topic.counts[month] += cell.n;
    topic.total += cell.n;
    counts[month] += cell.n;
    topics.set(topic.name, topic);
  }
  return {
    year, counts, total: counts.reduce((sum, n) => sum + n, 0),
    topics: [...topics.values()].sort((a, b) => b.total - a.total || a.name.localeCompare(b.name, 'ko')),
  };
}

function seasonMonths(season: Season) {
  const start = Number(season.start.slice(5, 7));
  const end = Number(season.end.slice(5, 7));
  return MONTHS.filter(month => month >= start && month <= end);
}

function monthLabel(months: number[]) {
  return months.length === 1 ? `${months[0]}월` : `${months[0]}~${months[months.length - 1]}월`;
}

function analyzeSeason(summary: Summary, season: Season) {
  const months = seasonMonths(season);
  const topics = summary.topics.map(topic => {
    const count = months.reduce((sum, m) => sum + topic.counts[m - 1], 0);
    const average = topic.total / 12;
    return { name: topic.name, count, increase: average > 0 ? (count / months.length / average - 1) * 100 : null };
  });
  const topIncrease = [...topics].filter(t => t.increase !== null)
    .sort((a, b) => b.increase! - a.increase! || b.count - a.count || a.name.localeCompare(b.name, 'ko'))[0];
  const count = months.reduce((sum, m) => sum + summary.counts[m - 1], 0);
  return {
    months, count, topIncrease,
    multiple: summary.total > 0 ? count / months.length / (summary.total / 12) : null,
    topFive: topics.filter(t => t.count > 0)
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'ko')).slice(0, 5),
  };
}

function percent(count: number, total: number) {
  return total > 0 ? `${(count / total * 100).toFixed(1)}%` : '자료 없음';
}

function changeLabel(value: number | null, decimals = 0) {
  if (value === null) return '자료 없음';
  const rounded = decimals ? Number(value.toFixed(decimals)) : Math.round(value);
  return `${rounded >= 0 ? '▲' : '▼'} ${decimals ? Math.abs(rounded).toFixed(decimals) : Math.abs(rounded)}%`;
}

function currentDay() {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date());
  const part = (type: string) => parts.find(value => value.type === type)!.value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

function daysUntil(start: string, today: string) {
  return Math.round((Date.parse(`${start}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000);
}

function dateRange(season: Season) {
  const date = (value: string) => value.split('-').map(Number).join('.');
  const end = season.start.slice(0, 4) === season.end.slice(0, 4)
    ? season.end.slice(5).split('-').map(Number).join('.') : date(season.end);
  return `${date(season.start)} – ${end}`;
}

function IncreaseBadge({ value, decimals = 0 }: { value: number | null; decimals?: number }) {
  return <span className={`insight-change ${value !== null && value < 0 ? 'insight-change--down' : 'insight-change--up'}`}>{changeLabel(value, decimals)}</span>;
}

function notificationKey(season: Season) {
  return `voc-insight-dismissed:${season.id}:${season.start}`;
}

function isNotificationDismissed(season: Season) {
  try { return localStorage.getItem(notificationKey(season)) === 'true'; }
  catch { return false; }
}

function TrendChart({ summary, previous, selectedMonth, onMonth }: {
  summary: Summary; previous?: Summary; selectedMonth: number; onMonth: (month: number) => void;
}) {
  const counts = summary.counts;
  const values = [...counts, ...(previous?.counts ?? [])];
  const min = Math.min(...values), max = Math.max(...values);
  const padding = Math.max(1, (max - min) * 0.15);
  const paddedMin = Math.max(0, min - padding), paddedMax = max + padding;
  const magnitude = Math.max(1, 10 ** Math.floor(Math.log10((paddedMax - paddedMin) / 4)));
  const tick = [1, 2, 2.5, 4, 5, 8, 10, 20].map(n => n * magnitude)
    .find(n => Math.ceil(paddedMax / n) - Math.floor(paddedMin / n) <= 4)!;
  const axisMin = Math.floor(paddedMin / tick) * tick;
  const intervals = Math.max(3, Math.ceil(paddedMax / tick) - Math.floor(paddedMin / tick));
  const axisMax = axisMin + intervals * tick;
  const ticks = Array.from({ length: intervals + 1 }, (_, i) => axisMin + i * tick);
  const x = (i: number) => 40 + 62.5 * (i + 0.5);
  const y = (count: number) => 230 - (count - axisMin) / (axisMax - axisMin) * 210;
  const line = (items: number[]) => items.map((count, i) => `${i ? 'L' : 'M'}${x(i)},${y(count)}`).join(' ');
  const peak = counts.indexOf(Math.max(...counts));
  return <section className="card insight-trend" aria-labelledby="insight-trend-title">
    <div className="insight-chart-heading"><h2 id="insight-trend-title">월별 민원 추이</h2><div className="insight-legend">
      <span><i className="insight-legend-current" />{summary.year}년</span>
      <span><i className="insight-legend-previous" />{summary.year - 1}년{!previous && ' 자료 없음'}</span>
    </div></div>
    <p className="insight-chart-description">월을 누르면 오른쪽에 자세히 보여요.</p>
    <div className="insight-chart-wrap">
      <svg className="insight-line-chart" viewBox="0 0 800 250" role="img" aria-label={`${summary.year}년과 ${summary.year - 1}년 월별 민원 건수`}>
        <title>{counts.map((count, i) => `${i + 1}월 ${count}건`).join(', ')}</title>
        {ticks.map(value => <g key={value}><line x1={40} x2={790} y1={y(value)} y2={y(value)} className={value === axisMin ? 'insight-chart-baseline' : 'insight-chart-grid'} /><text x={32} y={y(value) + 4} className="insight-axis-label" textAnchor="end">{fmt(value)}</text></g>)}
        <line className="insight-selected-reference" x1={x(selectedMonth - 1)} x2={x(selectedMonth - 1)} y1={14} y2={230} />
        {previous && <path className="insight-line-previous" data-year={previous.year} d={line(previous.counts)} />}
        <path className="insight-line-current" data-year={summary.year} d={line(counts)} />
        {counts.map((count, i) => <circle key={i} className="insight-chart-dot" cx={x(i)} cy={y(count)} r={4} />)}
        <circle className="insight-chart-selected-dot" cx={x(selectedMonth - 1)} cy={y(counts[selectedMonth - 1])} r={7} />
        {counts[peak] > 0 && <text className="insight-peak-label" x={84} y={44}>최고 {peak + 1}월 {fmt(counts[peak])}건</text>}
      </svg>
      <div className="insight-months" role="group" aria-label="상세를 볼 달 선택">{MONTHS.map(month => <button type="button" key={month} className={`insight-month-button${selectedMonth === month ? ' is-selected' : ''}`} aria-pressed={selectedMonth === month} aria-label={`${month}월 ${fmt(counts[month - 1])}건 보기`} onClick={() => onMonth(month)} onKeyDown={event => {
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          event.preventDefault();
          const next = (month - 1 + (event.key === 'ArrowRight' ? 1 : 11)) % 12 + 1;
          onMonth(next);
          event.currentTarget.parentElement?.querySelectorAll('button')[next - 1]?.focus();
        }
      }}>{month}월</button>)}</div>
    </div>
    <p className="insight-chart-footnote">세로축은 {fmt(axisMin)}건부터 시작해요.</p>
  </section>;
}

function TopicShare({ summary }: { summary: Summary }) {
  const rows = summary.topics.slice(0, 10);
  const rest = summary.total - rows.reduce((sum, row) => sum + row.total, 0);
  const max = Math.max(1, ...rows.map(row => row.total));
  return <section className="card insight-topic-share"><h2>유형별 건수</h2>
    <p className="insight-sub">{summary.year}년 전체 {fmt(summary.total)}건 중 상위 {rows.length}개</p>
    <div className="insight-type-list">{rows.map((row, i) => <div key={row.name} className="insight-type-row">
      <span className={`insight-type-name${i === 0 ? ' is-first' : ''}`} title={row.name}>{row.name}</span>
      <div className="insight-bar" aria-label={`${row.name} ${fmt(row.total)}건`}><i style={{ width: `${row.total / max * 100}%` }} className={i ? 'insight-type-fill' : 'insight-type-fill-first'} /></div>
      <span className="insight-type-value"><b>{fmt(row.total)}</b> <span>{percent(row.total, summary.total)}</span></span>
    </div>)}</div>
    <p className="insight-type-rest">나머지 유형 합계 {fmt(rest)}건 ({percent(rest, summary.total)})</p>
  </section>;
}

function SeasonPreview({ summary, season, today, onClose }: { summary: Summary; season: Season; today: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [dismissed, setDismissed] = useState(() => isNotificationDismissed(season));
  const [guidesExpanded, setGuidesExpanded] = useState(false);
  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);
  const analysis = analyzeSeason(summary, season);
  const max = Math.max(1, ...analysis.topFive.map(topic => topic.count));
  const days = daysUntil(season.start, today);
  const past = season.end < today;
  const guides = analysis.topFive.flatMap(topic => (RESPONSE_GUIDES[topic.name] ?? []).map(text => ({ topic: topic.name, text })));
  return <dialog className="insight-modal" ref={dialog} aria-labelledby="insight-preview-title" aria-describedby="insight-preview-desc"
    onClose={onClose} onCancel={event => { event.preventDefault(); onClose(); }}
    onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="insight-modal__content">
      <header className="insight-modal__heading">
        <div>
          <div className="insight-preview-badges">
            <span className="insight-preview-badge">{past ? '반복 시기 돌아보기' : days >= 0 ? '다가오는 반복 시기' : '진행 중인 반복 시기'}</span>
            <span className="insight-preview-badge insight-preview-badge--day">{past ? '지난 시기' : days >= 0 ? `D-${days}` : '진행 중'}</span>
          </div>
          <h2 id="insight-preview-title">{season.name} {past ? '돌아보기' : '대비 미리 보기'}</h2>
          <p className="note-muted" id="insight-preview-desc">{dateRange(season)} · {summary.year}년 같은 시기({monthLabel(analysis.months)}) 민원을 기준으로 미리 분석했어요.</p></div>
        <button type="button" className="insight-modal__close" onClick={onClose} aria-label="미리 보기 닫기">×</button>
      </header>
      {summary.total > 0 ? <>
        {analysis.multiple !== null && analysis.topIncrease?.increase !== null && analysis.topIncrease && <p className="insight-season-explanation">
          전체 민원은 {Math.abs(analysis.multiple - 1) < 0.05 ? '평소와 비슷' : analysis.multiple > 1 ? '평소보다 많음' : '평소보다 적음'}({analysis.multiple.toFixed(2)}배){Math.abs(analysis.multiple - 1) < 0.05 ? '하지만' : '이며'}, {analysis.topIncrease.name} 민원이 {Math.abs(Math.round(analysis.topIncrease.increase!))}% {analysis.topIncrease.increase! >= 0 ? '늘어' : '줄어'} {analysis.topIncrease.increase! >= RECURRING_THRESHOLD ? '반복 시기로 잡혔어요.' : `반복 시기 기준(${RECURRING_THRESHOLD}%)에는 못 미쳤어요.`}
        </p>}
        <div className="insight-preview-kpis">
          <div className="kpi"><span className="kpi__label">{summary.year}년 {monthLabel(analysis.months)} 접수</span><strong className="kpi__value">{fmt(analysis.count)}건</strong></div>
          <div className="kpi"><span className="kpi__label">평소 달 대비{analysis.months.length > 1 && ' · 두 달 평균'}</span><strong className="kpi__value">{analysis.multiple === null ? '자료 없음' : `${analysis.multiple.toFixed(2)}배`}</strong></div>
          <div className="kpi"><span className="kpi__label">가장 많이 늘어난 주제</span><strong className="insight-preview-topic">{analysis.topIncrease?.name ?? '자료 없음'}</strong></div>
        </div>
        <section aria-labelledby="insight-preview-topics"><div className="insight-section-heading insight-preview-list-heading"><h3 className="card-title" id="insight-preview-topics">{summary.year}년 {monthLabel(analysis.months)}에 많았던 민원 유형</h3><span className="note-muted">평소 대비 증가율</span></div>
          {analysis.topFive.length ? <ol className="insight-preview-bars">
            {analysis.topFive.map((topic, index) => <li key={topic.name}>
              <span className="insight-preview-bars__rank">{index + 1}</span>
              <span className="insight-preview-bars__name" title={topic.name}>{topic.name}</span>
              <div className="stats-bars__track" aria-hidden="true"><div className="stats-bars__fill" style={{ width: `${topic.count / max * 100}%` }} /></div>
              <span className="insight-preview-bars__count">{fmt(topic.count)}건</span>
              <IncreaseBadge value={topic.increase} />
            </li>)}
          </ol> : <p className="stats-empty">자료 없음</p>}
        </section>
      </> : <p className="stats-empty">자료 없음</p>}
      {guides.length > 0 && <section className="insight-response-guides" aria-labelledby="insight-guides-title">
        <div className="insight-section-heading"><h3 id="insight-guides-title">미리 준비하면 좋은 일</h3><span className="note-muted">규칙 기반 예시 · 담당자 확인 필요</span></div>
        <ul id="insight-guide-items">{(guidesExpanded ? guides : guides.slice(0, 3)).map(guide => <li key={`${guide.topic}:${guide.text}`}><span>{guide.text}</span><small>{guide.topic}</small></li>)}</ul>
        {guides.length > 3 && <button type="button" className="insight-guides-more" aria-expanded={guidesExpanded} aria-controls="insight-guide-items" onClick={() => setGuidesExpanded(value => !value)}>{guidesExpanded ? '접기' : `더 보기 (+${guides.length - 3})`}</button>}
      </section>}
      <footer className="insight-modal__footer">
        {!past && <label className="insight-dismiss"><input type="checkbox" checked={dismissed} onChange={event => {
          const checked = event.target.checked;
          setDismissed(checked);
          try {
            if (checked) localStorage.setItem(notificationKey(season), 'true');
            else localStorage.removeItem(notificationKey(season));
          } catch { /* 저장이 제한되어도 팝업을 이용할 수 있어요. */ }
        }} />이번 시기 알림 그만 보기</label>}
        <Button variant="secondary" onClick={onClose}>나중에 보기</Button>
      </footer>
    </div>
  </dialog>;
}

export function InsightPage() {
  const [data, setData] = useState<SeasonalReport>();
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  const [chosenYear, setChosenYear] = useState<number>();
  const [selectedMonth, setSelectedMonth] = useState(11);
  const [preview, setPreview] = useState<Season>();
  const [today, setToday] = useState(currentDay);
  const notified = useRef(new Set<string>());
  const currentYear = today.slice(0, 4);
  const upcoming = SEASONS.filter(item => item.start >= today)
    .sort((a, b) => a.start.localeCompare(b.start))[0];
  useEffect(() => {
    const timer = window.setInterval(() => setToday(currentDay()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    let active = true;
    setData(undefined); setError('');
    api.seasonalStats().then(result => { if (active) setData(result); })
      .catch((cause: unknown) => { if (active) setError(cause instanceof Error ? cause.message : '민원 분석을 불러오지 못했어요.'); });
    return () => { active = false; };
  }, [version, currentYear]);
  useEffect(() => {
    if (!data?.years.length || !upcoming) return;
    const key = notificationKey(upcoming);
    if (notified.current.has(key) || isNotificationDismissed(upcoming)) return;
    notified.current.add(key);
    setPreview(upcoming);
  }, [data, upcoming]);
  if (error || !data?.years.length) return <div className="insight-final">
    <div className="insight-final-actions">
      <Link className="btn btn--primary" to="/stats/report">보고서 만들기 <span aria-hidden="true">→</span></Link>
    </div>
    <section className="card insight-status" role={error ? 'alert' : 'status'}>{error ? <><p>{error}</p><Button variant="secondary" onClick={() => setVersion(value => value + 1)}>다시 시도</Button></> : data ? '자료 없음' : '불러오는 중…'}</section>
  </div>;
  const years = [...data.years].sort((a, b) => b - a);
  const year = chosenYear && years.includes(chosenYear) ? chosenYear : years[0];
  const summary = summarize(data, year)!;
  const previousSummary = summarize(data, year - 1);
  const previous = previousSummary && previousSummary.total > 0 ? previousSummary : undefined;
  const topTopic = summary.topics[0];
  const peak = summary.counts.indexOf(Math.max(...summary.counts));
  const average = summary.total / 12;
  const peakIncrease = summary.total > 0 ? (summary.counts[peak] / average - 1) * 100 : null;
  const change = previous ? (summary.total / previous.total - 1) * 100 : null;
  const upcomingAnalysis = upcoming && summary.total > 0 ? analyzeSeason(summary, upcoming) : undefined;
  const recurringCount = summary.total > 0 ? SEASONS.filter(season => (analyzeSeason(summary, season).topIncrease?.increase ?? -Infinity) >= RECURRING_THRESHOLD).length : null;
  const previousRecurringCount = previous ? SEASONS.filter(season => (analyzeSeason(previous, season).topIncrease?.increase ?? -Infinity) >= RECURRING_THRESHOLD).length : null;
  return <div className="insight-final">
    <header className="insight-final-heading">
      <h2>{year}년 민원 분석</h2>
      <div className="insight-final-actions"><label>조회 연도 <select className="input" value={year} onChange={event => setChosenYear(Number(event.target.value))}>{years.map(item => <option key={item} value={item}>{item}년</option>)}</select></label>
        <ExportButton summary={summary} previous={previous} seasons={SEASONS.map(season => {
          const analysis = analyzeSeason(summary, season);
          return { name: season.name, start: season.start, end: season.end, count: analysis.count, topTopic: analysis.topIncrease?.name ?? null, increase: analysis.topIncrease?.increase ?? null };
        })} />
        <Link className="btn btn--primary" to="/stats/report">보고서 만들기 <span aria-hidden="true">→</span></Link>
      </div>
    </header>
    <section className="insight-final-banner" aria-label="다가오는 반복 시기">
      {upcoming ? <><div className="insight-banner-summary"><div className="insight-day-badge">D-{daysUntil(upcoming.start, today)}</div><div>
        <div className="insight-banner-title">{upcoming.name}가 다가와요 · {dateRange(upcoming).replace(' – ', ' ~ ')}</div>
        <div className="insight-banner-description">{upcomingAnalysis?.topIncrease ? <>{year}년 같은 시기에는 <b>{upcomingAnalysis.topIncrease.name}</b> 민원이 평소보다 <b>{Math.abs(Math.round(upcomingAnalysis.topIncrease.increase!))}%</b> {upcomingAnalysis.topIncrease.increase! >= 0 ? '많았어요.' : '적었어요.'}</> : '비교할 자료가 없어요.'}</div>
      </div></div><button type="button" className="btn insight-outline-up" onClick={() => setPreview(upcoming)}>대비할 일 보기</button></> : <div className="insight-banner-title">예정된 반복 시기가 없어요.</div>}
    </section>
    <section className="insight-final-kpis" aria-label={`${year}년 민원 분석 요약`}>
      <div className="card insight-final-kpi"><div className="insight-kpi-label">전체 민원</div><div className="insight-kpi-value">{fmt(summary.total)}<small> 건</small></div><div className="insight-kpi-desc"><IncreaseBadge value={change} decimals={1} /> &nbsp;{previous ? `${year - 1}년 ${fmt(previous.total)}건` : `${year - 1}년 자료 없음`}</div></div>
      <div className="card insight-final-kpi"><div className="insight-kpi-label">가장 많은 달</div><div className="insight-kpi-value">{peak + 1}월 <small>{fmt(summary.counts[peak])}건</small></div><div className="insight-kpi-desc">{summary.total > 0 ? <>월평균 {fmt(Math.round(average))}건보다 <IncreaseBadge value={peakIncrease} decimals={1} /> 많음</> : '자료 없음'}</div></div>
      <div className="card insight-final-kpi"><div className="insight-kpi-label">반복 시기</div><div className="insight-kpi-value">{recurringCount ?? '자료 없음'}{recurringCount !== null && <small> 곳</small>}</div><div className="insight-kpi-desc">평소보다 20% 이상 느는 시기 · {year - 1}년 {previousRecurringCount === null ? '자료 없음' : `${previousRecurringCount}곳`}</div></div>
      <div className="card insight-final-kpi"><div className="insight-kpi-label">가장 많은 유형</div><div className="insight-kpi-value insight-kpi-topic">{topTopic?.name ?? '자료 없음'}</div><div className="insight-kpi-desc insight-kpi-topic-desc">{topTopic ? <>{fmt(topTopic.total)}건 · 전체의 {percent(topTopic.total, summary.total)} · {previous ? previous.topics[0].name === topTopic.name ? `${year - 1}년에도 1위` : `${year - 1}년 1위는 ${previous.topics[0].name}` : `${year - 1}년 자료 없음`}</> : '자료 없음'}</div></div>
    </section>
    <section className="insight-final-row2"><TrendChart summary={summary} previous={previous} selectedMonth={selectedMonth} onMonth={setSelectedMonth} /><MonthDetail summary={summary} previous={previous} month={selectedMonth} onMonth={setSelectedMonth} /></section>
    <section className="insight-final-row3">
      <TopicShare summary={summary} /><ChangeTopics summary={summary} previous={previous} />
      <section className="card insight-final-seasons" aria-labelledby="insight-seasons-title"><h2 id="insight-seasons-title">해마다 몰리는 시기</h2><p className="insight-sub">평소 달보다 20% 이상 늘어난 유형 기준</p>
        <div className="insight-season-list">{SEASONS.map(season => {
          const analysis = summary.total > 0 ? analyzeSeason(summary, season) : undefined;
          const qualifies = (analysis?.topIncrease?.increase ?? -Infinity) >= RECURRING_THRESHOLD;
          const future = season.start >= today, ongoing = season.start < today && season.end >= today;
          return <button type="button" key={season.id} data-qualifies={qualifies} className={`insight-season${!qualifies ? ' is-below' : future || ongoing ? ' is-upcoming' : ''}`} onClick={() => setPreview(season)} title={dateRange(season)} aria-label={`${season.name} ${future || ongoing ? '대비 보기' : '돌아보기'}`}>
            <span className="insight-season-copy"><span className="insight-season-name">{season.name}</span><span className="insight-season-caption">{year}년 {monthLabel(seasonMonths(season))} · {analysis?.topIncrease?.name ?? '자료 없음'}</span></span>
            <span className="insight-season-numbers"><span className="insight-season-increase">{changeLabel(analysis?.topIncrease?.increase ?? null)}</span><span className="insight-season-status">{!qualifies ? '기준 미달' : future ? `D-${daysUntil(season.start, today)} 다가옴` : ongoing ? '진행 중' : '지난 시기'}</span></span>
          </button>;
        })}</div>
      </section>
    </section>
    <p className="insight-final-footnote">시연용 가상 데이터예요. 증감률은 월 단위로 계산했어요.</p>
    {preview && <SeasonPreview key={notificationKey(preview)} summary={summary} season={preview} today={today} onClose={() => setPreview(undefined)} />}
  </div>;
}
