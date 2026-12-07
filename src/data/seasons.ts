// [AI] Codex(OpenAI), 2026-11-30. 민원 분석 페이지(시안 06) 구현. 기록부 14주차 #5
// 시안 기준 날짜. 공휴일 확정 후 확인 필요

export interface Season {
  id: string;
  name: string;
  start: string;
  end: string;
  kind: 'holiday' | 'break';
}

export const SEASONS: readonly Season[] = [
  { id: 'lunar-new-year', name: '설날 연휴', start: '2027-02-06', end: '2027-02-09', kind: 'holiday' },
  { id: 'may', name: '5월 연휴', start: '2026-05-01', end: '2026-05-06', kind: 'break' },
  { id: 'summer', name: '여름 휴가철', start: '2026-07-25', end: '2026-08-15', kind: 'break' },
  { id: 'chuseok', name: '추석 연휴', start: '2026-09-24', end: '2026-09-27', kind: 'holiday' },
  { id: 'october', name: '10월 연휴', start: '2026-10-03', end: '2026-10-09', kind: 'break' },
];
