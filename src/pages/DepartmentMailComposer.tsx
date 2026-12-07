import { useLayoutEffect, useRef, useState, type FormEvent } from 'react';
import { Button, fmt } from '../components/ui';
import type { DepartmentSummary } from '../types';
import './department-mail-compose.css';

export function DepartmentMailComposer({
  group,
  fileName,
  attachmentOpen,
  loading,
  onPreviewAttachment,
  onClose,
}: {
  group: DepartmentSummary;
  fileName: string;
  attachmentOpen: boolean;
  loading: boolean;
  onPreviewAttachment: () => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [recipient, setRecipient] = useState(group.email ?? '');
  const [cc, setCc] = useState<string | null>(null);
  const count = fmt(group.readyCount);
  const [subject, setSubject] = useState(
    group.readyCount ? `[VOC] ${group.name} 승인 민원 ${count}건` : `[VOC] ${group.name} 민원 전달`,
  );
  const [body, setBody] = useState(
    group.readyCount
      ? `안녕하세요. 코레일 VOC 담당자입니다.\n\n${group.name}에서 처리할 승인 민원 ${count}건을 첨부합니다.\n확인 부탁드립니다. 감사합니다.`
      : '안녕하세요. 코레일 VOC 담당자입니다.\n\n',
  );
  const [previewComplete, setPreviewComplete] = useState(false);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || attachmentOpen) return;
    dialog.showModal();
    return () => dialog.close();
  }, [attachmentOpen]);

  const simulateSend = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (group.readyCount && recipient.trim() && subject.trim() && body.trim()) {
      setPreviewComplete(true);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="department-mail-compose"
      aria-labelledby="department-mail-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <form onSubmit={simulateSend} onChange={() => setPreviewComplete(false)}>
        <header className="department-mail-compose__head">
          <div>
            <h2 id="department-mail-title">{group.name}에 보낼 메일</h2>
            <p>승인 민원 {count}건</p>
          </div>
          <button
            className="drawer__close"
            type="button"
            aria-label="메일 작성 닫기"
            onClick={onClose}
          >
            ✕
          </button>
        </header>

        <div className="department-mail-compose__content">
          <div className="department-mail-compose__address">
            <label className="department-mail-compose__field">
              <span>받는 사람</span>
              <input
                className="input"
                type="email"
                placeholder="받는 사람 이메일"
                value={recipient}
                onChange={(event) => setRecipient(event.target.value)}
                required
              />
            </label>
            <button
              className="department-mail-compose__link"
              type="button"
              aria-expanded={cc !== null}
              onClick={() => {
                setCc(cc === null ? '' : null);
                setPreviewComplete(false);
              }}
            >
              {cc === null ? '+ 참조 추가' : '참조 제거'}
            </button>
          </div>
          {cc !== null && (
            <label className="department-mail-compose__field">
              <span>참조</span>
              <input
                className="input"
                type="email"
                placeholder="여러 주소는 쉼표로 구분"
                multiple
                value={cc}
                onChange={(event) => setCc(event.target.value)}
              />
            </label>
          )}
          <label className="department-mail-compose__field">
            <span>제목</span>
            <input
              className="input"
              value={subject}
              onChange={(event) => setSubject(event.target.value)}
              required
            />
          </label>
          <label className="department-mail-compose__field department-mail-compose__field--body">
            <span>본문</span>
            <textarea
              className="input textarea"
              rows={6}
              value={body}
              onChange={(event) => setBody(event.target.value)}
              required
            />
          </label>

          {group.readyCount > 0 ? (
            <div className="department-mail-compose__attachment">
              <span aria-hidden="true">XLSX</span>
              <div>
                <strong>{fileName}</strong>
                <p>{group.name} 승인 민원 {count}건</p>
              </div>
              <Button variant="secondary" disabled={loading} onClick={onPreviewAttachment}>
                {loading ? '불러오는 중…' : '첨부 엑셀 열어보기'}
              </Button>
            </div>
          ) : (
            <p className="department-mail-compose__empty">첨부할 승인 민원이 없습니다.</p>
          )}
        </div>

        <footer className="department-mail-compose__foot">
          <p role="status">
            {previewComplete ? '발송 시연을 완료했습니다.' : '시안에서는 실제 메일을 보내지 않습니다.'}
          </p>
          <div>
            <Button variant="secondary" onClick={onClose}>닫기</Button>
            <Button type="submit" disabled={loading || group.readyCount === 0}>
              발송 시연
            </Button>
          </div>
        </footer>
      </form>
    </dialog>
  );
}
