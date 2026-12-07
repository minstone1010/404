import { useEffect } from 'react';
import { Button, Select } from '../components/ui';
import {
  TAXONOMY,
  TAXONOMY_ORDER,
  classificationLabel,
  classificationOptions,
} from '../data/taxonomy';
import { api } from '../lib/api';
import { useStore } from '../store';
import type { Complaint } from '../types';

export function ComplaintDrawer({
  complaint: c,
  ids,
  onMove,
  onClose,
}: {
  complaint: Complaint;
  ids: string[];
  onMove: (id: string) => void;
  onClose: () => void;
}) {
  const { busy, perform } = useStore();
  const id = c.id;
  const index = ids.indexOf(id);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [onClose]);
  const pending = c.status === 'pending';
  const editable = ['review', 'hold'].includes(c.status);
  const confirm = (field: string) => {
    void perform(() => api.save(c, {}, [field]));
  };
  const transition = (action: 'hold' | 'reopen') => {
    const holding = action === 'hold';
    const reason = window
      .prompt(holding ? '보류 사유를 입력하세요.' : '재검토 사유를 입력하세요.')
      ?.trim();
    if (!reason) return;
    void perform(
      () => api.transition(c, action, reason),
      holding ? '보류했습니다.' : '재검토로 전환했습니다.',
    );
  };
  const approve = async () => {
    const result = await perform(() => api.approve([c]), '승인했습니다.');
    if (!result) return;
    const next = ids[index + 1];
    if (next) onMove(next);
    else onClose();
  };
  return (
    <>
      <div className="dim dim--drawer" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`민원 ${id}`}>
        <div className="drawer__head">
          <div>
            <h2 className="drawer__title">{c.record.title}</h2>
            <p className="drawer__meta">
              {id} ·{' '}
              {
                {
                  pending: 'AI 분석 전',
                  review: '담당자 승인 대기',
                  hold: '보류',
                  approved: '담당자 승인 완료',
                  sent: '발송 완료',
                }[c.status]
              }{' '}
              · 승인 버전 {c.approvalRevision ?? 0}
            </p>
          </div>
          <button className="drawer__close" aria-label="닫기" onClick={onClose}>
            ✕
          </button>
        </div>
        <section className="drawer__section">
          <p className="drawer__label">고객 요청 요약</p>
          <p className="drawer__summary">
            {pending ? 'AI 분석 전입니다. 아래 질문을 확인할 수 있습니다.' : c.summary}
          </p>
          <p className="drawer__label">개인정보 가린 질문</p>
          <p className="text-box">{c.record.question}</p>
        </section>
        {!pending && (
          <section className="drawer__section">
            <p className="drawer__label">분류 8개 · AI 최초값과 담당자 검토값</p>
            <div className="class-grid">
              {TAXONOMY_ORDER.map((key) => (
                <div className="class-field" key={key}>
                  <span
                    className={`class-field__label ${c.flags.includes(key) ? 'is-flagged' : ''}`}
                  >
                    {TAXONOMY[key].label}
                  </span>
                  <Select
                    fill
                    label={TAXONOMY[key].label}
                    value={classificationLabel(key, c.classification[key])}
                    options={classificationOptions(key)}
                    flagged={c.flags.includes(key)}
                    disabled={busy || !editable}
                    onChange={(value) => {
                      void perform(() => api.save(c, { [key]: value }));
                    }}
                  />
                  <small>
                    AI 최초값: {classificationLabel(key, c.initialClassification?.[key])}
                  </small>
                  {c.fieldReviews?.[key] && (
                    <small className={c.flags.includes(key) ? 'note-warn' : 'note-muted'}>
                      {c.fieldReviews[key].message}
                      {c.fieldReviews[key].resolved ? ' · 확인 완료' : ''}
                    </small>
                  )}
                  {editable && c.flags.includes(key) && (
                    <Button variant="secondary" disabled={busy} onClick={() => confirm(key)}>
                      현재 값 확인
                    </Button>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}
        <section className="drawer__section">
          <p>접수일: {c.record.receivedAt}</p>
          {!pending && (
            <>
              {c.holdReason && <p className="note-warn">보류·재검토 사유: {c.holdReason}</p>}
              {editable && c.latestAnalysisId !== c.analysisId && (
                <Button
                  disabled={busy}
                  variant="secondary"
                  onClick={() => {
                    void perform(() => api.adopt(c), '새 분석을 검토 초안에 적용했습니다.');
                  }}
                >
                  새 분석 회차 적용
                </Button>
              )}
            </>
          )}
        </section>
        <p className="note-muted">
          AI는 검토를 돕는 초안입니다. 최종 분류·처리부서는 담당자가 검토·승인합니다.
        </p>
        <div className="row-gap-10">
          <Button variant="secondary" disabled={index <= 0} onClick={() => onMove(ids[index - 1])}>
            이전
          </Button>
          {pending ? (
            <span className="note-muted">AI 분석 전 · 원본 조회</span>
          ) : editable ? (
            <>
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => transition('hold')}
              >
                보류
              </Button>
              <Button
                disabled={busy}
                onClick={() => {
                  void approve();
                }}
              >
                승인 · 다음
              </Button>
            </>
          ) : (
            <Button disabled={busy} onClick={() => transition('reopen')}>
              승인 취소 · 재검토
            </Button>
          )}
        </div>
      </aside>
    </>
  );
}
