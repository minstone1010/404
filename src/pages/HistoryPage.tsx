import { useEffect, useState } from 'react';
import { Button, PageHeader } from '../components/ui';
import { api } from '../lib/api';
import { useStore } from '../store';
import type { HistoryEvent } from '../types';

export function HistoryPage() {
  const [events, setEvents] = useState<HistoryEvent[]>([]);
  const { showToast } = useStore();
  useEffect(() => {
    let active = true;
    api
      .history()
      .then((history) => {
        if (active) {
          setEvents(history);
        }
      })
      .catch((e: Error) => showToast(e.message));
    return () => {
      active = false;
    };
  }, [showToast]);
  return (
    <main className="page">
      <PageHeader title="처리 이력" desc="수정·확인·승인·보류·재검토를 기록한 이력입니다." />
      <Button
        variant="secondary"
        onClick={() => {
          void api
            .history()
            .then((history) => {
              setEvents(history);
            })
            .catch((e: Error) => showToast(e.message));
        }}
      >
        갱신
      </Button>
      <section className="card history-card">
        <table className="history-table">
          <thead>
            <tr>
              <th>일시</th>
              <th>접수번호</th>
              <th>처리자</th>
              <th>작업</th>
              <th>상세</th>
            </tr>
          </thead>
          <tbody>
            {events.map((event) => (
              <tr key={event.id}>
                <td>{event.at}</td>
                <td>{event.voc_id}</td>
                <td>{event.actor}</td>
                <td>{event.action}</td>
                <td>
                  <details>
                    <summary>보기</summary>
                    <pre>{JSON.stringify(event.payload, null, 2)}</pre>
                  </details>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!events.length && <p className="empty">저장된 처리 이력이 없습니다.</p>}
      </section>
    </main>
  );
}
