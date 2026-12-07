import { useEffect, useState } from 'react';
import { Button, fmt } from '../components/ui';
import { OUTPUT_COLUMNS } from '../data/outputColumns';
import { DEPT_FULL_NAME, TAXONOMY, TAXONOMY_ORDER } from '../data/taxonomy';
import type { Complaint, SourceRow } from '../types';

const colLetter = (i: number) => {
  let result = '';
  for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26))
    result = String.fromCharCode(65 + ((n - 1) % 26)) + result;
  return result;
};
type SheetRow = Pick<Complaint, 'id' | 'record'> &
  Partial<Pick<Complaint, 'classification' | 'flags'>> &
  Partial<Pick<SourceRow, 'sourceRow'>>;

/** 페이지 조회용 콜백이 없으면 전달받은 행을 로컬에서 나눈다. */
export function SheetViewer({
  fileName,
  rows,
  total,
  onDownload,
  onClose,
  withClassification = true,
  page,
  onPageChange,
  loading = false,
}: {
  fileName: string;
  rows: SheetRow[];
  total: number;
  onDownload?: () => void;
  onClose: () => void;
  withClassification?: boolean;
  page?: number;
  onPageChange?: (page: number) => void;
  loading?: boolean;
}) {
  const [localPage, setLocalPage] = useState(1);
  const pageSize = 50;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const current = Math.min(page ?? localPage, pages);
  const visible = onPageChange ? rows : rows.slice((current - 1) * pageSize, current * pageSize);
  const move = (next: number) => (onPageChange ? onPageChange(next) : setLocalPage(next));
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [onClose]);
  const columns = [
    ...OUTPUT_COLUMNS.map((c) => ({
      id: c.key as string,
      header: c.header,
      masked: !!c.masked,
      classified: false,
      width: Math.max(100, Math.min(c.width, 44) * 8),
    })),
    ...(withClassification
      ? TAXONOMY_ORDER.map((key) => ({
          id: key,
          header: TAXONOMY[key].label,
          masked: false,
          classified: true,
          width: key === 'cause2' || key === 'note' ? 160 : 132,
        }))
      : []),
  ];
  const cell = (row: SheetRow, id: string) => {
    if (id in row.record) return row.record[id as keyof typeof row.record];
    const value = row.classification?.[id as keyof NonNullable<SheetRow['classification']>] ?? '';
    return id === 'dept' && value ? (DEPT_FULL_NAME[value] ?? value) : value;
  };
  return (
    <div className="dim dim--modal" onClick={onClose}>
      <div
        className="sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="sheet-title"
        aria-busy={loading}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet__head">
          <div className="sheet__title-wrap">
            <h2 id="sheet-title" className="sheet__title">
              {withClassification ? '승인 결과' : '원본 미리보기'}
            </h2>
            <p className="sheet__meta">{fileName}</p>
            <p className="sheet__meta">
              전체 {fmt(total)}건 ·{' '}
              {withClassification ? 'A~O 원본 정보 + P~W 확정 분류' : '시스템 양식 A~O 15열'} ·
              개인정보 가림
            </p>
          </div>
          {onDownload && (
            <Button variant="secondary" className="btn--sm" onClick={onDownload}>
              승인 {fmt(total)}건 내려받기
            </Button>
          )}
          <button className="drawer__close" aria-label="닫기" onClick={onClose}>
            ✕
          </button>
        </div>
        <div className="sheet__grid-wrap">
          <table
            className="sheet__grid"
            style={{ width: 64 + columns.reduce((sum, c) => sum + c.width, 0) }}
          >
            <colgroup>
              <col style={{ width: 64 }} />
              {columns.map((c) => (
                <col key={c.id} style={{ width: c.width }} />
              ))}
            </colgroup>
            <thead>
              <tr className="sheet__letters">
                <th className="sheet__rownum" />
                {columns.map((c, i) => (
                  <th key={c.id}>{colLetter(i)}</th>
                ))}
              </tr>
              <tr className="sheet__headers">
                <th className="sheet__rownum">1</th>
                {columns.map((c) => (
                  <th key={c.id} className={c.classified ? 'is-ai' : ''}>
                    {c.classified ? `[확정] ${c.header}` : c.header}
                    {c.masked && <span className="sheet__mask-tag">가림</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((row, i) => (
                <tr key={row.id}>
                  <th className="sheet__rownum">
                    {withClassification
                      ? (current - 1) * pageSize + i + 2
                      : (row.sourceRow ?? (current - 1) * pageSize + i + 2)}
                  </th>
                  {columns.map((c) => (
                    <td
                      key={c.id}
                      title={cell(row, c.id)}
                      className={
                        c.classified && row.flags?.includes(c.id as never) ? 'is-flagged' : ''
                      }
                    >
                      {cell(row, c.id)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="sheet__foot">
          <span className="sheet__tab is-active">
            {withClassification ? '확정 민원' : '시스템 양식'}
          </span>
          <span className="note-muted">
            {loading
              ? '불러오는 중…'
              : `${fmt(total ? (current - 1) * pageSize + 1 : 0)}–${fmt(Math.min(current * pageSize, total))} / ${fmt(total)}건`}{' '}
            · {current} / {pages}페이지
          </span>
          <div className="pagination">
            <Button
              className="btn--sm"
              variant="secondary"
              disabled={loading || current === 1}
              onClick={() => move(1)}
            >
              처음
            </Button>
            <Button
              className="btn--sm"
              variant="secondary"
              disabled={loading || current === 1}
              onClick={() => move(current - 1)}
            >
              이전
            </Button>
            <Button
              className="btn--sm"
              variant="secondary"
              disabled={loading || current === pages}
              onClick={() => move(current + 1)}
            >
              다음
            </Button>
            <Button
              className="btn--sm"
              variant="secondary"
              disabled={loading || current === pages}
              onClick={() => move(pages)}
            >
              마지막
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
