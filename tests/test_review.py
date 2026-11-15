"""검토 API 테스트 (AI 모델 없이 실행된다).

실행: python -m pytest tests/test_review.py -q
"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.review import api, mailer, source
from backend.review.dev_app import app
from backend.review.store import ReviewStore
from backend.review.taxonomy import dept_from_name

FIRST = "900001"
SECOND = "900002"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "_store", ReviewStore(tmp_path / "review.sqlite3"))
    monkeypatch.setattr(api, "load_ai_results", lambda: {})
    for key in ("SMTP_HOST", "MAIL_ALLOWED_TO"):
        monkeypatch.delenv(key, raising=False)
    outbox = tmp_path / "outbox"
    real_config = mailer.config
    monkeypatch.setattr(mailer, "config", lambda: {**real_config(), "outbox": outbox})
    c = TestClient(app)
    c.outbox = outbox
    return c


def set_dept(client, voc_id, dept="시설"):
    r = client.patch(f"/api/review/complaints/{voc_id}", json={"changes": {"dept": dept}, "actor": "홍길동"})
    assert r.status_code == 200, r.text
    return r.json()


def test_dept_from_name():
    assert dept_from_name("부산경남본부 시설처") == "시설"
    assert dept_from_name("KORAIL>부산경남본부>건축처") == "건축"
    assert dept_from_name("여객영업처") == "영업"
    assert dept_from_name("여객처") == ""
    assert dept_from_name("") == ""


def test_list_reads_dummy_excel_and_masks_pii(client):
    items = client.get("/api/review/complaints").json()
    assert len(items) == 2500
    first = items[0]
    assert first["id"] == FIRST and first["status"] == "review"
    assert first["record"]["title"] == "무궁화호 에어컨안나옴"
    # 원문 조각에는 개인정보 표시가 있고, record.question은 가려져 있다
    secrets = [p["text"] for p in first["original"]["question"] if p.get("pii")]
    assert secrets and all(s not in first["record"]["question"] for s in secrets)
    assert first["flags"][0] == "개인정보"


def test_patch_persists_and_records_history(client):
    c = set_dept(client, FIRST)
    assert c["classification"]["dept"] == "시설"
    assert "dept" not in c["flags"]
    # 새로 조회해도 남아 있다 (= 새로고침해도 유지)
    again = client.get(f"/api/review/complaints/{FIRST}").json()
    assert again["classification"]["dept"] == "시설" and again["updatedBy"] == "홍길동"
    ev = client.get("/api/review/events").json()[0]
    assert ev["action"] == "수정" and ev["detail"]["after"] == {"dept": "시설"}


def test_patch_rejects_unknown_key_and_dept(client):
    assert client.patch(f"/api/review/complaints/{FIRST}", json={"changes": {"x": "1"}}).status_code == 422
    assert client.patch(f"/api/review/complaints/{FIRST}", json={"changes": {"dept": "총무"}}).status_code == 422
    assert client.patch("/api/review/complaints/nope", json={"changes": {"dept": "시설"}}).status_code == 404


def test_approve_requires_dept_and_supports_bulk(client):
    set_dept(client, FIRST)
    r = client.post("/api/review/approve", json={"ids": [FIRST, SECOND, "nope"], "actor": "홍길동"}).json()
    assert r["approved"] == [FIRST]
    assert {s["id"]: s["reason"] for s in r["skipped"]} == {SECOND: "처리부서가 비어 있음", "nope": "없는 민원"}
    assert client.get(f"/api/review/complaints/{FIRST}").json()["status"] == "approved"
    assert len(client.get("/api/review/complaints", params={"status": "approved"}).json()) == 1


def test_hold_needs_reason_and_reopen(client):
    assert client.post(f"/api/review/complaints/{FIRST}/hold", json={"reason": "  "}).status_code == 422
    c = client.post(f"/api/review/complaints/{FIRST}/hold", json={"reason": "부서 확인 중", "actor": "홍길동"}).json()
    assert c["status"] == "hold" and c["holdReason"] == "부서 확인 중"
    c = client.post(f"/api/review/complaints/{FIRST}/reopen", json={"actor": "홍길동"}).json()
    assert c["status"] == "review"
    actions = [e["action"] for e in client.get("/api/review/events").json()]
    assert actions[:2] == ["되돌림", "보류"]


def send(client, ids, dept="시설", to="test@example.com", file=b"PK fake xlsx"):
    return client.post(
        "/api/review/mails",
        data=dict(dept=dept, to=to, subject="[VOC] 시설처 민원", body="안녕하세요", ids=json.dumps(ids), actor="홍길동"),
        files={"file": ("KORAIL_VOC_시설처.xlsx", file, "application/octet-stream")},
    )


def test_mail_file_mode_marks_sent_and_logs(client):
    set_dept(client, FIRST)
    client.post("/api/review/approve", json={"ids": [FIRST]})
    r = send(client, [FIRST])
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "file"
    assert len(list(client.outbox.glob("*.eml"))) == 1
    assert client.get(f"/api/review/complaints/{FIRST}").json()["status"] == "sent"
    log = client.get("/api/review/mails").json()[0]
    assert log["result"] == "성공" and log["vocIds"] == [FIRST]
    # 발송한 민원은 더 수정할 수 없다
    assert client.patch(f"/api/review/complaints/{FIRST}", json={"changes": {"dept": "안전"}}).status_code == 409


def test_mail_only_approved_same_dept(client):
    set_dept(client, FIRST)
    assert send(client, [FIRST]).status_code == 409  # 아직 승인 안 됨
    client.post("/api/review/approve", json={"ids": [FIRST]})
    assert send(client, [FIRST], dept="안전").status_code == 409  # 다른 부서


def test_mail_failure_is_logged(client, monkeypatch):
    monkeypatch.setenv("MAIL_ALLOWED_TO", "allowed@example.com")
    set_dept(client, FIRST)
    client.post("/api/review/approve", json={"ids": [FIRST]})
    r = send(client, [FIRST], to="other@example.com")
    assert r.status_code == 502 and "허용되지 않은" in r.json()["detail"]
    log = client.get("/api/review/mails").json()[0]
    assert log["result"] == "실패"
    assert client.get(f"/api/review/complaints/{FIRST}").json()["status"] == "approved"


def test_ai_results_are_read_only_and_mapped(tmp_path):
    db = tmp_path / "voc.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE analyses (id TEXT PRIMARY KEY, signature TEXT, payload TEXT)")
        payload = {"analysis": {"request_summary": "냉방 고장 개선 요청"},
                   "ranking": [{"department": "부산경남본부 차량처"}], "recommendation": {"reason": "유사 사례 5건"}}
        con.execute("INSERT INTO analyses VALUES (?,?,?)", (FIRST, "sig", json.dumps(payload, ensure_ascii=False)))
    ai = source.load_ai_results(db)
    assert ai[FIRST]["classification"]["dept"] == "차량"
    assert ai[FIRST]["summary"] == "냉방 고장 개선 요청"
    row = {r["id"]: r for r in source.load_vocs()}[FIRST]
    merged = api.merge(row, ai[FIRST], {"classification": {"dept": "시설"}})
    assert merged["classification"]["dept"] == "시설"  # 사람이 고른 값이 AI보다 우선
    assert merged["aiClassification"]["dept"] == "차량"  # AI 원래 값도 따로 보관
