/**
 * 검토 서버(backend/review/api.py)에 주문하는 함수 모음.
 * 화면은 이 파일의 함수만 부르고, 주소(/api/review/...)는 여기에만 적어요.
 * 개발할 때는 vite.config.ts의 프록시가 /api 요청을 http://127.0.0.1:8001 로 넘겨줘요.
 */
import type { TaxonomyKey } from '../data/taxonomy';
import type { Complaint } from '../types';

const BASE = '/api/review';

export interface ApproveResult {
  approved: string[];
  skipped: { id: string; reason: string }[];
  complaints: Complaint[];
}

export interface ReviewEvent {
  id: number;
  vocId: string | null;
  action: string; // 수정 · 승인 · 보류 · 되돌림 · 발송완료 · 발송 · 발송실패
  detail: Record<string, unknown>;
  actor: string | null;
  at: string;
}

export interface MailLog {
  id: number;
  dept: string;
  to: string;
  subject: string;
  vocIds: string[];
  fileName: string | null;
  mode: 'smtp' | 'file';
  result: '성공' | '실패';
  error: string | null;
  actor: string | null;
  sentAt: string;
}

export interface ReviewConfig {
  mailMode: 'smtp' | 'file';
  allowedTo: string[];
  sender: string;
}

/** 서버가 보낸 오류 문장을 그대로 꺼내서 화면에 보여줄 수 있게 해요 */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    throw new Error('서버에 연결하지 못했어요. 서버가 켜져 있는지 확인해 주세요.');
  }
  if (!res.ok) {
    let message = `서버 오류 (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join(', ');
    } catch {
      /* 본문이 JSON이 아니면 기본 문장 */
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const reviewApi = {
  complaints: () => request<Complaint[]>('/complaints'),
  patch: (id: string, changes: Partial<Record<TaxonomyKey, string>>, actor: string) =>
    request<Complaint>(`/complaints/${encodeURIComponent(id)}`, json('PATCH', { changes, actor })),
  approve: (ids: string[], actor: string) => request<ApproveResult>('/approve', json('POST', { ids, actor })),
  hold: (id: string, reason: string, actor: string) =>
    request<Complaint>(`/complaints/${encodeURIComponent(id)}/hold`, json('POST', { reason, actor })),
  reopen: (id: string, actor: string) =>
    request<Complaint>(`/complaints/${encodeURIComponent(id)}/reopen`, json('POST', { actor })),
  events: (limit = 200) => request<ReviewEvent[]>(`/events?limit=${limit}`),
  mails: () => request<MailLog[]>('/mails'),
  config: () => request<ReviewConfig>('/config'),
  sendMail: (input: {
    dept: string;
    to: string;
    subject: string;
    body: string;
    ids: string[];
    actor: string;
    file: Blob;
    fileName: string;
  }) => {
    const form = new FormData();
    form.append('dept', input.dept);
    form.append('to', input.to);
    form.append('subject', input.subject);
    form.append('body', input.body);
    form.append('ids', JSON.stringify(input.ids));
    form.append('actor', input.actor);
    form.append('file', input.file, input.fileName);
    return request<{ mailId: number; mode: 'smtp' | 'file'; sent: string[] }>('/mails', { method: 'POST', body: form });
  },
};
