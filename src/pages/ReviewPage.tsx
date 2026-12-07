import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Chip, fmt, PageHeader, Select } from '../components/ui';
import {
  TAXONOMY,
  classificationLabel,
  classificationOptions,
  type TaxonomyKey,
} from '../data/taxonomy';
import { api } from '../lib/api';
import { flagLabel, flagSummary } from '../lib/flags';
import { useStore } from '../store';
import type { Complaint, InboxPage, InboxStatus } from '../types';
import { ComplaintDrawer } from './ComplaintDrawer';

const TABS: { status: InboxStatus; label: string }[] = [
  { status: 'all', label: '전체' },
  { status: 'attention', label: '추가 확인 필요' },
  { status: 'pending', label: '미분석' },
  { status: 'review', label: '담당자 승인 대기' },
  { status: 'hold', label: '보류' },
  { status: 'approved', label: '승인 완료 · 엑셀 대상' },
];
const editable = (c: Complaint) => ['review', 'hold'].includes(c.status);
const attention = (c: Complaint) => editable(c) && c.flags.length > 0;

export function ReviewPage() {
  const { intake, refreshVersion, busy, perform } = useStore();
  const navigate = useNavigate();
  const [tab, setTab] = useState<InboxStatus>('all');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openId, setOpenId] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [dept, setDept] = useState('');
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [data, setData] = useState<InboxPage>();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    const load = async () => {
      try {
        const result = await api.inbox(page, tab, dept, query);
        if (active) {
          setData(result);
          setLoadError('');
          if (result.analysisRunning)
            timer = window.setTimeout(() => {
              void load();
            }, 3000);
        }
      } catch (e) {
        if (active) setLoadError(e instanceof Error ? e.message : String(e));
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };
    setLoading(true);
    setLoadError('');
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [page, tab, dept, query, refreshVersion, loadAttempt]);
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 50));
  const currentPage = data?.page ?? 1;
  const selectedRows = rows.filter((c) => selected.has(c.id) && editable(c));
  const selectableRows = rows.filter(editable);
  const allChecked = selectableRows.length > 0 && selectableRows.every((c) => selected.has(c.id));
  const open = rows.find((c) => c.id === openId);
  const reset = () => {
    setPage(1);
    setSelected(new Set());
    setOpenId(null);
  };
  const clearInbox = async () => {
    if (!window.confirm('등록 파일과 분석·검토·승인·발송 이력을 모두 삭제합니다. 저장된 엑셀 참고 자료는 유지됩니다. 초기화할까요?')) return;
    const result = await perform(api.resetInbox, '검토함을 초기화했습니다.');
    if (result) {
      sessionStorage.removeItem('vocLastAnalysisPath');
      reset();
      setTab('all');
      setDept('');
      setSearch('');
      setQuery('');
    }
  };
  const movePage = (next: number) => {
    setPage(next);
    setSelected(new Set());
    setOpenId(null);
  };
  const toggle = (id: string) =>
    setSelected((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const classCell = (c: Complaint, key: TaxonomyKey) => (
    <div className={`tcell c-${key}`}>
      {c.status === 'pending' ? (
        <span className="note-muted">분석 전</span>
      ) : (
        <Select
          label={`민원 ${c.id} ${TAXONOMY[key].label}`}
          value={classificationLabel(key, c.classification[key])}
          options={classificationOptions(key)}
          flagged={c.flags.includes(key)}
          disabled={busy || loading || !editable(c)}
          onChange={(value) => {
            void perform(() => api.save(c, { [key]: value }));
          }}
        />
      )}
    </div>
  );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    reset();
    setQuery(search.trim());
  };
  return (
    <main className="page page--flush-bottom">
      <PageHeader
        title={`검토함 · 전체 ${fmt(data?.counts.all ?? intake.registeredCount)}건`}
        desc="모든 민원을 보여줍니다. 주황색으로 확인할 부분을 표시합니다. 모든 최종값은 담당자의 검토·승인으로 확정합니다."
        aside={
          <Button
            variant="secondary"
            disabled={busy || loading || data?.analysisRunning || intake.registeredCount === 0}
            onClick={() => void clearInbox()}
          >
            검토함 초기화
          </Button>
        }
      />
      <section className="card review-card" aria-busy={loading}>
        <div className="tabs" role="tablist" aria-label="민원 상태">
          {TABS.map((t) => (
            <button
              key={t.status}
              role="tab"
              aria-selected={tab === t.status}
              className={`tab ${tab === t.status ? 'is-active' : ''}`}
              onClick={() => {
                setTab(t.status);
                reset();
              }}
            >
              {t.label} {fmt(data?.counts[t.status] ?? 0)}
            </button>
          ))}
        </div>
        <form className="beta-controls review-filters" onSubmit={submit}>
          <label>
            처리부서
            <select
              value={dept}
              onChange={(e) => {
                setDept(e.target.value);
                reset();
              }}
            >
              <option value="">전체</option>
              {TAXONOMY.dept.options.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </select>
          </label>
          <input
            className="input review-search"
            aria-label="접수번호·제목 검색"
            placeholder="접수번호·제목 검색"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Button variant="secondary" type="submit">
            검색
          </Button>
          <span className="review-legend">
            <i aria-hidden="true" /> 확인할 부분 있음 · 표시가 없어도 담당자 승인 필요
          </span>
        </form>
        <div className="table" role="table" aria-label="전체 민원 목록">
          <div className="trow trow--head" role="row">
            <div className="tcell c-check">
              <input
                aria-label="이 페이지의 검토 가능 민원 모두 선택"
                type="checkbox"
                checked={allChecked}
                disabled={busy || loading || !selectableRows.length}
                onChange={() =>
                  setSelected(allChecked ? new Set() : new Set(selectableRows.map((c) => c.id)))
                }
              />
            </div>
            <div className="tcell c-no">접수번호</div>
            <div className="tcell c-summary">제목 · 고객 요청 요약</div>
            <div className="tcell c-cause1">1차 원인</div>
            <div className="tcell c-cause2">2차 원인</div>
            <div className="tcell c-place1" role="columnheader">발생 장소 1</div>
            <div className="tcell c-place2" role="columnheader">발생 장소 2</div>
            <div className="tcell c-dept">처리부서</div>
            <div className="tcell c-flag" role="columnheader">확인할 부분</div>
          </div>
          {loadError && (
            <div className="empty row-gap-10" role="alert">
              <span>{loadError}</span>
              <Button variant="secondary" onClick={() => setLoadAttempt((n) => n + 1)}>
                목록 다시 불러오기
              </Button>
            </div>
          )}
          {!rows.length && !loadError && (
            <p className="empty">
              {loading ? '민원을 불러오는 중…' : '조건에 맞는 민원이 없습니다.'}
            </p>
          )}
          {rows.map((c) => (
            <div
              key={c.id}
              className={`trow trow--body ${attention(c) ? 'trow--attention' : ''} ${c.status === 'pending' ? 'trow--pending' : ''}`}
              role="row"
              onClick={() => {
                if (!loading) setOpenId(c.id);
              }}
            >
              <div className="tcell c-check" onClick={(e) => e.stopPropagation()}>
                <input
                  aria-label={`민원 ${c.id} 선택`}
                  type="checkbox"
                  checked={selected.has(c.id)}
                  disabled={busy || loading || !editable(c)}
                  onChange={() => toggle(c.id)}
                />
              </div>
              <div className="tcell c-no">{c.id}</div>
              <div className="tcell c-summary">
                <div>
                  <button
                    type="button"
                    className="summary-cell__title review-open"
                    aria-label={`민원 ${c.id} 상세 보기`}
                    disabled={loading}
                    onClick={() => setOpenId(c.id)}
                  >
                    {c.record.title}
                  </button>
                  <p className="summary-cell__file">
                    {c.status === 'pending' ? 'AI 분석 전 · 원본 조회 가능' : c.summary}
                  </p>
                </div>
              </div>
              {classCell(c, 'cause1')}
              {classCell(c, 'cause2')}
              {classCell(c, 'place1')}
              {classCell(c, 'place2')}
              {classCell(c, 'dept')}
              <div className="tcell c-flag" role="cell">
                {c.status === 'approved' || c.status === 'sent' ? (
                  <Chip tone="ok">승인 완료</Chip>
                ) : attention(c) ? (
                  <span title={c.flags.map(flagLabel).join(', ')}>
                    <Chip tone="warn">{flagSummary(c.flags)}</Chip>
                  </span>
                ) : c.status === 'pending' ? (
                  <span className="note-muted">분석 전</span>
                ) : (
                  <Chip tone="neutral">없음</Chip>
                )}
              </div>
            </div>
          ))}
        </div>
        <div className="beta-controls">
          <Button
            variant="secondary"
            disabled={loading || currentPage <= 1}
            onClick={() => movePage(1)}
          >
            처음
          </Button>
          <Button
            variant="secondary"
            disabled={loading || currentPage <= 1}
            onClick={() => movePage(currentPage - 1)}
          >
            이전
          </Button>
          <span>
            {currentPage} / {pages}페이지 · {fmt(total)}건 {loading ? '· 불러오는 중…' : ''}
          </span>
          <Button
            variant="secondary"
            disabled={loading || currentPage >= pages}
            onClick={() => movePage(currentPage + 1)}
          >
            다음
          </Button>
          <Button
            variant="secondary"
            disabled={loading || currentPage >= pages}
            onClick={() => movePage(pages)}
          >
            마지막
          </Button>
        </div>
      </section>
      <div className="action-bar">
        <span>{selectedRows.length}건 선택 · 최종 승인: 담당자</span>
        <div className="spacer" />
        <Button variant="secondary" onClick={() => navigate('/delivery')}>
          부서별 엑셀 및 전송
        </Button>
        <Button
          disabled={
            busy || loading || !selectedRows.length || selectedRows.some((c) => c.flags.length > 0)
          }
          onClick={() => {
            void perform(
              () => api.approve(selectedRows),
              '담당자가 승인했습니다. ‘부서별 엑셀 및 전송’ 화면에 반영됩니다.',
            );
          }}
        >
          선택 민원 최종 승인
        </Button>
      </div>
      {open && (
        <ComplaintDrawer
          key={open.id}
          complaint={open}
          ids={rows.map((c) => c.id)}
          onMove={setOpenId}
          onClose={() => setOpenId(null)}
        />
      )}
    </main>
  );
}
