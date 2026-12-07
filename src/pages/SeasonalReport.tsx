import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { fmt } from '../components/ui';
import type { SeasonalReport as Report } from '../types';
import './seasonal.css';

const months = Array.from({ length: 12 }, (_, i) => i + 1);
const nextMonth = () => Number(new Intl.DateTimeFormat('en-US', {
  month: 'numeric', timeZone: 'Asia/Seoul',
}).format(new Date())) % 12 + 1;

function summarize(cells: Report['cells'], year: number) {
  const totals = Array<number>(12).fill(0);
  const topics = new Map<string, { name: string; counts: number[]; examples: (string | null)[]; total: number }>();
  for (const cell of cells) {
    if (!cell.month.startsWith(`${year}-`)) continue;
    const i = Number(cell.month.slice(5)) - 1;
    const row = topics.get(cell.topic) ?? {
      name: cell.topic, counts: Array<number>(12).fill(0),
      examples: Array<string | null>(12).fill(null), total: 0,
    };
    row.counts[i] = cell.n;
    row.examples[i] = cell.example;
    row.total += cell.n;
    totals[i] += cell.n;
    topics.set(row.name, row);
  }
  return { totals, topics, total: totals.reduce((a, b) => a + b, 0) };
}

export function SeasonalReport() {
  const [data, setData] = useState<Report>();
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  const [chosenYear, chooseYear] = useState<number>();
  const [month, setMonth] = useState(nextMonth);
  const [chosenTopic, chooseTopic] = useState('');
  const [expanded, expand] = useState(false);
  useEffect(() => {
    let active = true;
    api.seasonalStats().then(result => {
      if (active) { setData(result); setError(''); }
    })
      .catch((e: Error) => { if (active) setError(e.message); });
    // 열린 화면도 한국 시간 새해가 되면 새 4개년으로 갱신한다.
    const now = new Date();
    const kstYear = Number(new Intl.DateTimeFormat('en-US', { year: 'numeric', timeZone: 'Asia/Seoul' }).format(now));
    const midnight = Date.parse(`${kstYear + 1}-01-01T00:00:00+09:00`);
    const timer = window.setTimeout(() => setVersion(n => n + 1), Math.min(midnight - now.getTime() + 100, 2_100_000_000));
    return () => { active = false; window.clearTimeout(timer); };
  }, [version]);
  if (error) return <section className="card" role="alert">{error} <button onClick={() => setVersion(n => n + 1)}>다시 불러오기</button></section>;
  if (!data) return <section className="card" role="status">월별 통계를 불러오는 중입니다.</section>;

  const year = chosenYear && data.years.includes(chosenYear) ? chosenYear : data.years[data.years.length - 1];
  const summaries = data.years.map(y => summarize(data.cells, y));
  const report = summaries[data.years.indexOf(year)];
  const topics = [...report.topics.values()].sort((a, b) => b.total - a.total || a.name.localeCompare(b.name, 'ko'));
  const visible = expanded ? topics : topics.slice(0, 8);
  const monthly = [...topics].filter(row => row.counts[month - 1]).sort((a, b) => b.counts[month - 1] - a.counts[month - 1]);
  const picked = report.topics.get(chosenTopic) ?? monthly[0];
  const monthTotal = report.totals[month - 1];
  const max = Math.max(1, ...topics.flatMap(t => t.counts));
  const peak = report.totals.indexOf(Math.max(...report.totals)) + 1;
  const availableYears = summaries.filter(y => y.totals[month - 1] > 0);
  const aboveAnnual = (topic: string) => availableYears.filter(y => {
    const t = y.topics.get(topic);
    return t && t.counts[month - 1] / y.totals[month - 1] > t.total / y.total;
  }).length;
  const recurring = monthly.map(row => ({ row, years: aboveAnnual(row.name) }))
    .filter(item => item.years >= 2)
    .sort((a, b) => b.years - a.years || b.row.counts[month - 1] - a.row.counts[month - 1])
    .slice(0, 3);
  const count = picked?.counts[month - 1] ?? 0;
  return <section className="season">
    <div className="season-heading"><div><h2>월별 민원 동향</h2><p>접수일 기준 · 최근 4개 완료 연도 ({data.years[0]}–{data.years[data.years.length - 1]})</p></div>
      <label>조회 연도 <select value={year} onChange={e => { chooseYear(Number(e.target.value)); chooseTopic(''); }}>{[...data.years].reverse().map(y => <option key={y} value={y}>{y}년</option>)}</select></label>
    </div>
    <div className="season-kpis">
      <div><span>연간 접수</span><strong>{fmt(report.total)}<small>건</small></strong></div>
      <div><span>접수가 가장 많은 달</span><strong>{report.total ? `${peak}월` : '—'} <small>{report.total ? `${fmt(report.totals[peak - 1])}건` : ''}</small></strong></div>
      <div><span>연간 최다 주제</span><strong>{topics[0]?.name ?? '—'} <small>{topics[0] && `${fmt(topics[0].total)}건`}</small></strong></div>
    </div>
    {report.total === 0 ? <p className="card">이 연도에 접수된 집계 대상 민원이 없습니다.</p> : <>
      <section className="season-card">
        <div className="season-sub"><div><h3>주제별 월간 분포</h3><p>칸을 선택하면 해당 월의 비중과 대표 민원을 볼 수 있습니다.</p></div>
          <div className="heat-key">적음 <i/><i/><i/><i/> 많음</div></div>
        <div className="heat-scroll"><table className="heat-table"><thead><tr><th scope="col">민원 주제</th>{months.map(m => <th key={m} scope="col">{m}월</th>)}<th scope="col">연간</th></tr></thead>
          <tbody>{visible.map(row => <tr key={row.name}><th scope="row">{row.name}</th>{row.counts.map((n, i) => <td key={i}><button type="button"
            className={`heat-cell level-${Math.ceil(n / max * 4)}`} aria-pressed={month === i + 1 && picked?.name === row.name}
            aria-label={`${year}년 ${i + 1}월 ${row.name} ${n}건`} onClick={() => { setMonth(i + 1); chooseTopic(row.name); }}>{n}</button></td>)}<td className="heat-total">{fmt(row.total)}</td></tr>)}</tbody></table></div>
        {topics.length > 8 && <button className="season-expand" aria-expanded={expanded} onClick={() => expand(!expanded)}>{expanded ? '상위 8개만 보기' : `전체 ${topics.length}개 주제 보기`}</button>}
      </section>
      <section className="season-card"><div className="season-sub"><div><h3>{month}월 사전 점검</h3><p>{year}년 {month}월 접수 {fmt(monthTotal)}건 기준</p></div>
        <label>점검 월 <select value={month} onChange={e => { setMonth(Number(e.target.value)); chooseTopic(''); }}>{months.map(m => <option key={m} value={m}>{m}월</option>)}</select></label></div>
        <div className="season-detail"><div><h4>이달의 주요 주제</h4>{monthly.slice(0, 3).map(row => <button className="season-rank" key={row.name} onClick={() => chooseTopic(row.name)} aria-pressed={picked?.name === row.name}>
          <span>{row.name}</span><span className="rank-track"><i style={{ width: `${row.counts[month - 1] / monthly[0].counts[month - 1] * 100}%` }}/></span><b>{row.counts[month - 1]}건</b></button>)}
          {!monthTotal && <p>이달 접수된 민원이 없습니다.</p>}</div>
          {picked && <div className="season-evidence" aria-live="polite"><h4>{picked.name}</h4><p>{month}월 <b>{count}건</b> · 월 전체의 <b>{monthTotal ? (count / monthTotal * 100).toFixed(1) : '0'}%</b></p>
            <p>비교 가능한 {availableYears.length}개 연도 중 <b>{aboveAnnual(picked.name)}개 연도</b>에서 {month}월 비중이 그해 연간 비중보다 높았습니다.</p>
            {picked.examples[month - 1] && <p className="season-example">대표 민원 · {picked.examples[month - 1]}</p>}</div>}</div>
        {recurring.length > 0 && <div className="season-recurring"><h4>{month}월에 반복 증가한 주제</h4>
          <p>해당 월 비중이 연간 비중보다 높았던 연도 수입니다.</p>
          <div>{recurring.map(({row, years}) => <button key={row.name} onClick={() => chooseTopic(row.name)} aria-pressed={picked?.name === row.name}>
            {row.name} <b>{years}/{availableYears.length}년</b></button>)}</div>
        </div>}
      </section>
    </>}
    <p className="note-muted">과거 참고 자료와 신규 접수를 접수번호당 한 번 집계합니다. 제목·본문에서 찾은 대표 주제 하나를 적용하며 검증용 민원은 제외합니다.</p>
  </section>;
}
