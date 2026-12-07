import { useEffect, useRef, useState, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import uploadIcon from '../assets/icon-upload.svg';
import { Button, fmt, PageHeader } from '../components/ui';
import { api } from '../lib/api';
import { explainInputError } from '../lib/excel';
import { useStore } from '../store';
import type { Batch } from '../types';

interface PickedFile {
  key: string;
  file: File;
  selected: boolean;
  batch?: Batch;
  finished?: boolean;
  skipped?: boolean;
  error?: string;
}

const LAST_ANALYSIS_PATH = 'vocLastAnalysisPath';

const isSelectable = (item: PickedFile) => !item.finished && item.batch?.count !== 0;

function progressPath(batches: Batch[]): string {
  const params = new URLSearchParams(batches.map((batch) => ['batch', batch.id]));
  return `/analysis?${params}`;
}

export function UploadPage() {
  const { files, busy, perform, refresh, showToast } = useStore();
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const referenceRef = useRef<HTMLInputElement>(null);
  const mounted = useRef(false);
  const [picked, setPicked] = useState<PickedFile[]>([]);
  const [over, setOver] = useState(false);
  const [working, setWorking] = useState(false);
  const [phase, setPhase] = useState('');
  const [useExcelReference, setUseExcelReference] = useState(true);
  const [token, setToken] = useState(() => sessionStorage.getItem('vocReviewToken') ?? '');
  const inProgress = files.filter((file) => ['queued', 'running'].includes(file.status));
  const submitted = picked.flatMap((item) =>
    item.finished && !item.skipped && item.batch ? [item.batch] : [],
  );
  const savedPath = sessionStorage.getItem(LAST_ANALYSIS_PATH);
  const savedIds = new URLSearchParams(savedPath?.split('?')[1]).getAll('batch');
  const lastBatches = savedIds.flatMap((id) => files.filter((file) => file.id === id));
  const selectable = picked.filter(isSelectable);
  const pending = selectable.filter((item) => item.selected);
  const allSelected = selectable.length > 0 && pending.length === selectable.length;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const addFiles = (list: FileList | null) => {
    if (!list?.length || busy || working) return;
    const candidates = Array.from(list);
    const valid = candidates.filter((file) => /\.xlsx$/i.test(file.name));
    if (valid.length !== candidates.length) showToast('엑셀(.xlsx) 파일만 추가할 수 있습니다.');
    setPicked((current) => {
      const merged = new Map(current.map((item) => [item.key, item]));
      for (const file of valid) {
        const key = JSON.stringify([file.name, file.size, file.lastModified]);
        if (!merged.has(key)) merged.set(key, { key, file, selected: true });
      }
      return [...merged.values()];
    });
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    addFiles(event.dataTransfer.files);
  };

  const start = async () => {
    if (busy || working || !pending.length) return;
    setWorking(true);
    const items = [...picked];
    const update = (index: number, changes: Partial<PickedFile>) => {
      items[index] = { ...items[index], ...changes };
      setPicked([...items]);
    };
    try {
      const result = await perform(async () => {
        setPhase('파일을 등록하는 중…');
        for (const [index, item] of items.entries()) {
          if (!item.selected || item.finished || item.batch) continue;
          try {
            const batch = await api.upload(item.file, '', useExcelReference);
            update(index, {
              batch,
              error: batch.count ? undefined : '등록할 수 있는 민원 행이 없습니다.',
            });
          } catch (error) {
            update(index, { error: error instanceof Error ? error.message : String(error) });
          }
        }

        setPhase('AI 분석을 요청하는 중…');
        const queuedIds = new Set(
          items.flatMap((item) => (item.finished ? (item.batch?.targets ?? []) : [])),
        );
        for (const [index, item] of items.entries()) {
          if (!item.selected || item.finished || !item.batch?.count) continue;
          const targets = item.batch.ids.filter((id) => !queuedIds.has(id));
          if (!targets.length) {
            update(index, { finished: true, skipped: true, error: undefined });
            continue;
          }
          try {
            const batch = await api.analyze(
              item.batch.id,
              targets.length < item.batch.ids.length ? targets : undefined,
            );
            for (const id of batch.targets) queuedIds.add(id);
            update(index, { batch, finished: true, error: undefined });
          } catch (error) {
            update(index, { error: error instanceof Error ? error.message : String(error) });
          }
        }
        const batches = items.flatMap((item) =>
          item.finished && !item.skipped && item.batch ? [item.batch] : [],
        );
        if (batches.length) sessionStorage.setItem(LAST_ANALYSIS_PATH, progressPath(batches));
        return items;
      });
      if (!result || !mounted.current) return;
      const batches = result.flatMap((item) =>
        item.finished && !item.skipped && item.batch ? [item.batch] : [],
      );
      if (
        batches.length &&
        result.every(
          (item) =>
            !item.selected || (item.finished && !(item.skipped && item.batch?.errors.length)),
        )
      ) {
        const skipped = result.filter((item) => item.skipped).length;
        showToast(
          `파일 ${fmt(batches.length)}개 분석을 요청했습니다.${skipped ? ` 모든 접수번호가 중복인 파일 ${fmt(skipped)}개를 제외했습니다.` : ''}`,
        );
        navigate(progressPath(batches));
      }
    } finally {
      setWorking(false);
      setPhase('');
    }
  };

  return (
    <main className="page">
      <PageHeader
        title="민원 파일 등록"
        desc="처리할 엑셀 파일을 올려 주세요. AI 분석이 끝난 민원은 담당자가 검토·승인합니다."
      />
      <section
        className={`dropzone ${over ? 'is-over' : ''}`}
        onDragOver={(event) => {
          event.preventDefault();
          if (!busy && !working) setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        aria-label="파일 놓는 곳"
      >
        <img className="dropzone__icon" src={uploadIcon} width={40} height={40} alt="" />
        <div className="dropzone__text">
          <p className="dropzone__title">엑셀 파일을 여기에 놓아 주세요</p>
          <p className="dropzone__hint">
            여러 파일을 한 번에 선택할 수 있습니다. .xlsx · 파일당 최대 30MB
          </p>
        </div>
        <Button disabled={busy || working} onClick={() => inputRef.current?.click()}>
          파일 선택
        </Button>
        <input
          ref={inputRef}
          type="file"
          accept=".xlsx"
          multiple
          hidden
          aria-label="민원 엑셀 파일 선택"
          onChange={(event) => {
            addFiles(event.currentTarget.files);
            event.currentTarget.value = '';
          }}
        />
      </section>

      {picked.length > 0 && (
        <section className="card" aria-labelledby="picked-title" aria-busy={working}>
          <div className="section-heading">
            <h2 className="card-title" id="picked-title">
              추가한 파일 {fmt(picked.length)}개
            </h2>
            <label className="option-row">
              <input
                type="checkbox"
                checked={allSelected}
                ref={(input) => {
                  if (input) input.indeterminate = pending.length > 0 && !allSelected;
                }}
                disabled={busy || working || !selectable.length}
                onChange={(event) => {
                  const selected = event.currentTarget.checked;
                  setPicked((current) =>
                    current.map((item) => (isSelectable(item) ? { ...item, selected } : item)),
                  );
                }}
              />
              <span>전체 선택</span>
            </label>
          </div>
          <ul className="picked-files">
            {picked.map((item) => (
              <li className="upload-file" key={item.key}>
                <input
                  className="upload-file__check"
                  type="checkbox"
                  aria-label={`${item.file.name} 분석 대상으로 선택`}
                  checked={item.selected && isSelectable(item)}
                  disabled={busy || working || !isSelectable(item)}
                  onChange={(event) => {
                    const selected = event.currentTarget.checked;
                    setPicked((current) =>
                      current.map((entry) =>
                        entry.key === item.key ? { ...entry, selected } : entry,
                      ),
                    );
                  }}
                />
                <div className="file-meta">
                  <strong className="file-name">{item.file.name}</strong>
                  {item.finished && (
                    <span className="file-counts">
                      {item.skipped ? '이번 요청에서 모두 중복되어 제외됨' : '분석 요청 완료'}
                    </span>
                  )}
                  {item.error && (
                    <span className="note-warn" role="alert">
                      {explainInputError(item.error)}
                    </span>
                  )}
                  {!!item.batch?.errors.length && (!item.finished || item.skipped) && (
                    <details className="note-warn">
                      <summary>입력 오류 {fmt(item.batch.errors.length)}건</summary>
                      {item.batch.errors.slice(0, 100).map((error, index) => (
                        <p key={index}>
                          {error.row ? `${error.row}행 · ` : ''}
                          {error.id ? `${error.id} · ` : ''}
                          {explainInputError(error.code)}
                        </p>
                      ))}
                    </details>
                  )}
                </div>
                {!item.finished && (
                  <Button
                    variant="secondary"
                    className="btn--sm"
                    disabled={busy || working}
                    aria-label={`${item.file.name} 제외`}
                    onClick={() =>
                      setPicked((current) => current.filter((entry) => entry.key !== item.key))
                    }
                  >
                    제외
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <div className="analysis-start">
            <span className="note-muted" aria-live="polite">
              {phase || `선택 ${fmt(pending.length)}개 · 체크한 파일만 등록하고 분석합니다.`}
            </span>
            <Button
              disabled={busy || working || !pending.length}
              onClick={() => {
                void start();
              }}
            >
              {working
                ? '처리 중…'
                : submitted.length
                  ? '남은 파일 등록 및 분석'
                  : '등록 및 분석 시작'}
            </Button>
          </div>
        </section>
      )}

      <div className="footer-bar">
        <Button variant="secondary" disabled={working} onClick={() => navigate('/review')}>
          검토함 열기
        </Button>
        {(submitted.length > 0 || inProgress.length > 0 || lastBatches.length > 0) && (
          <Button
            variant="secondary"
            disabled={working}
            onClick={() =>
              navigate(
                submitted.length
                  ? progressPath(submitted)
                  : progressPath(lastBatches.length ? lastBatches : inProgress),
              )
            }
          >
            분석 진행 보기
          </Button>
        )}
      </div>
      <details className="advanced-settings">
        <summary>참고 자료·검토자 연결 설정</summary>
        <div className="upload-settings">
          <label className="option-row">
            <input
              type="checkbox"
              checked={useExcelReference}
              disabled={busy || working}
              onChange={(event) => setUseExcelReference(event.target.checked)}
            />
            <span>파일 등록 시 과거 배정을 참고 자료로 준비</span>
          </label>
          <Button
            className="btn--sm"
            variant="secondary"
            disabled={busy || working}
            onClick={() => referenceRef.current?.click()}
          >
            참고 자료 추가
          </Button>
          <input
            ref={referenceRef}
            type="file"
            accept=".xlsx"
            hidden
            onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              event.currentTarget.value = '';
              if (file)
                void perform(async () => {
                  const result = await api.seed(file);
                  showToast(
                    `참고 자료 ${result.registered}건 처리 · 부서 대응 없음 ${result.unmapped}건`,
                  );
                  return result;
                });
            }}
          />
          <label className="field">
            <span>검토자 토큰</span>
            <input
              className="input"
              type="password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="서버에서 토큰을 설정한 경우"
            />
          </label>
          <Button
            className="btn--sm"
            variant="secondary"
            disabled={busy || working}
            onClick={() => {
              sessionStorage.setItem('vocReviewToken', token);
              void refresh().catch((error: Error) => showToast(error.message));
            }}
          >
            연결 확인
          </Button>
        </div>
      </details>
    </main>
  );
}
