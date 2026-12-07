import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Button, Chip, fmt, PageHeader, ProgressBar } from '../components/ui';
import { api } from '../lib/api';
import { explainInputError } from '../lib/excel';
import { useStore } from '../store';
import type { Batch, SourcePage } from '../types';
import { SheetViewer } from './SheetViewer';

const statusLabels: Record<string, string> = {
  ready: '등록 완료',
  queued: '대기 중',
  running: '분석 중',
  interrupted: '분석 중단',
  completed: '분석 완료',
  completed_with_errors: '일부 실패',
};

function percentComplete(processed: number, total: number) {
  if (!total || !processed) return 0;
  if (processed >= total) return 100;
  return Math.min(99, Math.max(1, Math.round((processed / total) * 100)));
}

export function AnalysisPage() {
  const { refresh, showToast, busy, perform } = useStore();
  const [progress, setProgress] = useState<Batch[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [retryVersion, setRetryVersion] = useState(0);
  const [preview, setPreview] = useState<{ batch: Batch; data: SourcePage }>();
  const [previewLoading, setPreviewLoading] = useState(false);
  const previewRequest = useRef(0);
  const [search] = useSearchParams();
  const navigate = useNavigate();
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        let ids = [...new Set(search.getAll('batch'))];
        if (!ids.length) {
          const batches = await api.batches();
          const activeBatches = batches.filter((b) => ['queued', 'running'].includes(b.status));
          ids = (
            activeBatches.length
              ? activeBatches
              : batches.filter((b) => b.targets.length).slice(0, 1)
          ).map((b) => b.id);
        }
        const values = await Promise.all(ids.map((id) => api.progress(id)));
        if (!active) return;
        setProgress(values);
        setLoaded(true);
        setLoadError('');
        if (values.some((b) => ['queued', 'running'].includes(b.status)))
          timer = window.setTimeout(() => {
            void poll();
          }, 2000);
        else await refresh();
      } catch (e) {
        if (!active) return;
        const message = e instanceof Error ? e.message : String(e);
        setLoaded(true);
        setLoadError(
          message === '대상을 찾지 못했습니다.'
            ? '현재 작업에 없는 분석입니다. 새 파일을 등록해 주세요.'
            : message,
        );
      }
    };
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [refresh, showToast, search, retryVersion]);
  const loadPreview = async (batch: Batch, page = 1) => {
    const requestId = ++previewRequest.current;
    setPreviewLoading(true);
    try {
      const data = await api.sourcePage(batch.id, page);
      if (requestId === previewRequest.current) setPreview({ batch, data });
    } catch (error) {
      showToast(error instanceof Error ? error.message : String(error));
    } finally {
      if (requestId === previewRequest.current) setPreviewLoading(false);
    }
  };
  const total = progress.reduce((count, file) => count + file.targets.length, 0);
  const success = progress.reduce((count, file) => count + file.done, 0);
  const failed = progress.reduce((count, file) => count + file.failed, 0);
  const overall = percentComplete(success + failed, total);
  return (
    <main className="page">
      <PageHeader
        title="AI 분석 진행 상황"
        desc="파일별 처리 현황입니다. 분석이 끝난 민원부터 검토함에서 확인할 수 있습니다."
      />
      {loadError && (
        <section className="card">
          <p className="empty" role="alert">
            {loadError}
          </p>
        </section>
      )}
      {progress.length === 0 ? (
        !loadError && (
          <section className="card">
            <p className="empty">
              {loaded ? '아직 시작한 분석이 없습니다.' : '분석 현황을 불러오는 중…'}
            </p>
          </section>
        )
      ) : (
        <>
          <section className="card analysis-overview" aria-labelledby="analysis-total-title">
            <div className="analysis-heading">
              <h2 id="analysis-total-title" className="card-title">
                전체 진행률 · 파일 {fmt(progress.length)}개
              </h2>
              <strong className="analysis-percent">{fmt(overall)}%</strong>
            </div>
            <ProgressBar label="전체 진행률" percent={overall} height={8} />
            <p className="note-muted">
              전체 {fmt(total)}건 중 {fmt(success + failed)}건 처리 · 성공 {fmt(success)}건 · 실패{' '}
              {fmt(failed)}건
            </p>
          </section>
          <section className="card analysis-files" aria-label="파일별 진행률">
            {progress.map((p) => {
              const percentage = percentComplete(p.done + p.failed, p.targets.length);
              return (
                <section className="analysis-file" key={p.id}>
                  <div className="analysis-heading">
                    <h3 className="file-name">{p.name}</h3>
                    <div className="analysis-status">
                      <Chip tone={p.failed ? 'warn' : 'info'}>
                        {statusLabels[p.status] ?? p.status}
                      </Chip>
                      <strong className="analysis-percent">{fmt(percentage)}%</strong>
                    </div>
                  </div>
                  <ProgressBar label={`${p.name} 진행률`} percent={percentage} height={8} />
                  <div className="analysis-counts note-muted">
                    <span>대상 {fmt(p.targets.length)}건</span>
                    <span>성공 {fmt(p.done)}건</span>
                    <span>실패 {fmt(p.failed)}건</span>
                    {(p.count ?? 0) > p.targets.length && (
                      <span>대상 외 {fmt((p.count ?? 0) - p.targets.length)}건</span>
                    )}
                  </div>
                  <div className="analysis-actions">
                    <Button
                      variant="secondary"
                      disabled={!p.count || previewLoading}
                      onClick={() => {
                        void loadPreview(p);
                      }}
                    >
                      원본 {fmt(p.count ?? 0)}건 미리보기
                    </Button>
                    {['queued', 'running'].includes(p.status) && (
                      <Button
                        variant="secondary"
                        disabled={busy || p.stopRequested}
                        onClick={() => {
                          void perform(
                            () => api.stopBatch(p.id),
                            '진행 중인 건을 저장한 뒤 분석을 중단합니다.',
                          );
                        }}
                      >
                        {p.stopRequested ? '진행 중인 건 저장 후 중단 중…' : '분석 중단'}
                      </Button>
                    )}
                    {p.status === 'interrupted' && (
                      <Button
                        variant="secondary"
                        disabled={busy || !p.targets.length}
                        onClick={async () => {
                          const restarted = await perform(() => api.analyze(p.id, p.targets));
                          if (restarted) setRetryVersion((version) => version + 1);
                        }}
                      >
                        이 파일 다시 분석
                      </Button>
                    )}
                  </div>
                  {!!p.errors.length && (
                    <details className="note-warn">
                      <summary>입력 오류 {fmt(p.errors.length)}건</summary>
                      {p.errors.slice(0, 100).map((e, i) => (
                        <p key={i}>
                          {e.row ? `${e.row}행 · ` : ''}
                          {e.id ? `${e.id} · ` : ''}
                          {explainInputError(e.code)}
                        </p>
                      ))}
                    </details>
                  )}
                  {!!p.analysisErrors.length && (
                    <details className="note-warn">
                      <summary>분석 오류 {fmt(p.analysisErrors.length)}건</summary>
                      {p.analysisErrors.slice(0, 100).map((e, i) => (
                        <p key={i}>
                          {e.id} · {e.error}
                        </p>
                      ))}
                    </details>
                  )}
                </section>
              );
            })}
          </section>
        </>
      )}
      <div className="footer-bar">
        <Button variant="secondary" onClick={() => navigate('/')}>
          새 파일 등록
        </Button>
        <Button onClick={() => navigate('/review')}>검토함으로</Button>
      </div>
      {preview && (
        <SheetViewer
          fileName={preview.batch.name}
          rows={preview.data.items}
          total={preview.data.total}
          withClassification={false}
          page={preview.data.page}
          loading={previewLoading}
          onPageChange={(page) => {
            void loadPreview(preview.batch, page);
          }}
          onClose={() => {
            previewRequest.current += 1;
            setPreview(undefined);
            setPreviewLoading(false);
          }}
        />
      )}
    </main>
  );
}
