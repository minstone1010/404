import { useRef, useState } from 'react';
import { Button, Chip, PageHeader } from '../components/ui';
import { api } from '../lib/api';
import { downloadVocWorkbook } from '../lib/excel';
import { useStore } from '../store';
import type { DepartmentRecords, DepartmentSummary } from '../types';
import { DepartmentMailComposer } from './DepartmentMailComposer';
import { SheetViewer } from './SheetViewer';

const deliveryFileName = (group: DepartmentSummary) => `KORAIL_VOC_${group.name}.xlsx`;
export function DeliveryPage() {
  const { departments, showToast } = useStore();
  const [mailGroup, setMailGroup] = useState<DepartmentSummary | null>(null);
  const viewRequest = useRef(0);
  const [viewing, setViewing] = useState<{
    group: DepartmentSummary;
    data: DepartmentRecords;
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const view = async (group: DepartmentSummary, page = 1, opening = true) => {
    const request = ++viewRequest.current;
    setLoading(true);
    try {
      const data = await api.departmentRecords(group.dept, page);
      if (viewRequest.current !== request) return;
      setViewing((current) =>
        opening || current?.group.dept === group.dept ? { group, data } : current,
      );
    } catch (e) {
      if (viewRequest.current === request) showToast(e instanceof Error ? e.message : String(e));
    } finally {
      if (viewRequest.current === request) setLoading(false);
    }
  };
  const closeMail = () => {
    viewRequest.current += 1;
    setLoading(false);
    setMailGroup(null);
  };
  const download = async (group: DepartmentSummary) => {
    if (loading) return;
    setLoading(true);
    try {
      const { items } = await api.departmentRecords(group.dept);
      if (!items.length) {
        showToast('현재 이 부서에 내려받을 승인 건이 없습니다.');
        return;
      }
      await downloadVocWorkbook(items, deliveryFileName(group));
    } catch (e) {
      showToast(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };
  return (
    <main className="page">
      <PageHeader
        title="부서별 엑셀 및 전송"
        desc="승인된 민원의 엑셀을 확인하거나 내려받고, 부서에 보낼 메일을 작성해 미리 볼 수 있습니다."
      />
      <section className="card">
        {departments.map((g) => (
          <div className="beta-file" key={g.dept}>
            <div className="file-row">
              <strong className="file-row__name">{g.name}</strong>
              <Chip tone={g.readyCount ? 'ok' : 'info'}>승인 {g.readyCount}건</Chip>
            </div>
            <div className="beta-controls">
              <Button
                variant="secondary"
                disabled={loading || !g.readyCount}
                onClick={() => {
                  void view(g);
                }}
              >
                엑셀 열어보기
              </Button>
              <Button
                variant="secondary"
                disabled={loading || !g.readyCount}
                onClick={() => {
                  void download(g);
                }}
              >
                엑셀 내려받기
              </Button>
              <Button
                variant="secondary"
                aria-label={`${g.name} 메일 작성하기`}
                disabled={loading}
                onClick={() => setMailGroup(g)}
              >
                메일 작성하기
              </Button>
            </div>
          </div>
        ))}
        {!departments.length && <p className="empty">서버 연결과 승인 상태를 확인하세요.</p>}
      </section>
      {mailGroup && (
        <DepartmentMailComposer
          key={mailGroup.dept}
          group={mailGroup}
          fileName={deliveryFileName(mailGroup)}
          attachmentOpen={viewing !== null}
          loading={loading}
          onPreviewAttachment={() => {
            void view(mailGroup);
          }}
          onClose={closeMail}
        />
      )}
      {viewing && (
        <SheetViewer
          fileName={deliveryFileName(viewing.group)}
          rows={viewing.data.items}
          total={viewing.data.total}
          page={viewing.data.page ?? 1}
          loading={loading}
          onPageChange={(page) => {
            void view(viewing.group, page, false);
          }}
          onDownload={() => {
            void download(viewing.group);
          }}
          onClose={() => setViewing(null)}
        />
      )}
    </main>
  );
}
