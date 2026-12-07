// [AI] Codex(OpenAI), 2026-12-07. 최종 디자인의 엑셀 버튼 문구 적용. 기록부 #28
import { useState } from 'react';
import { Button } from '../../components/ui';
import type { Summary } from '../InsightPage';
import { topicChanges } from './AnalysisExtras';

interface SeasonRow {
  name: string;
  start: string;
  end: string;
  count: number;
  topTopic: string | null;
  increase: number | null;
}

export function ExportButton({ summary, previous, seasons }: { summary: Summary; previous?: Summary; seasons: SeasonRow[] }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function download() {
    setBusy(true);
    setError('');
    try {
      const { default: ExcelJS } = await import('exceljs');
      const workbook = new ExcelJS.Workbook();
      workbook.creator = 'KORAIL VOC';
      const memo = '시연용 가상 데이터 · 월 단위 계산';
      const monthly = workbook.addWorksheet('월별 추이');
      monthly.addRow([memo]);
      monthly.addRow(['월', `${summary.year}년 건수`, `${summary.year - 1}년 건수`]);
      summary.counts.forEach((count, i) => monthly.addRow([`${i + 1}월`, count, previous?.counts[i] ?? '전년 자료 없음']));
      const topics = workbook.addWorksheet('유형별 비중');
      topics.addRow([memo]);
      topics.addRow(['조회 연도', '유형', '건수', '비중(%)']);
      summary.topics.forEach(topic => topics.addRow([summary.year, topic.name, topic.total, summary.total > 0 ? topic.total / summary.total * 100 : null]));
      const changes = workbook.addWorksheet('증감 TOP');
      changes.addRow([memo]);
      changes.addRow(['구분', '순위', '유형', `${summary.year - 1}년 건수`, `${summary.year}년 건수`, '건수 차이', '증감률(%)']);
      if (!previous) changes.addRow(['전년 자료 없음']);
      else {
        const rows = topicChanges(summary, previous);
        for (const direction of ['up', 'down'] as const) {
          if (!rows[direction].length) changes.addRow([direction === 'up' ? '늘어난 유형 없음' : '줄어든 유형 없음']);
          rows[direction].forEach((row, i) => changes.addRow([direction === 'up' ? '늘어난 유형' : '줄어든 유형', i + 1, row.name, row.previous, row.current, row.difference, row.rate ?? '신규']));
        }
      }
      const recurring = workbook.addWorksheet('반복 시기');
      recurring.addRow([memo]);
      recurring.addRow(['시기', '시작일', '종료일', '참고 연도', '같은 달 총건수', '최다 증가 주제', '평소 달 대비 증가율(%)']);
      seasons.forEach(row => recurring.addRow([row.name, row.start, row.end, summary.year, summary.total > 0 ? row.count : '자료 없음', row.topTopic ?? '자료 없음', row.increase ?? '자료 없음']));
      workbook.eachSheet(sheet => {
        sheet.views = [{ state: 'frozen', ySplit: 2 }];
        sheet.getRow(1).font = { italic: true };
        sheet.getRow(2).font = { bold: true };
        sheet.columns.forEach((column, i) => { column.width = i === 0 ? 26 : 22; });
      });
      const buffer = await workbook.xlsx.writeBuffer();
      const url = URL.createObjectURL(new Blob([buffer], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }));
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `민원분석_${summary.year}년.xlsx`;
      document.body.append(anchor);
      try { anchor.click(); }
      finally { anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 2000); }
    } catch {
      setError('엑셀을 내려받지 못했어요. 다시 시도해 주세요.');
    } finally { setBusy(false); }
  }
  return <div className="insight-export"><Button variant="secondary" onClick={download} disabled={busy}>{busy ? '엑셀 준비 중…' : '엑셀로 내려받기'}</Button>{error && <span role="alert">{error}</span>}</div>;
}
