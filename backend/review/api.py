"""검토 담당 API — 주소는 모두 /api/review/ 로 시작한다.

| 주문   | 주소                                   | 하는 일                         |
|--------|----------------------------------------|---------------------------------|
| GET    | /api/review/complaints                 | 민원 목록 (원본 + AI + 사람 결과) |
| GET    | /api/review/complaints/{id}            | 민원 1건                         |
| PATCH  | /api/review/complaints/{id}            | 분류·처리부서 수정               |
| POST   | /api/review/approve                    | 승인 (1건 또는 여러 건)          |
| POST   | /api/review/complaints/{id}/hold       | 보류 (사유 필수)                 |
| POST   | /api/review/complaints/{id}/reopen     | 승인·보류 취소 → 다시 검토       |
| GET    | /api/review/events                     | 처리 이력                        |
| POST   | /api/review/mails                      | 부서 메일 발송 (엑셀 첨부)       |
| GET    | /api/review/mails                      | 발송 기록                        |
| GET    | /api/review/config                     | 메일 모드 등 설정 확인           |
"""
import json
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.review import mailer
from backend.review.source import load_ai_results, load_vocs
from backend.review.store import ReviewStore
from backend.review.taxonomy import DEPT_FULL_NAME, KEYS, empty_classification

router = APIRouter(prefix="/api/review", tags=["review"])
MAX_ATTACHMENT = 10 * 1024 * 1024

_store = None


def store():
    global _store
    if _store is None:
        _store = ReviewStore()
    return _store


# ---------- 원본 + AI + 사람 결과 합치기 ----------
def merge(row, ai, rev):
    ai = ai or {}
    rev = rev or {}
    ai_cls = ai.get("classification") or empty_classification()
    human = rev.get("classification") or {}
    classification = {**empty_classification(), **ai_cls, **human}
    # 확인할 부분: 값이 비어 있고 사람이 아직 정하지 않은 칸 (비고는 비어 있어도 됨)
    flags = [k for k in KEYS if k != "note" and not classification.get(k) and k not in human]
    if row.get("hasPii"):
        flags.insert(0, "개인정보")
    ai_dept = ai.get("aiDepartment") or rev.get("aiDepartment") or ""
    note = None
    if ai_dept and not ai_cls.get("dept"):
        note = f"AI 추천 부서 '{ai_dept}'는 8개 처리부서에 바로 대응되지 않아요. 직접 골라 주세요."
    return dict(
        id=row["id"],
        fileName=row["fileName"],
        record=row["record"],
        original=row["original"],
        summary=ai.get("summary") or "",
        classification=classification,
        aiClassification=ai_cls,
        flags=flags,
        aiNote=note,
        reason=ai.get("reason") or ("AI 분석 결과가 아직 없어요. 담당자가 직접 분류해 주세요." if not ai else ""),
        status=rev.get("status", "review"),
        holdReason=rev.get("holdReason", ""),
        aiDepartment=ai_dept,
        updatedAt=rev.get("updatedAt"),
        updatedBy=rev.get("updatedBy"),
    )


def _rows_by_id():
    return {r["id"]: r for r in load_vocs()}


def _one(voc_id, rows=None, ai=None):
    rows = rows if rows is not None else _rows_by_id()
    if voc_id not in rows:
        raise HTTPException(404, f"민원을 찾을 수 없습니다: {voc_id}")
    ai = ai if ai is not None else load_ai_results()
    return merge(rows[voc_id], ai.get(voc_id), store().review(voc_id))


# ---------- 조회 ----------
@router.get("/complaints")
def list_complaints(status: str | None = None):
    ai, reviews = load_ai_results(), store().all_reviews()
    items = [merge(r, ai.get(r["id"]), reviews.get(r["id"])) for r in load_vocs()]
    return [c for c in items if c["status"] == status] if status else items


@router.get("/complaints/{voc_id}")
def get_complaint(voc_id: str):
    return _one(voc_id)


# ---------- 수정 ----------
class Patch(BaseModel):
    changes: dict[str, str] = Field(..., description='예: {"cause1": "시설물", "dept": "시설"}')
    actor: str = Field("", max_length=50)


@router.patch("/complaints/{voc_id}")
def patch_complaint(voc_id: str, body: Patch):
    current = _one(voc_id)
    if current["status"] == "sent":
        raise HTTPException(409, "이미 부서에 발송한 민원은 수정할 수 없습니다")
    bad = [k for k in body.changes if k not in KEYS]
    if bad or not body.changes:
        raise HTTPException(422, f"알 수 없는 항목입니다: {bad} (가능: {KEYS})")
    if any(len(v) > 50 for v in body.changes.values()):
        raise HTTPException(422, "값이 너무 깁니다 (50자 이하)")
    if "dept" in body.changes and body.changes["dept"] not in ("", *DEPT_FULL_NAME):
        raise HTTPException(422, f"처리부서는 {list(DEPT_FULL_NAME)} 중 하나여야 합니다")
    store().set_classification(voc_id, body.changes, body.actor, current["aiDepartment"])
    return _one(voc_id)


