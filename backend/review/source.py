"""민원 원본과 AI 결과를 읽는 곳 (팀원 영역과 만나는 유일한 지점).

- 민원 원본: 2안과 같은 엑셀(VOC_PATH)의 「원본(DB형식)」 시트를 읽는다.
  팀원의 업로드 기능이 생기면 load_vocs() 한 함수만 바꾸면 된다.
- AI 결과: 2안 서버가 outputs/voc.sqlite3에 저장한 분석 결과를 '읽기만' 한다.
  없으면 빈칸으로 두고 사람이 채운다.
"""
import json
import sqlite3
import threading
from pathlib import Path

from openpyxl import load_workbook

from backend.config import settings
from backend.review.taxonomy import dept_from_name, empty_classification

SHEET = "원본(DB형식)"

# channel_master(korail_voc_routing_master.xlsx) 기준 이름
CHANNEL_LABEL = {
    "WEB": "홈페이지",
    "APP": "코레일톡 앱",
    "EPL": "국민신문고",
    "SAF": "안전신문고",
    "STN": "역 접점(서면)",
    "DOC": "문서·우편·FAX",
    "CEO": "CEO대화방",
}
# 담당자 「시스템 양식」의 민원유형에 대응하는 값. 나머지는 원본에 없어서 빈칸.
COMPLAINT_KIND = {"EPL": "국민신문고", "SAF": "안전신문고"}

_cache = {"key": None, "rows": []}
_lock = threading.Lock()


def _text(v):
    return "" if v is None else str(v).strip()


def _mask(text, spans):
    """개인정보 구간을 가린 문장과, 화면에 표시할 조각 목록을 만든다."""
    parts, masked, pos = [], [], 0
    for s in sorted(spans, key=lambda s: s["start"]):
        start, end = int(s["start"]), int(s["end"])
        if start < pos or end > len(text) or start >= end:
            continue
        if start > pos:
            parts.append({"text": text[pos:start]})
            masked.append(text[pos:start])
        secret = text[start:end]
        parts.append({"text": secret, "pii": True})
        masked.append(secret[0] + "*" * (len(secret) - 1))
        pos = end
    if pos < len(text):
        parts.append({"text": text[pos:]})
        masked.append(text[pos:])
    return "".join(masked), parts


def _read_excel(path):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        headers = [_text(h) for h in next(it, ())]
        rows = []
        for values in it:
            r = dict(zip(headers, values))
            ident, body = _text(r.get("id")), _text(r.get("body"))
            if not ident or not body:
                continue
            try:
                spans = [s for s in json.loads(r.get("pii_spans") or "[]") if s.get("field") == "body"]
            except ValueError:
                spans = []
            question, parts = _mask(body, spans)
            code = _text(r.get("intake_channel")).split(" ")[0].upper()
            rows.append(
                dict(
                    id=ident,
                    fileName=Path(path).name,
                    record=dict(
                        receiptNo=ident,
                        complaintKind=COMPLAINT_KIND.get(code, ""),
                        channel=CHANNEL_LABEL.get(code, code or "미제공"),
                        registeredAt="",
                        receivedAt="",
                        dueAt="",
                        completedAt="",
                        demandType="",
                        title=_text(r.get("subject")) or f"민원 {ident}",
                        question=question,
                        answer="",
                        upperCompletion="",
                        completion="",
                        deptPath="",
                        handler="",
                    ),
                    original=dict(question=parts, answer=[], handler=""),
                    hasPii=bool(spans),
                )
            )
        return rows
    finally:
        wb.close()


def load_vocs(path=None):
    """민원 목록 (AI 결과·검토 결과 없이 원본만). 파일이 바뀌면 다시 읽는다."""
    path = Path(path or settings.voc_path)
    key = (str(path), path.stat().st_mtime)
    with _lock:
        if _cache["key"] != key:
            _cache["rows"] = _read_excel(path)
            _cache["key"] = key
        return _cache["rows"]


def load_ai_results(db_path=None):
    """2안 서버가 저장한 AI 결과를 {민원번호: {...}}로 돌려준다. 없으면 {}."""
    db_path = Path(db_path or settings.output / "voc.sqlite3")
    if not db_path.exists():
        return {}
    out = {}
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # 화면 분석 결과(manual_analyses)를 우선, 없으면 일괄 분석 결과(analyses)
            for table in ("analyses", "manual_analyses"):
                if table not in tables:
                    continue
                for ident, payload in db.execute(f"SELECT id, payload FROM {table}"):
                    try:
                        out[str(ident)] = _ai_view(json.loads(payload))
                    except (ValueError, TypeError, KeyError):
                        continue
    except sqlite3.Error:
        return {}
    return out


def _ai_view(payload):
    a = payload.get("analysis", {}) or {}
    ranking = payload.get("ranking", []) or []
    top = ranking[0]["department"] if ranking else ""
    classification = empty_classification()
    classification["dept"] = dept_from_name(top)
    summary = a.get("request_summary") or a.get("주요지") or ""
    return dict(
        summary=str(summary),
        classification=classification,
        aiDepartment=top,
        reason=str((payload.get("recommendation") or {}).get("reason") or ""),
    )
