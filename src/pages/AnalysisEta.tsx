import { useEffect, useState } from 'react';
import type { Batch } from '../types';

type Sample = { start: number; initial: number; last: number; updated: number };

function remainingTime(seconds: number) {
  const s = Math.ceil(seconds);
  return `${Math.floor(s / 3600)}시간 ${Math.floor(s / 60) % 60}분 ${s % 60}초`;
}

function readSample(key: string, count: number): Sample {
  const now = Date.now();
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (
      saved &&
      saved.initial <= saved.last &&
      saved.last <= count &&
      saved.start <= saved.updated &&
      saved.updated <= now &&
      now - saved.updated < 300_000
    )
      return saved;
  } catch {
    /* Storage may be disabled. */
  }
  return { start: now, initial: count, last: count, updated: now };
}

function Countdown({
  storageKey,
  count,
  left,
}: {
  storageKey: string;
  count: number;
  left: number;
}) {
  const [sample, setSample] = useState(() => readSample(storageKey, count));
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  if (count !== sample.last) {
    const updated = Math.max(sample.updated, now);
    setSample(
      count < sample.last
        ? { start: updated, initial: count, last: count, updated }
        : { ...sample, last: count, updated },
    );
  }
  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(sample));
    } catch {
      /* Optional cache */
    }
  }, [storageKey, sample]);

  const processed = sample.last - sample.initial;
  const elapsed = sample.updated - sample.start;
  const seconds = processed > 0 ? ((left * elapsed) / processed + sample.updated - now) / 1000 : 0;
  return (
    <div className="analysis-eta" role="timer">
      <svg
        width="19"
        height="19"
        viewBox="0 0 20 20"
        stroke="currentColor"
        fill="none"
        strokeWidth="1.6"
        aria-hidden="true"
      >
        <circle cx="10" cy="10" r="8.5" />
        <path d="M10 4v6l4 2" />
      </svg>
      예상 남은 시간{' '}
      <strong>
        {elapsed < 10000 || processed < 1
          ? '처리 속도 측정 중…'
          : seconds > 0
            ? remainingTime(seconds)
            : '예상 시간 갱신 중…'}
      </strong>
    </div>
  );
}

export function AnalysisEta({ batches }: { batches: Batch[] }) {
  const active = batches.filter((b) => ['running', 'queued'].includes(b.status));
  if (!active.some((b) => b.status === 'running') || active.some((b) => b.stopRequested))
    return null;
  const key =
    'analysis-eta:' +
    batches
      .map((b) => b.id + '/' + b.targets.length)
      .sort()
      .join(',');
  const count = batches.reduce((sum, b) => sum + b.done + b.failed, 0);
  const left = active.reduce(
    (sum, b) => sum + Math.max(0, b.targets.length - b.done - b.failed),
    0,
  );
  return left ? <Countdown key={key} storageKey={key} count={count} left={left} /> : null;
}
