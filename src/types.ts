import type { Classification, TaxonomyKey } from './data/taxonomy';

export type ChipTone = 'warn' | 'ok' | 'info' | 'bad' | 'neutral';

/** 코레일 민원 파일 한 행 (출력 엑셀 A~O열). 질문·답변·처리자는 가린 값이에요. */
export interface VocRecord {
  receiptNo: string; // 접수번호 000-00000000
  complaintKind: string; // 민원유형 (불편개선, 국민신문고 …)
  channel: string; // 유입경로 (홈페이지, 고객센터, 방문(접점), 신문고 …)
  registeredAt: string; // YYYY-MM-DD hh:mm:ss
  receivedAt: string;
  dueAt: string;
  completedAt: string;
  demandType: string; // 고객요구유형 (물적요인 …, 공란 가능)
  title: string;
  question: string; // 가린 질문
  answer: string; // 가린 답변
  upperCompletion: string; // 상위완료유형
  completion: string; // 완료유형
  deptPath: string; // 처리부서 경로 (가리지 않음)
  handler: string; // 가린 처리자
}

/** 개인정보 표시를 위해 원문을 조각으로 나눈 것 */
export type TextPart = { text: string; pii?: boolean };

/** 코드 검증·추천 근거 등에서 담당자의 추가 확인이 필요한 항목 */
export type ReviewFlag = '개인정보' | TaxonomyKey;

export type ComplaintStatus = 'pending' | 'review' | 'hold' | 'approved' | 'sent';

export interface Complaint {
  /** 표에 보이는 짧은 번호 */
  id: string;
  fileName: string;
  record: VocRecord;
  /** 원문 (권한 있는 검토자만) */
  original?: { question: TextPart[]; answer: TextPart[]; handler: string };
  summary: string; // AI 한 줄 요약
  classification: Classification;
  /** 미해결 추가 확인 항목. 없어도 담당자의 최종 승인이 필요하다. */
  flags: ReviewFlag[];
  aiNote?: string;
  reason: string;
  status: ComplaintStatus;
  /** 과거 화면 예제의 표시값. 실제 승인 상태를 결정하지 않는다. */
  source?: 'auto';
  needsAttention?: boolean;
  analysisId?: string;
  latestAnalysisId?: string;
  reviewVersion?: number;
  approvalRevision?: number;
  holdReason?: string;
  initialClassification?: Classification;
  fieldReviews?: Record<
    string,
    { code: string; message: string; resolved: boolean; candidates?: string[] }
  >;
  reviewSummary?: string;
  recommendation?: {
    department: string;
    candidates: string[];
    ruleIds: string[];
    message: string;
    source?: string;
    suggestions?: { department: string; evidence: string; reason: string }[];
    historyConflict?: string | null;
    locationNote?: string | null;
    missingInformation?: string[];
    provisional?: boolean;
    comparableCount?: number;
    departmentCounts?: Record<string, number>;
    sourceCounts?: Record<string, number>;
    evidence?: { id: string; department: string; labelSource: string; mappingSource: string }[];
  };
  evidence?: Record<string, string>;
  similarCases?: SimilarResult;
}

/** 부서별 메일 발송 기록 */
export interface Delivery {
  sentAt: string;
  to: string;
  subject: string;
  count: number;
}

export interface UploadedFile {
  id: string;
  name: string;
  count: number | null;
  error?: string;
  /** 오류일 때 고를 수 있는 머리글 목록 */
  headers?: string[];
  missing?: string[];
}

export interface FileProgress {
  fileId: string;
  name: string;
  percent: number;
  reviewCount?: number;
}

export interface CauseTrend {
  cause: string;
  lastYear: number;
  thisYear: number;
}

export interface RepeatIssue {
  title: string;
  detail: string;
}

export interface Batch extends UploadedFile {
  ids: string[];
  errors: { row?: number; id?: string; code: string }[];
  duplicateCount: number;
  status: string;
  done: number;
  failed: number;
  targets: string[];
  percent?: number;
  analysisErrors: { id: string; error: string }[];
  analyzedCount?: number;
  pendingCount?: number;
  stopRequested?: boolean;
  concurrency?: number;
  registrationScope?: 'all' | 'sample';
  inputRowCount?: number;
  reference?: { registered: number; unmapped: number; provisionalMappings: number };
}

export interface SourceRow {
  id: string;
  sourceRow: number;
  record: VocRecord;
}
export interface SourcePage {
  items: SourceRow[];
  page: number;
  pageSize: number;
  total: number;
}
export type InboxStatus = 'all' | 'attention' | 'pending' | 'review' | 'hold' | 'approved';
export interface InboxPage {
  items: Complaint[];
  total: number;
  page: number;
  pageSize: number;
  counts: Record<InboxStatus, number>;
  analysisRunning: boolean;
}
export interface IntakeSummary {
  registeredCount: number;
  analyzedCount: number;
  pendingCount: number;
  approvedCount: number;
}
export interface SimilarCase {
  id: string;
  title: string;
  department: string;
  labelSource: string;
  score: number;
  comparable: boolean;
  exclusionReasons: string[];
}
export interface SimilarResult {
  status: string;
  comparableCount: number | null;
  departmentCounts: Record<string, number> | null;
  sourceCounts?: Record<string, number>;
  items: SimilarCase[];
  candidates?: SimilarCase[];
  availablePastCases?: number;
  examinedCases?: number;
  prefiltered?: boolean;
  poolLimited?: boolean;
}
export interface DepartmentSummary {
  dept: string;
  name: string;
  email: string | null;
  readyCount: number;
}
export interface DepartmentGroup extends DepartmentSummary {
  ready: Complaint[];
}
export type ExportRow = Pick<
  Complaint,
  'id' | 'status' | 'record' | 'classification' | 'flags' | 'approvalRevision'
>;
export interface DepartmentRecords {
  items: ExportRow[];
  total: number;
  page: number | null;
}
export interface Statistics {
  receivedCount: number;
  approvedCount: number;
  sentCount: number;
  receiptTrend: Record<string, number>;
  departments: Record<string, number>;
  causes: Record<string, number>;
  editRates: Record<
    string,
    { changed: number; filled: number; total: number; rate: number | null }
  >;
}
export interface HistoryEvent {
  id: number;
  voc_id: string;
  at: string;
  actor: string;
  action: string;
  payload: Record<string, unknown>;
}

export interface SeasonalReport {
  years: number[];
  cells: { month: string; topic: string; n: number; example: string | null }[];
}
