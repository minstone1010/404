import { useCallback, useEffect, useState } from 'react';
import { reviewApi, type ReviewEvent } from '../api/review';
import { Button, fmt, PageHeader } from '../components/ui';
import { DEPT_FULL_NAME, TAXONOMY, type TaxonomyKey } from '../data/taxonomy';

const deptName = (d: unknown) => DEPT_FULL_NAME[d as keyof typeof DEPT_FULL_NAME] ?? String(d ?? '');

/** 서버 이력 한 줄을 표에 보여줄 문장으로 바꿔요 */
function describe(e: ReviewEvent): { target: string; state: string } {
  const d = e.detail as Record<string, unknown>;
  const voc = e.vocId ? `민원 ${e.vocId}` : '';
  switch (e.action) {
    case '수정': {
      const after = (d.after ?? {}) as Record<string, string>;
      const text = Object.entries(after)
        .map(([k, v]) => `${TAXONOMY[k as TaxonomyKey]?.label ?? k} → ${(k === 'dept' ? deptName(v) : v) || '빈칸'}`)
        .join(', ');
      return { target: voc, state: text };
    }
    case '승인':
      return { target: voc, state: `처리부서 ${deptName(d.dept)}${d.aiDepartment ? ` (AI 추천 ${d.aiDepartment})` : ''}` };
    case '보류':
      return { target: voc, state: `사유: ${d.reason}` };
    case '되돌림':
      return { target: voc, state: `${d.from === 'hold' ? '보류' : '승인'} → 검토 필요` };
    case '발송완료':
      return { target: voc, state: `${deptName(d.dept)}로 발송` };
    case '발송':
      return { target: `${deptName(d.dept)} · ${fmt(Number(d.count ?? 0))}건`, state: `보냄 → ${d.to}` };
    case '발송실패':
      return { target: `${deptName(d.dept)} · ${fmt(Number(d.count ?? 0))}건`, state: `실패: ${d.error}` };
    default:
      return { target: voc, state: JSON.stringify(d) };
  }
}

const when = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

/**
 * 처리 이력 — 서버(review_events 표)에 남은 기록을 최신 순으로 보여줘요.
 * 수정 · 승인 · 보류 · 되돌림 · 메일 발송(성공·실패)이 모두 남아요.
 */
export function HistoryPage() {
  const [events, setEvents] = useState<ReviewEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // 민원별 '발송완료' 줄은 너무 많아서 기본으로 숨기고, 부서 단위 '발송' 줄만 보여줘요
  const [showAll, setShowAll] = useState(false);

  const load = useCallback(
    () =>
      reviewApi
        .events(500)
        .then((list) => {
          setEvents(list);
          setError(null);
        })
        .catch((e: Error) => setError(e.message)),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);

  const rows = (events ?? []).filter((e) => showAll || e.action !== '발송완료');

  return (
    <main className="page">
      <PageHeader
        title="처리 이력"
        desc="누가 언제 어떤 민원을 고치고 승인·보류했는지, 어느 부서에 메일을 보냈는지 남아요."
        aside={
          <Button variant="secondary" className="btn--sm" onClick={load}>
            새로고침
          </Button>
        }
      />
      {error && (
        <p className="note-warn" role="alert">
          {error}
        </p>
      )}
      <section className="card">
        <label className="note-muted" style={{ display: 'block', marginBottom: 8 }}>
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> 민원별 발송 기록도 보기
        </label>
        <table className="history-table">
          <thead>
            <tr>
              <th>처리 일시</th>
              <th>처리자</th>
              <th>작업</th>
              <th>대상</th>
              <th>내용</th>
            </tr>
          </thead>
          <tbody>
            {events === null && !error && (
              <tr>
                <td colSpan={5}>불러오는 중…</td>
              </tr>
            )}
            {events !== null && rows.length === 0 && (
              <tr>
                <td colSpan={5}>아직 기록이 없어요. 검토함에서 분류를 고치거나 승인해 보세요.</td>
              </tr>
            )}
            {rows.map((e) => {
              const { target, state } = describe(e);
              return (
                <tr key={e.id}>
                  <td>{when(e.at)}</td>
                  <td>{e.actor || '—'}</td>
                  <td>{e.action}</td>
                  <td>{target}</td>
                  <td>{state}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
    </main>
  );
}
