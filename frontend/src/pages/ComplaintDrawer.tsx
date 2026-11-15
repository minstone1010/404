import { useEffect, useState } from 'react';
import { Button, Select } from '../components/ui';
import { DEPT_FULL_NAME, TAXONOMY, TAXONOMY_ORDER, TAXONOMY_VERSION } from '../data/taxonomy';
import { useStore } from '../store';
import type { TextPart } from '../types';

function Original({ parts }: { parts: TextPart[] }) {
  return (
    <>
      {parts.map((part, i) =>
        part.pii ? (
          <strong key={i} style={{ color: 'var(--ink)' }}>
            {part.text}
          </strong>
        ) : (
          <span key={i}>{part.text}</span>
        ),
      )}
    </>
  );
}

/** V3 · 4 민원 자세히 보기 — 같은 화면 서랍 (Figma 83:497) */
export function ComplaintDrawer({
  id,
  ids,
  onMove,
  onClose,
}: {
  id: string;
  ids: string[];
  onMove: (id: string) => void;
  onClose: () => void;
}) {
  const { complaints, setClass, approve, hold, reopen, showToast } = useStore();
  const c = complaints.find((x) => x.id === id);
  const index = ids.indexOf(id);
  const [holding, setHolding] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  // 다른 민원으로 넘어가면 key가 바뀌어 이 화면이 새로 그려지므로 보류 입력창도 닫혀요 (ReviewPage 참고)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  if (!c) return null;
  const r = c.record;

  const moveNext = () => {
    const rest = ids.filter((x) => x !== c.id);
    if (rest.length === 0) {
      showToast('검토할 민원을 모두 승인했어요');
      onClose();
    } else {
      onMove(rest[Math.min(index, rest.length - 1)]);
    }
  };

  const approveAndNext = async () => {
    setBusy(true);
    const result = await approve([c.id]);
    setBusy(false);
    if (!result) return;
    if (result.approved.length === 0) {
      showToast(`승인하지 못했어요: ${result.skipped[0]?.reason ?? '알 수 없는 이유'}`);
      return;
    }
    moveNext();
  };

  const holdAndNext = async () => {
    if (!reason.trim()) {
      showToast('보류 사유를 적어 주세요');
      return;
    }
    setBusy(true);
    const ok = await hold(c.id, reason.trim());
    setBusy(false);
    if (ok) {
      showToast('보류했어요 · 검토함의 보류 탭에서 다시 볼 수 있어요');
      moveNext();
    }
  };

  const piiFlagged = c.flags.includes('개인정보');

  return (
    <>
      <div className="dim dim--drawer" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`민원 ${r.receiptNo}`}>
        <div className="drawer__head">
          <div style={{ minWidth: 0 }}>
            <h2 className="drawer__title">{r.title}</h2>
            <p className="drawer__meta">
              {r.receiptNo} · {r.complaintKind || '민원유형 미제공'} · {r.channel} · {Math.max(1, index + 1)} / {ids.length}
            </p>
          </div>
          <button className="drawer__close" aria-label="닫기" onClick={onClose}>
            ✕
          </button>
        </div>

        <section className="drawer__section">
          <p className="drawer__label">질문 원문 (권한 있는 검토자에게만 표시)</p>
          <p className="text-box">
            <Original parts={c.original.question} />
          </p>
        </section>

        <section className="drawer__section">
          <p className="drawer__label">가린 질문</p>
          <p className={`text-box ${piiFlagged ? 'text-box--masked' : 'text-box--plain'}`}>{r.question}</p>
          {c.aiNote && <p className="note-warn">{c.aiNote}</p>}
        </section>

        {r.answer && (
          <section className="drawer__section">
            <p className="drawer__label">가린 답변 · 담당 부서·이름·연락처</p>
            <p className="text-box text-box--plain">{r.answer}</p>
            <div className="inline-pair">
              <span className="muted">처리자</span>
              <span>{r.handler}</span>
              <span className="muted">← 원문 {c.original.handler.slice(0, 1)}** (가림)</span>
            </div>
          </section>
        )}

        <section className="drawer__section">
          <p className="drawer__label">AI 요약 · 분류</p>
          <p className="drawer__summary">{c.summary || 'AI 요약 없음'}</p>
          <p className="note-muted">
            AI 추천 부서: <strong>{c.aiDepartment || '없음'}</strong>
            {' · '}최종 처리부서: <strong>{c.classification.dept ? DEPT_FULL_NAME[c.classification.dept] : '미선택'}</strong>
            {c.updatedBy && ` · 마지막 수정 ${c.updatedBy}`}
          </p>
          <div className="class-grid">
            {TAXONOMY_ORDER.map((key) => {
              const flagged = c.flags.includes(key);
              const value = c.classification[key];
              return (
                <label key={key} className="class-field">
                  <span className={`class-field__label ${flagged ? 'is-flagged' : ''}`}>
                    {TAXONOMY[key].label}
                    {flagged ? ' · 확인 필요' : ''}
                  </span>
                  <Select
                    fill
                    label={TAXONOMY[key].label}
                    value={value || (key === 'note' ? '해당 없음' : '선택')}
                    options={(key === 'note' ? ['해당 없음', ...TAXONOMY[key].options] : TAXONOMY[key].options) as readonly string[]}
                    flagged={flagged}
                    onChange={(v) => setClass(c.id, key, v === '해당 없음' ? '' : v)}
                  />
                </label>
              );
            })}
          </div>
          <p className="note-muted">{c.reason}</p>
        </section>

        <section className="drawer__section">
          <p className="drawer__label">원본 정보</p>
          <dl className="meta-grid">
            <dt>접수일</dt>
            <dd>{r.receivedAt || '미제공'}</dd>
            <dt>처리기한</dt>
            <dd>{r.dueAt || '미제공'}</dd>
            <dt>고객요구유형</dt>
            <dd>{r.demandType || '공란'}</dd>
            <dt>완료유형</dt>
            <dd>{r.upperCompletion ? `${r.upperCompletion} › ${r.completion}` : '처리 중'}</dd>
            <dt>처리부서 경로</dt>
            <dd>
              {r.deptPath || '미제공'}
              {c.classification.dept && ` → ${DEPT_FULL_NAME[c.classification.dept]}`}
            </dd>
          </dl>
          <p className="taxonomy-note">분류 기준 {TAXONOMY_VERSION} · 확정되면 항목과 선택지가 바뀔 수 있어요</p>
        </section>

        <div className="spacer" />

        {c.status === 'hold' && (
          <section className="drawer__section">
            <p className="note-warn">보류 사유: {c.holdReason}</p>
          </section>
        )}

        {holding && (
          <section className="drawer__section">
            <label className="drawer__label" htmlFor="hold-reason">
              보류 사유 (꼭 적어 주세요)
            </label>
            <textarea
              id="hold-reason"
              className="input textarea"
              rows={3}
              maxLength={300}
              value={reason}
              placeholder="예: 처리부서가 애매해서 담당자 확인 필요"
              onChange={(e) => setReason(e.target.value)}
            />
            <div className="row-gap-10" style={{ marginTop: 8 }}>
              <Button variant="secondary" fill onClick={() => setHolding(false)} disabled={busy}>
                취소
              </Button>
              <Button fill onClick={holdAndNext} disabled={busy || !reason.trim()}>
                {busy ? '저장 중…' : '보류 저장 · 다음 민원'}
              </Button>
            </div>
          </section>
        )}

        <div className="row-gap-10">
          <Button
            variant="secondary"
            fill
            aria-disabled={index <= 0}
            onClick={() => (index > 0 ? onMove(ids[index - 1]) : showToast('첫 번째 민원이에요'))}
          >
            ← 이전
          </Button>
          {c.status === 'review' && !holding && (
            <Button variant="secondary" fill onClick={() => setHolding(true)} disabled={busy}>
              보류
            </Button>
          )}
          {(c.status === 'approved' || c.status === 'hold') && (
            <Button
              variant="secondary"
              fill
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                if (await reopen(c.id)) showToast('다시 검토 필요로 옮겼어요');
                setBusy(false);
              }}
            >
              {c.status === 'hold' ? '보류 풀기' : '승인 취소'}
            </Button>
          )}
          {c.status === 'review' ? (
            <Button fill onClick={approveAndNext} disabled={busy || holding}>
              {busy ? '저장 중…' : '승인 · 다음 민원'}
            </Button>
          ) : (
            <Button fill disabled={index >= ids.length - 1} onClick={() => onMove(ids[index + 1])}>
              다음 민원 →
            </Button>
          )}
        </div>
      </aside>
    </>
  );
}
