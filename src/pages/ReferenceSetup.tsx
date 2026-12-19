import { useEffect, useRef, useState } from 'react';
import { Button, Chip } from '../components/ui';
import { api, request, ReviewerAuthError } from '../lib/api';
import { useStore } from '../store';
import './ReferenceSetup.css';

interface ImportJob {
  phase: 'reading' | 'masking' | 'paused' | 'failed' | 'done' | 'cancelled' | 'pausing';
  total: number;
  processed: number;
  perSecond?: number;
  registered: number;
  unmapped: number;
  errors: number;
  duplicates: number;
  eta: number | null;
  error?: string;
}

const phaseText = {
  reading: '엑셀 확인 중', masking: '개인정보 마스킹 중', paused: '일시정지',
  pausing: '저장 후 정지 중', failed: '등록 실패', done: '등록 완료', cancelled: '등록 취소',
};

interface IndexStatus {
  masking?: { device: string; batchSize: number; tokenBudget: number } | null;
  job?: ImportJob | null;
  total: number;
  ready: number;
  approved: number;
  vectors: number;
  building: boolean;
  error: string | null;
}

export function ReferenceSetup({ working }: { working: boolean }) {
  const { busy, perform, refresh: refreshStore, showToast } = useStore();
  const input = useRef<HTMLInputElement>(null);
  const [status, setStatus] = useState<IndexStatus>();
  const [needsToken, setNeedsToken] = useState(false);
  const [offline, setOffline] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    let timer: number;
    async function poll() {
      let delay = 15000;
      try {
        const data = await request<IndexStatus>('/reference-cases/status');
        if (!active) return;
        setStatus(data);
        setOffline(false);
        setNeedsToken(false);
        if (data.building || (data.ready < data.total && !data.error) ||
            (data.job && ['reading', 'masking', 'pausing'].includes(data.job.phase))) delay = 2000;
      } catch (error) {
        if (!active) return;
        setNeedsToken(error instanceof ReviewerAuthError);
        setOffline(true);
      }
      if (active) timer = window.setTimeout(poll, delay);
    }
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [refresh, busy]);

  async function upload(file: File) {
    if (legacy && !window.confirm('현재 서버에서는 진행률을 확인할 수 없습니다. 이미 올린 파일은 다시 등록하지 마세요. 새 파일을 등록할까요?')) return;
    setUploading(true);
    try {
      await perform(() => api.seed(file));
    } finally {
      setUploading(false);
      setRefresh((n) => n + 1);
    }
  }

  const [expanded, setExpanded] = useState(
    () => localStorage.getItem('vocReferenceExpanded') === 'true',
  );

  if (needsToken) {
    return (
      <form className="reference-setup" onSubmit={(event) => {
        event.preventDefault();
        const token = new FormData(event.currentTarget).get('token');
        sessionStorage.setItem('vocReviewToken', String(token));
        setRefresh((n) => n + 1);
        void refreshStore().catch((error: Error) => showToast(error.message));
      }}>
        <label className="field">검토자 토큰
          <input className="input" name="token" type="password" required />
        </label>
        <Button type="submit">연결 확인</Button>
      </form>
    );
  }

  const legacy = status && !('job' in status);
  const job = status?.job;
  const running = job && ['reading', 'masking', 'pausing'].includes(job.phase);
  const stopped = job && ['paused', 'failed'].includes(job.phase);
  const disabled = !!(!status || offline || busy || working || status?.building || running || stopped);
  async function control(action: 'pause' | 'resume' | 'cancel') {
    if (action === 'cancel' && !window.confirm('남은 작업과 임시 엑셀을 삭제할까요? 이미 저장된 민원은 유지됩니다.')) return;
    await perform(() => request('/reference-cases/control/' + action, { method: 'POST' }));
    setRefresh((n) => n + 1);
  }
  const complete = status && status.ready === status.total && status.vectors > 0;
  return (
    <section className="reference-setup" aria-label="과거 민원 참고 자료">
      <button
        className="reference-toggle"
        type="button"
        aria-expanded={expanded}
        aria-controls="reference-content"
        onClick={() => {
          setExpanded(!expanded);
          localStorage.setItem('vocReferenceExpanded', String(!expanded));
        }}
      >
        <strong>{status?.total ? '과거 민원 관리' : '과거 민원 등록 (초기 세팅 시 필수)'}</strong>
        {legacy && !offline && <Chip tone="warn">진행률 확인 불가</Chip>}
        {!legacy && status && !offline && (job || status.total > 0 || uploading || status.error || status.building) && (
          <Chip tone={status.error || stopped ? 'warn' : !running && complete && !status.building ? 'ok' : 'info'}>
            {uploading ? '전송 중' : job && (running || stopped)
              ? phaseText[job.phase] + (job.total ? ' ' + Math.floor(job.processed * 100 / job.total) + '%' : '')
              : status.error ? '벡터 생성 실패' : status.building
              ? '검색 준비 중' : complete ? '검색 가능' : job ? phaseText[job.phase] : '준비 대기'}
          </Chip>
        )}
        <span className="reference-toggle-label">{expanded ? '접기' : '펼치기'}</span>
      </button>
      <div id="reference-content" hidden={!expanded}>
        <div>
          {offline ? <p>참고 자료 현황을 불러오지 못했습니다. 서버 연결을 확인해 주세요.</p>
            : status?.total ? (
              <>
                <p>엑셀 {(status.total - status.approved).toLocaleString()}건 · 승인 {status.approved.toLocaleString()}건 · 벡터 생성 {status.ready.toLocaleString()} / {status.total.toLocaleString()}건</p>
                {status.building && <progress aria-label="벡터 생성" max={status.total} value={status.ready} />}
                {status.error && <p role="alert">MiniLM 모델과 서버 로그를 확인한 뒤 다시 시도해 주세요. ({status.error})</p>}
              </>
            ) : <p>처리부서가 기록된 엑셀(.xlsx)을 선택하면 바로 등록됩니다. 유사 민원 검색에 활용하며 검토함에 추가하지 않습니다.</p>}
          {!job && !offline && status?.masking && (
            <p>마스킹 장치 · {status.masking.device.startsWith('cuda') ? 'GPU' : 'CPU'} · 최대 배치 {status.masking.batchSize}</p>
          )}
          {legacy && !offline && <p role="alert">기존 서버에서는 처리 중에도 저장 건수가 0건으로 보일 수 있습니다. 같은 파일을 다시 올리지 마세요.</p>}
          {job && !offline && (
            <div className="import-progress">
              <p role="status">{phaseText[job.phase]} · 처리 {job.processed.toLocaleString()} / {job.total.toLocaleString()}건
                {running && job.eta != null && job.eta > 0 && (
                  <> · 마스킹 약 {Math.ceil(job.eta / 60).toLocaleString()}분 남음</>
                )}
              </p>
              {status?.masking && (
                <p>{status.masking.device.startsWith('cuda') ? 'GPU' : 'CPU'} · 최대 배치 {status.masking.batchSize}
                  {job.perSecond != null && <> · 초당 평균 {job.perSecond}건</>}
                </p>
              )}
              {(running || stopped) && job.total > 0 && (
                <progress aria-label="과거 민원 처리" value={job.processed} max={job.total} />
              )}
              <p>저장 {job.registered.toLocaleString()}건 · 부서 미매칭 {job.unmapped}건 · 입력 오류 {job.errors}건 · 중복 행 {job.duplicates}건</p>
              {job.phase === 'failed' && <p role="alert">엑셀 양식과 마스킹 모델을 확인하세요. ({job.error})</p>}
              {(running || stopped) && <p>새로고침해도 작업은 유지됩니다. 일시정지는 현재 묶음을 저장한 뒤 적용됩니다.</p>}
            </div>
          )}
        </div>
        <div className="reference-actions">
          {running && <Button variant="secondary" disabled={busy || job?.phase === 'pausing'}
            onClick={() => void control('pause')}>일시정지</Button>}
          {stopped && <>
            <Button disabled={busy} onClick={() => void control('resume')}>이어서 처리</Button>
            <Button variant="secondary" disabled={busy} onClick={() => void control('cancel')}>등록 취소</Button>
          </>}
          <input type="file" hidden accept=".xlsx" ref={input} onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = '';
            if (file) void upload(file);
          }} />
          <Button variant="secondary" disabled={disabled} onClick={() => input.current?.click()}>
            {status?.total ? '과거 민원 추가' : '과거 엑셀 선택'}
          </Button>
          {!!status?.total && <Button variant="secondary" disabled={disabled} onClick={() => {
            if (!window.confirm('저장된 모든 참고 민원의 벡터를 다시 생성할까요? 작업 중에는 검색이 지연될 수 있습니다.')) return;
            void perform(() => request('/reference-cases/rebuild', { method: 'POST' }))
              .then(() => setRefresh((n) => n + 1));
          }}>벡터 재구축</Button>}
        </div>
      </div>
    </section>
  );
}
