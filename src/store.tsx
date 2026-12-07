import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { api } from './lib/api';
import { TAXONOMY_VERSION } from './data/taxonomy';
import type { Batch, DepartmentSummary, IntakeSummary } from './types';

export const defaultMailBody = (name: string) =>
  `안녕하세요.\n코레일 민원 VOC 담당자 ${name || 'OOO'}입니다.\n정리한 민원 보내드립니다.`;
interface Store {
  files: Batch[];
  refreshVersion: number;
  departments: DepartmentSummary[];
  intake: IntakeSummary;
  senderName: string;
  setSenderName: (name: string) => void;
  mailBody: string | null;
  setMailBody: (body: string | null) => void;
  busy: boolean;
  error: string | null;
  toast: string | null;
  showToast: (message: string) => void;
  refresh: () => Promise<void>;
  perform: <T>(operation: () => Promise<T>, message?: string) => Promise<T | undefined>;
}
const StoreContext = createContext<Store | null>(null);
export function StoreProvider({ children }: { children: ReactNode }) {
  const [files, setFiles] = useState<Batch[]>([]);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [departments, setDepartments] = useState<DepartmentSummary[]>([]);
  const [intake, setIntake] = useState<IntakeSummary>({
    registeredCount: 0,
    analyzedCount: 0,
    pendingCount: 0,
    approvedCount: 0,
  });
  const [senderName, setSenderName] = useState('');
  const [mailBody, setMailBody] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const inFlight = useRef(false);
  const showToast = useCallback((message: string) => {
    setToast(message);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), 5000);
  }, []);
  const refresh = useCallback(async () => {
    const catalog = await api.catalog();
    if (catalog.version !== TAXONOMY_VERSION)
      throw new Error('서버의 분류 기준이 다릅니다. 화면을 새 버전으로 갱신하세요.');
    const [batches, groups, summary] = await Promise.all([
      api.batches(),
      api.departments(),
      api.intakeSummary(),
    ]);
    setFiles(batches);
    setDepartments(groups);
    setIntake(summary);
    setRefreshVersion((v) => v + 1);
    setError(null);
  }, []);
  const perform = useCallback(
    async <T,>(operation: () => Promise<T>, message?: string): Promise<T | undefined> => {
      if (inFlight.current) return undefined;
      inFlight.current = true;
      setBusy(true);
      try {
        await api.catalog();
        const result = await operation();
        await refresh();
        if (message) showToast(message);
        return result;
      } catch (e) {
        const message = e instanceof Error ? e.message : String(e);
        setError(message);
        showToast(message);
        return undefined;
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [refresh, showToast],
  );
  useEffect(() => {
    refresh().catch((e: Error) => setError(e.message));
    return () => window.clearTimeout(timer.current);
  }, [refresh]);
  const value = useMemo(
    () => ({
      files,
      refreshVersion,
      departments,
      intake,
      senderName,
      setSenderName,
      mailBody,
      setMailBody,
      busy,
      error,
      toast,
      showToast,
      refresh,
      perform,
    }),
    [
      files,
      refreshVersion,
      departments,
      intake,
      senderName,
      mailBody,
      busy,
      error,
      toast,
      showToast,
      refresh,
      perform,
    ],
  );
  return (
    <StoreContext.Provider value={value}>
      {error && (
        <div role="alert" className="backend-error">
          {error}{' '}
          <button
            onClick={() => {
              void refresh().catch((e: Error) => setError(e.message));
            }}
          >
            다시 연결
          </button>
        </div>
      )}
      {children}
    </StoreContext.Provider>
  );
}
export function useStore() {
  const store = useContext(StoreContext);
  if (!store) throw new Error('StoreProvider가 필요합니다.');
  return store;
}
