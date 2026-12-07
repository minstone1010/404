// [AI] Codex(OpenAI), 2026-12-07. 민원 분석 최종 HTML 디자인 적용. 기록부 #28
import { fmt } from '../../components/ui';
import type { Summary } from '../InsightPage';

export function topicChanges(summary: Summary, previous?: Summary) {
  if (!previous) return { up: [], down: [] };
  const currentCounts = new Map(summary.topics.map(topic => [topic.name, topic.total]));
  const previousCounts = new Map(previous.topics.map(topic => [topic.name, topic.total]));
  const rows = [...new Set([...currentCounts.keys(), ...previousCounts.keys()])].map(name => {
    const current = currentCounts.get(name) ?? 0;
    const last = previousCounts.get(name) ?? 0;
    return { name, current, previous: last, difference: current - last, rate: last > 0 ? (current / last - 1) * 100 : null };
  });
  return {
    up: rows.filter(row => row.difference > 0).sort((a, b) => b.difference - a.difference || a.name.localeCompare(b.name, 'ko')).slice(0, 5),
    down: rows.filter(row => row.difference < 0).sort((a, b) => a.difference - b.difference || a.name.localeCompare(b.name, 'ko')).slice(0, 5),
  };
}

export function percentageChange(current: number, baseline: number | null, decimals = 1) {
  if (baseline === null || baseline <= 0) return '자료 없음';
  const rate = (current / baseline - 1) * 100;
  return `${rate >= 0 ? '▲' : '▼'} ${Math.abs(rate).toFixed(decimals)}%`;
}

export function ChangeTopics({ summary, previous }: { summary: Summary; previous?: Summary }) {
  const rows = topicChanges(summary, previous).up;
  const max = Math.max(1, ...rows.map(row => row.difference));
  return <section className="card insight-rises"><h2>{summary.year - 1}년보다 많이 늘어난 유형</h2><p className="insight-sub">{summary.year - 1}년 → {summary.year}년, 늘어난 건수 순</p>
    {!previous ? <p className="insight-empty">{summary.year - 1}년 자료 없음</p> : !rows.length ? <p className="insight-empty">늘어난 유형이 없어요.</p> : <div className="insight-rise-list">{rows.map((row, i) => <div key={row.name} className="insight-rise-item">
      <div className="insight-rise-heading"><span className="insight-rise-name" title={row.name}><span>{i + 1}</span>&nbsp; {row.name}</span><strong>+{fmt(row.difference)}건</strong></div>
      <div className="insight-rise-detail"><div className="insight-bar"><i style={{ width: `${row.difference / max * 100}%` }} /></div><span title={`${summary.year - 1}년 ${fmt(row.previous)}건 → ${summary.year}년 ${fmt(row.current)}건`}>{fmt(row.previous)} → {fmt(row.current)} ({row.rate === null ? '신규' : percentageChange(row.current, row.previous, 0)})</span></div>
    </div>)}</div>}
  </section>;
}

export function MonthDetail({ summary, previous, month, onMonth }: { summary: Summary; previous?: Summary; month: number; onMonth: (month: number) => void }) {
  const total = summary.counts[month - 1];
  const previousCount = previous ? previous.counts[month - 1] : null;
  const average = summary.total / 12;
  const rows = summary.topics.map(topic => ({ name: topic.name, count: topic.counts[month - 1] }))
    .filter(row => row.count > 0).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'ko')).slice(0, 3);
  return <aside className="card insight-detail" aria-labelledby="insight-detail-title">
    <div className="insight-detail-heading"><h2 id="insight-detail-title">{summary.year}년 {month}월 자세히</h2><div className="insight-detail-nav"><button type="button" onClick={() => onMonth((month + 10) % 12 + 1)} aria-label="이전 달">‹</button><button type="button" onClick={() => onMonth(month % 12 + 1)} aria-label="다음 달">›</button></div></div>
    <div className="insight-detail-count"><span>{fmt(total)}</span><small> 건</small></div>
    <div className="insight-detail-comparisons"><div><span>{summary.year - 1}년 같은 달 ({previousCount === null ? '자료 없음' : `${fmt(previousCount)}건`})</span><b className={previousCount !== null && total < previousCount ? 'insight-change--down' : 'insight-change--up'}>{percentageChange(total, previousCount)}</b></div><div><span>{summary.year}년 월평균 ({fmt(Math.round(average))}건)</span><b className={total < average ? 'insight-change--down' : 'insight-change--up'}>{percentageChange(total, average)}</b></div></div>
    <section className="insight-detail-top"><h3>많았던 유형 TOP 3</h3>{rows.length ? <div className="insight-detail-top-list">{rows.map((row, i) => <div key={row.name}>
      <div className="insight-detail-topic"><span><b>{i + 1}</b>&nbsp; {row.name}</span><span><b>{fmt(row.count)}건</b> · {(row.count / total * 100).toFixed(1)}%</span></div><div className="insight-bar"><i style={{ width: `${row.count / rows[0].count * 100}%` }} /></div>
    </div>)}</div> : <div className="insight-empty">이 달의 유형별 데이터가 없어요.</div>}</section>
  </aside>;
}
