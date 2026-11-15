import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { reviewApi, type ApproveResult, type MailLog, type ReviewConfig } from './api/review';
import { currentUser, initialFiles } from './data/mock';
import type { TaxonomyKey, TaxonomyValue } from './data/taxonomy';
import type { Complaint, Delivery, UploadedFile } from './types';

type Dept = TaxonomyValue<'dept'>;

/**
 * 화면 전체가 같이 쓰는 데이터.
 * - files: 업로드 화면(팀원 담당)은 아직 가상 데이터
 * - complaints · deliveries: 검토 서버(/api/review)에서 받아요 → 새로고침해도 유지
 */
interface State {
  files: UploadedFile[];
  complaints: Complaint[];
  loading: boolean;
  loadError: string | null;
  deliveries: Partial<Record<Dept, Delivery>>;
  mailConfig: ReviewConfig | null;
  senderName: string;
  /** 담당자가 고친 메일 본문. null이면 기본 인사말을 써요. */
  mailBody: string | null;
}

type Action =
  | { type: 'addFiles'; files: UploadedFile[] }
  | { type: 'updateFile'; id: string; patch: Partial<UploadedFile> }
  | { type: 'removeFile'; id: string }
  | { type: 'resolveColumns'; id: string; column: string }
  | { type: 'loaded'; complaints: Complaint[]; mails: MailLog[]; config: ReviewConfig | null }
  | { type: 'loadFailed'; message: string }
  | { type: 'upsert'; complaints: Complaint[] }
  | { type: 'setSender'; name: string }
  | { type: 'setMailBody'; body: string | null };

/** 기본 메일 인사말 — 담당자가 고치면 다음 부서 메일에도 그대로 써요 */
export const defaultMailBody = (name: string) =>
  `안녕하세요.\n코레일 민원 VOC 담당자 ${name || 'OOO'}입니다.\n정리한 민원 보내드립니다.`;

const SENDER_KEY = 'voc.senderName';

/** 발송 기록 → 부서별 마지막 성공 발송 */
function toDeliveries(mails: MailLog[]): Partial<Record<Dept, Delivery>> {
  const out: Partial<Record<Dept, Delivery>> = {};
  for (const m of [...mails].reverse()) {
    if (m.result !== '성공') continue;
    const d = new Date(m.sentAt);
    out[m.dept as Dept] = {
      sentAt: `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`,
      to: m.to,
      subject: m.subject,
      count: m.vocIds.length,
    };
  }
  return out;
}

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case 'addFiles':
      return { ...state, files: [...state.files, ...action.files] };
    case 'updateFile':
      return { ...state, files: state.files.map((f) => (f.id === action.id ? { ...f, ...action.patch } : f)) };
    case 'removeFile':
      return { ...state, files: state.files.filter((f) => f.id !== action.id) };
    case 'resolveColumns':
      // 실제로는 고른 열 이름을 서버에 보내 다시 읽어요 (팀원 담당: 업로드)
      return {
        ...state,
        files: state.files.map((f) =>
          f.id === action.id ? { ...f, error: undefined, missing: undefined, count: f.count ?? 1240 } : f,
        ),
      };
    case 'loaded':
      return {
        ...state,
        loading: false,
        loadError: null,
        complaints: action.complaints,
        deliveries: toDeliveries(action.mails),
        mailConfig: action.config,
      };
    case 'loadFailed':
      return { ...state, loading: false, loadError: action.message };
    case 'upsert': {
      // 서버가 돌려준 최신 민원으로 바꿔 끼워요 (서버 저장이 성공한 뒤에만 화면이 바뀜)
      const byId = new Map(action.complaints.map((c) => [c.id, c]));
      return { ...state, complaints: state.complaints.map((c) => byId.get(c.id) ?? c) };
    }
    case 'setSender':
      return { ...state, senderName: action.name };
    case 'setMailBody':
      return { ...state, mailBody: action.body };
  }
}

interface Store extends State {
  dispatch: React.Dispatch<Action>;
  toast: string | null;
  showToast: (message: string) => void;
  /** 서버에서 민원·발송 기록을 다시 받아요 */
  reload: () => Promise<void>;
  /** 분류 한 칸 고치기 → 서버 저장 */
  setClass: (id: string, key: TaxonomyKey, value: string) => Promise<boolean>;
  approve: (ids: string[]) => Promise<ApproveResult | null>;
  hold: (id: string, reason: string) => Promise<boolean>;
  reopen: (id: string) => Promise<boolean>;
}

const StoreContext = createContext<Store | null>(null);

function savedSender() {
  try {
    return window.localStorage.getItem(SENDER_KEY) || currentUser.name;
  } catch {
    return currentUser.name;
  }
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, {
    files: initialFiles,
    complaints: [],
    loading: true,
    loadError: null,
    deliveries: {},
    mailConfig: null,
    senderName: savedSender(),
    mailBody: null,
  });
  const [toast, setToast] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const actor = useRef(state.senderName);

  const showToast = useCallback((message: string) => {
    setToast(message);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), 3200);
  }, []);

  const reload = useCallback(async () => {
    try {
      const [complaints, mails, config] = await Promise.all([
        reviewApi.complaints(),
        reviewApi.mails(),
        reviewApi.config().catch(() => null),
      ]);
      dispatch({ type: 'loaded', complaints, mails, config });
    } catch (e) {
      dispatch({ type: 'loadFailed', message: (e as Error).message });
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  // 처리자 이름은 이 브라우저에 기억해 둬요 (로그인 기능 대신)
  useEffect(() => {
    actor.current = state.senderName;
    try {
      window.localStorage.setItem(SENDER_KEY, state.senderName);
    } catch {
      /* 저장 못 해도 동작에는 문제 없음 */
    }
  }, [state.senderName]);

  const setClass = useCallback(
    async (id: string, key: TaxonomyKey, value: string) => {
      try {
        const updated = await reviewApi.patch(id, { [key]: value }, actor.current);
        dispatch({ type: 'upsert', complaints: [updated] });
        return true;
      } catch (e) {
        showToast(`저장하지 못했어요: ${(e as Error).message}`);
        return false;
      }
    },
    [showToast],
  );

  const approve = useCallback(
    async (ids: string[]) => {
      try {
        const result = await reviewApi.approve(ids, actor.current);
        dispatch({ type: 'upsert', complaints: result.complaints });
        return result;
      } catch (e) {
        showToast(`승인하지 못했어요: ${(e as Error).message}`);
        return null;
      }
    },
    [showToast],
  );

  const hold = useCallback(
    async (id: string, reason: string) => {
      try {
        dispatch({ type: 'upsert', complaints: [await reviewApi.hold(id, reason, actor.current)] });
        return true;
      } catch (e) {
        showToast(`보류하지 못했어요: ${(e as Error).message}`);
        return false;
      }
    },
    [showToast],
  );

  const reopen = useCallback(
    async (id: string) => {
      try {
        dispatch({ type: 'upsert', complaints: [await reviewApi.reopen(id, actor.current)] });
        return true;
      } catch (e) {
        showToast(`되돌리지 못했어요: ${(e as Error).message}`);
        return false;
      }
    },
    [showToast],
  );

  const value = useMemo(
    () => ({ ...state, dispatch, toast, showToast, reload, setClass, approve, hold, reopen }),
    [state, toast, showToast, reload, setClass, approve, hold, reopen],
  );
  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>;
}

export function useStore() {
  const store = useContext(StoreContext);
  if (!store) throw new Error('useStore는 StoreProvider 안에서만 쓸 수 있어요');
  return store;
}