# ---------- 승인·보류 ----------
class Approve(BaseModel):
    ids: list[str] = Field(..., min_length=1, max_length=5000)
    actor: str = Field("", max_length=50)


@router.post("/approve")
def approve(body: Approve):
    rows, ai = _rows_by_id(), load_ai_results()
    approved, skipped = [], []
    for voc_id in dict.fromkeys(body.ids):
        if voc_id not in rows:
            skipped.append(dict(id=voc_id, reason="없는 민원"))
            continue
        c = _one(voc_id, rows, ai)
        if c["status"] in ("approved", "sent"):
            skipped.append(dict(id=voc_id, reason="이미 승인됨" if c["status"] == "approved" else "이미 발송됨"))
            continue
        if not c["classification"].get("dept"):
            skipped.append(dict(id=voc_id, reason="처리부서가 비어 있음"))
            continue
        store().set_status(
            voc_id, "approved", body.actor, "승인",
            {"dept": c["classification"]["dept"], "aiDepartment": c["aiDepartment"]},
            ai_department=c["aiDepartment"],
        )
        approved.append(voc_id)
    return dict(
        approved=approved,
        skipped=skipped,
        complaints=[_one(i, rows, ai) for i in approved],
    )


class Hold(BaseModel):
    reason: str = Field(..., min_length=1, max_length=300)
    actor: str = Field("", max_length=50)


@router.post("/complaints/{voc_id}/hold")
def hold(voc_id: str, body: Hold):
    c = _one(voc_id)
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "보류 사유를 입력하세요")
    if c["status"] == "sent":
        raise HTTPException(409, "이미 발송한 민원은 보류할 수 없습니다")
    store().set_status(voc_id, "hold", body.actor, "보류", {"reason": reason}, hold_reason=reason)
    return _one(voc_id)


class Actor(BaseModel):
    actor: str = Field("", max_length=50)


@router.post("/complaints/{voc_id}/reopen")
def reopen(voc_id: str, body: Actor):
    c = _one(voc_id)
    if c["status"] == "sent":
        raise HTTPException(409, "이미 발송한 민원은 되돌릴 수 없습니다")
    if c["status"] == "review":
        return c
    store().set_status(voc_id, "review", body.actor, "되돌림", {"from": c["status"]})
    return _one(voc_id)


# ---------- 이력 ----------
@router.get("/events")
def events(limit: int = 200, vocId: str | None = None):
    return store().events(min(max(limit, 1), 1000), vocId)


# ---------- 메일 ----------
@router.get("/config")
def config():
    cfg = mailer.config()
    return dict(mailMode=cfg["mode"], allowedTo=cfg["allowed"], sender=cfg["sender"])


@router.post("/mails")
async def send_mail(
    dept: Annotated[str, Form()],
    to: Annotated[str, Form()],
    subject: Annotated[str, Form(max_length=200)],
    body: Annotated[str, Form(max_length=5000)],
    ids: Annotated[str, Form(description='보낼 민원 번호 JSON 배열. 예: ["900001","900002"]')],
    actor: Annotated[str, Form(max_length=50)] = "",
    file: Annotated[UploadFile | None, File()] = None,
):
    if dept not in DEPT_FULL_NAME:
        raise HTTPException(422, f"처리부서는 {list(DEPT_FULL_NAME)} 중 하나여야 합니다")
    try:
        voc_ids = list(dict.fromkeys(str(i) for i in json.loads(ids)))
    except (ValueError, TypeError):
        raise HTTPException(422, "ids는 JSON 배열이어야 합니다")
    if not voc_ids:
        raise HTTPException(422, "보낼 민원이 없습니다")
    rows, ai = _rows_by_id(), load_ai_results()
    for voc_id in voc_ids:
        c = _one(voc_id, rows, ai)
        if c["status"] != "approved" or c["classification"]["dept"] != dept:
            raise HTTPException(409, f"{voc_id}: '{dept}'로 승인된 민원만 보낼 수 있습니다 (현재 {c['status']})")
    attachment, file_name = None, None
    if file is not None:
        attachment = await file.read(MAX_ATTACHMENT + 1)
        if len(attachment) > MAX_ATTACHMENT:
            raise HTTPException(413, "첨부 파일은 10MB 이하만 보낼 수 있습니다")
        file_name = file.filename or "voc.xlsx"
        if not file_name.lower().endswith(".xlsx"):
            raise HTTPException(422, "엑셀(.xlsx) 파일만 첨부할 수 있습니다")
    try:
        mode = mailer.send(to, subject, body, attachment, file_name or "voc.xlsx")
    except mailer.MailError as e:
        store().log_mail(dept, to, subject, voc_ids, file_name, mailer.config()["mode"], "실패", str(e), actor)
        raise HTTPException(502, str(e))
    for voc_id in voc_ids:
        store().set_status(voc_id, "sent", actor, "발송완료", {"dept": dept, "to": to})
    mail_id = store().log_mail(dept, to, subject, voc_ids, file_name, mode, "성공", None, actor)
    return dict(mailId=mail_id, mode=mode, sent=voc_ids)


@router.get("/mails")
def mails(limit: int = 200):
    return store().mails(min(max(limit, 1), 1000))
