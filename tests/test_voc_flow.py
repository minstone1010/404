"""모델 추론은 고정 응답으로 대체하고 ID·승인·통계·검색·첨부의 업무 규칙을 검증한다."""

import copy
import io
import json
import time
from datetime import datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.analysis import analyze_complaint, validate_department_suggestions, validate_result
from backend.excel import normalize_receipt_no, read_voc_workbook
from backend.main import create_app
from backend.review.service import ReviewService
from backend.similarity import SimilarityService
from backend.stats import get_stats
from backend.storage import Conflict, Storage


class FakeQwen:
    model_id = "test-double"

    def call_qwen(self, title, question, catalog, retry=False):
        result = {
            "summary": "엘리베이터 복구 일정 안내 요청",
            "classification": {
                "journey": "역 방문",
                "category": "물적",
                "cause1": "시설물",
                "cause2": "고장",
                "place1": "역",
                "place2": "여객",
                "note": "엘리베이터",
            },
            "evidence": {k: "엘리베이터" for k in catalog["order"][:-1]},
            "entities": {
                "stations": ["오송역"],
                "facilities": ["엘리베이터"],
                "symptoms": ["고장"],
            },
            "departmentCandidates": [
                {"department": "시설", "evidenceId": "Q1", "reason": "역 엘리베이터 점검"}
            ],
            "departmentReviewReason": "jurisdiction",
        }
        return result, json.dumps(result, ensure_ascii=False)


class FakeEncoder:
    def encode(self, texts, **kwargs):
        return np.array([[1.0, 0.0, 0.0] for text in texts], dtype=np.float32)


def workbook(catalog, records=None, omit_sheet=None, omit_header=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "시스템 양식"
    columns = [c for c in catalog["columns"] if c["header"] != omit_header]
    ws.append([c["header"] for c in columns])
    for record in records or [record_for("0001")]:
        ws.append([record.get(c["key"], "") for c in columns])
    tax = wb.create_sheet("분석 항목(수기)")
    for i, key in enumerate(catalog["order"], 2):
        tax.cell(2, i, catalog["taxonomy"][key]["label"])
        for row, option in enumerate(catalog["taxonomy"][key]["options"], 3):
            tax.cell(row, i, option)
    if omit_sheet:
        del wb[omit_sheet]
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def record_for(voc_id, day=1, question=None):
    return {
        "receiptNo": voc_id,
        "receivedAt": datetime(2026, 10, day, 9),
        "title": "오송역 엘리베이터 고장 안내",
        "question": question
        or "오송역 엘리베이터 고장으로 복구 일정과 우회 경로 안내를 요청합니다.",
        "deptPath": "충북본부 시설처",
    }


@pytest.fixture
def services(tmp_path):
    storage = Storage(tmp_path)
    review = ReviewService(storage)
    similar = SimilarityService(storage, review, FakeEncoder())
    return storage, review, similar


def register(storage, records=None):
    data = workbook(storage.catalog, records)
    return storage.register(data, "입력.xlsx", read_voc_workbook(data, storage.catalog))


def analyze(storage, review, similar, voc_id="0001"):
    value = analyze_complaint(storage, FakeQwen(), similar, voc_id)
    review.ensure(value)
    return review.get(voc_id)


def approve(storage, review, similar, voc_id="0001", dept="건축"):
    item = review.get(voc_id)
    saved = review.save(
        voc_id,
        item["reviewVersion"],
        {"dept": dept},
        item["flags"],
        "관할 및 가림 확인",
        "tester",
    )
    return review.approve(
        [{"id": voc_id, "expectedReviewVersion": saved["reviewVersion"]}], "tester"
    )[0]


def test_id_normalization():
    assert normalize_receipt_no(902503.0) == "902503"
    assert normalize_receipt_no(" 0001 ") == "0001"
    assert normalize_receipt_no(1, "0000") == "0001"
    for bad in (None, "", True, 2.5, float("nan")):
        with pytest.raises(ValueError):
            normalize_receipt_no(bad)


@pytest.mark.parametrize("sheet", ["시스템 양식", "분석 항목(수기)"])
def test_required_sheet(services, sheet):
    storage, _, _ = services
    with pytest.raises(ValueError, match="SHEET_MISSING"):
        read_voc_workbook(workbook(storage.catalog, omit_sheet=sheet), storage.catalog)


def test_columns_empty_question_and_conflicting_duplicate(services):
    storage, _, _ = services
    with pytest.raises(ValueError, match="REQUIRED_COLUMNS"):
        read_voc_workbook(
            workbook(storage.catalog, omit_header="제목"), storage.catalog
        )
    empty = record_for("empty")
    empty["question"] = ""
    records = [
        record_for("same"),
        record_for("same"),
        record_for("conflict"),
        record_for("conflict", question="다른 내용"),
        empty,
    ]
    parsed = read_voc_workbook(workbook(storage.catalog, records), storage.catalog)
    assert [r["id"] for r in parsed["records"]] == ["same"]
    assert parsed["duplicateCount"] == 1
    assert {e["code"] for e in parsed["errors"]} == {
        "EMPTY_QUESTION",
        "DUPLICATE_ID_CONFLICT",
    }


def test_reimport_identity_and_source_conflict(services):
    storage, review, _ = services
    register(storage)
    assert register(storage)["duplicateCount"] == 1
    conflict = register(storage, [record_for("0001", question="변경된 원본")])
    assert (
        conflict["count"] == 0
        and conflict["errors"][0]["code"] == "EXISTING_ID_CONFLICT"
    )
    assert get_stats(storage, review)["receivedCount"] == 1
    assert storage.original("0001")["question"].startswith("오송역")


def test_validator_optional_blank_and_unknown_values(services):
    storage, _, _ = services
    raw, _ = FakeQwen().call_qwen("", "", storage.catalog)
    raw["classification"].update(note="", cause2="없는 값", category="")
    raw["entities"]["stations"] = ["없는역"]
    classification, entities, issues = validate_result(
        raw, "엘리베이터", "질문", storage.catalog
    )
    assert "note" not in issues
    assert (
        classification["cause2"] == "담당자 확인 필요"
        and issues["cause2"]["code"] == "INVALID_VALUE"
    )
    assert issues["category"]["code"] == "REQUIRED_MISSING"
    assert entities["stations"] == []


def test_qwen_department_requires_allowed_code_and_real_evidence(services):
    storage, _, _ = services
    raw, _ = FakeQwen().call_qwen("", "", storage.catalog)
    question = "오송역 엘리베이터가 작동하지 않습니다."
    candidate = raw["departmentCandidates"][0]
    raw["departmentCandidates"] = [dict(candidate, department="임의 조직"), candidate]
    result = validate_department_suggestions(raw, "역 설비", question, storage.catalog)
    assert result["candidates"] == ["시설"]
    assert result["suggestions"][0]["evidence"] == question
    assert result["code"] == "QWEN_DEPARTMENT_EVIDENCE"
    raw.update(departmentCandidates=[candidate], departmentReviewReason="clear")
    result = validate_department_suggestions(
        raw, "역 설비", question, storage.catalog, unverified_location=True
    )
    assert result["department"] == "시설" and result["code"] is None
    assert "관할 미확인" in result["locationNote"]
    raw["departmentReviewReason"] = "jurisdiction"
    result = validate_department_suggestions(raw, "역 설비", question, storage.catalog)
    assert result["code"] == "QWEN_DEPARTMENT_JURISDICTION"
    raw["departmentCandidates"] = [dict(candidate, evidenceId="Q999")]
    result = validate_department_suggestions(raw, "역 설비", question, storage.catalog)
    assert result["department"] == "" and result["code"] == "QWEN_DEPARTMENT_UNCERTAIN"
    raw.update(departmentCandidates=[candidate], departmentReviewReason="external_jurisdiction")
    result = validate_department_suggestions(raw, "역 설비", question, storage.catalog)
    assert result["department"] == "" and result["candidates"] == []
    assert result["code"] == "QWEN_DEPARTMENT_EXTERNAL_JURISDICTION"
    assert "공단 관할 확인 필요" in result["message"]


def test_legacy_masking_review_does_not_block_approval(services):
    storage, review, similar = services
    register(storage)
    item = analyze(storage, review, similar)
    saved = review.save("0001", item["reviewVersion"], {}, item["flags"], "", "tester")
    with storage.connect(write=True) as db:
        db.execute(
            "UPDATE analyses SET payload=json_set(payload, ?, json(?)) WHERE id=?",
            (
                '$.fieldReviews."개인정보"',
                json.dumps({"code": "MASKING_REVIEW", "message": "가림 확인"}),
                item["analysisId"],
            ),
        )
    assert review.get("0001")["flags"] == []
    assert review.inbox(status="attention")["total"] == 0
    approved = review.approve(
        [{"id": "0001", "expectedReviewVersion": saved["reviewVersion"]}], "tester"
    )
    assert approved[0]["status"] == "approved"


def test_reset_inbox_clears_history_and_keeps_excel_references(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    storage, review, similar = app.state.storage, app.state.review, app.state.similarity
    with TestClient(app) as client:
        batch = register(storage)
        reference = read_voc_workbook(
            workbook(storage.catalog, [record_for("reference")]), storage.catalog
        )
        similar.seed(reference)
        analyze(storage, review, similar)
        approve(storage, review, similar)
        similar.sync()
        storage.update_batch(batch["id"], status="running")
        assert client.post("/api/review/reset").status_code == 409
        assert client.get("/api/review/inbox").json()["total"] == 1
        storage.update_batch(batch["id"], status="completed")
        assert client.post("/api/review/reset").json() == {"status": "reset"}
        assert client.get("/api/review/inbox").json()["total"] == 0
        assert not any(client.get("/api/intake/summary").json().values())
        assert client.get("/api/batches").json() == []
        assert not (tmp_path / "uploads").exists()
        with storage.connect() as db:
            assert [row[0] for row in db.execute("SELECT voc_id FROM similar_cases")] == ["reference"]


def test_approval_requires_resolution_and_persists_snapshot(services):
    storage, review, similar = services
    register(storage)
    item = analyze(storage, review, similar)
    with pytest.raises(ValueError):
        review.approve([{"id": "0001", "expectedReviewVersion": 1}], "tester")
    approved = approve(storage, review, similar)
    assert approved["status"] == "approved"
    assert approved["initialClassification"]["dept"] == "시설"
    assert get_stats(storage, review)["departments"] == {"건축": 1}
    snapshot = review.active_snapshots()[0]
    assert snapshot["analysisId"] == item["analysisId"]
    review.approve([{"id": "0001", "expectedReviewVersion": 2}], "tester")
    assert review.state("0001")["approvalRevision"] == 1
    with pytest.raises(Conflict):
        review.save(
            "0001", approved["reviewVersion"], {"dept": "시설"}, [], "", "tester"
        )
    # 새 서비스 객체도 같은 승인 결과를 읽는다.
    assert (
        ReviewService(Storage(storage.directory)).get("0001")["classification"]["dept"]
        == "건축"
    )


def test_reanalysis_does_not_overwrite_review_and_cancel_removes_case(services):
    storage, review, similar = services
    register(storage)
    first = analyze(storage, review, similar)
    approved = approve(storage, review, similar)
    similar.sync()
    second = analyze(storage, review, similar)
    assert second["analysisId"] == first["analysisId"]
    assert second["latestAnalysisId"] != first["analysisId"]
    with storage.connect() as db:
        case = json.loads(db.execute("SELECT payload FROM similar_cases").fetchone()[0])
    assert case["department"] == "건축" and case["labelSource"] == "human_approved"
    reopened = review.transition(
        "0001", approved["reviewVersion"], "reopen", "관할 재확인", "tester"
    )
    similar.sync()
    assert get_stats(storage, review)["approvedCount"] == 0
    with storage.connect() as db:
        assert db.execute("SELECT count(*) FROM similar_cases").fetchone()[0] == 0
    review.adopt(
        "0001", reopened["reviewVersion"], second["latestAnalysisId"], "tester"
    )
    approved2 = approve(storage, review, similar, dept="시설")
    similar.sync()
    assert approved2["approvalRevision"] == 2
    assert get_stats(storage, review)["departments"] == {"시설": 1}
    assert get_stats(storage, review, scope="sent")["approvedCount"] == 0


def test_stale_version_and_batch_approval_are_atomic(services):
    storage, review, similar = services
    register(storage, [record_for("0001"), record_for("0002")])
    a = analyze(storage, review, similar)
    analyze(storage, review, similar, "0002")
    review.save(
        "0001", a["reviewVersion"], {"dept": "시설"}, a["flags"], "확인", "tester"
    )
    with pytest.raises(Conflict):
        review.save("0001", 1, {"dept": "건축"}, [], "", "other")
    with pytest.raises(ValueError):
        review.approve(
            [
                {"id": "0001", "expectedReviewVersion": 2},
                {"id": "0002", "expectedReviewVersion": 1},
            ],
            "tester",
        )
    assert review.state("0001")["status"] == "review"


def test_similarity_excludes_self_duplicates_and_incomparable_cases(services):
    storage, review, similar = services
    records = [
        record_for("self", day=2),
        record_for("old", question="오송역 엘리베이터 고장 수리 일정 안내 바랍니다."),
        record_for("wrong", question="부산역 화장실 파손을 고쳐 주세요."),
    ]
    records[2]["title"] = "부산역 화장실 파손"
    parsed = read_voc_workbook(workbook(storage.catalog, records), storage.catalog)
    result = similar.seed(parsed)
    assert result["registered"] == 3
    current = parsed["records"][0]["record"]
    result = similar.find_similar_cases("self", current, {}, threshold=0)
    assert [v["id"] for v in result["items"]] == ["old"]
    assert result["departmentCounts"] == {"시설": 1}
    assert result["sourceCounts"] == {"dummy_excel": 1}
    assert any(v["id"] == "wrong" and not v["comparable"] for v in result["candidates"])
    assert get_stats(storage, review)["receivedCount"] == 0


def test_transfer_wayfinding_returns_relevant_case_from_another_station(services):
    storage, _, similar = services
    query = record_for("current", day=2, question="환승하는 승강장으로 가는 표지가 끊겼습니다.")
    query["title"] = "수원역 환승 통로 방향 안내"
    prior = record_for("prior", question="금정역에서 갈아타는 길의 화살표를 고쳐 주세요.")
    prior["title"] = "금정역 환승 표지판 정비 요청"
    later = dict(prior, receiptNo="later", receivedAt=datetime(2026, 10, 3, 9))
    parsed = read_voc_workbook(workbook(storage.catalog, [query, prior, later]), storage.catalog)
    similar.seed(parsed)
    current = next(item["record"] for item in parsed["records"] if item["id"] == "current")
    result = similar.find_similar_cases("current", current, {}, threshold=0)
    assert [item["id"] for item in result["items"]] == ["prior"]


def test_api_upload_analysis_patch_approve_and_original_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("VOC_REVIEW_TOKEN", "test-secret")
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    headers = {"X-Review-Token": "test-secret"}
    with TestClient(app) as client:
        assert client.get("/api/review/complaints/0001/original").status_code == 401
        data = workbook(app.state.storage.catalog)
        response = client.post(
            "/api/batches", files={"file": ("input.xlsx", data)}, headers=headers
        )
        assert response.status_code == 200, response.text
        batch_id = response.json()["id"]
        assert (
            client.post(
                f"/api/batches/{batch_id}/analyze", json={"limit": 1}, headers=headers
            ).status_code
            == 200
        )
        for _ in range(100):
            progress = client.get(
                f"/api/batches/{batch_id}/progress", headers=headers
            ).json()
            if progress["done"]:
                break
            time.sleep(0.02)
        item = client.get("/api/review/complaints/0001", headers=headers).json()
        assert "original" not in item and item["analysisId"]
        response = client.patch(
            "/api/review/complaints/0001",
            json={"expectedReviewVersion": 1, "classification": {"dept": "建築"}},
            headers=headers,
        )
        assert response.status_code == 422
        response = client.patch(
            "/api/review/complaints/0001",
            json={
                "expectedReviewVersion": 1,
                "classification": {"dept": "건축"},
                "confirmations": item["flags"],
            },
            headers=headers,
        )
        assert response.status_code == 200, response.text
        response = client.post(
            "/api/review/approve",
            json={"items": [{"id": "0001", "expectedReviewVersion": 2}]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert client.get("/api/stats", headers=headers).json()["departments"] == {
            "건축": 1
        }
        assert (
            client.get(
                "/api/review/complaints/0001/original", headers=headers
            ).status_code
            == 200
        )


def attachment(storage, snapshots):
    wb = Workbook()
    ws = wb.active
    ws.title = "민원 목록"
    ws.append(
        [c["header"] for c in storage.catalog["columns"]]
        + [
            "[확정] " + storage.catalog["taxonomy"][k]["label"]
            for k in storage.catalog["order"]
        ]
    )
    for snapshot in snapshots:
        ws.append(
            [snapshot["record"].get(c["key"], "") for c in storage.catalog["columns"]]
            + [
                storage.catalog["departmentNames"].get(
                    snapshot["classification"][k], ""
                )
                if k == "dept"
                else snapshot["classification"][k]
                for k in storage.catalog["order"]
            ]
        )
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def test_mail_validates_final_attachment_and_marks_only_sent_items(
    services, monkeypatch
):
    storage, review, similar = services
    register(storage)
    analyze(storage, review, similar)
    approve(storage, review, similar)
    for key, value in {
        "SMTP_HOST": "test.invalid",
        "SMTP_FROM": "voc@example.invalid",
        "VOC_DEPT_EMAILS": '{"건축":"building@example.invalid"}',
    }.items():
        monkeypatch.setenv(key, value)
    sent = []

    class SMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, **kwargs):
            pass

        def send_message(self, message):
            sent.append(message)
            return {}

    monkeypatch.setattr("backend.review.service.smtplib.SMTP", SMTP)
    snapshots = review.active_snapshots()
    blob = attachment(storage, snapshots)
    metadata = {
        "requestKey": "test-key-1234",
        "dept": "건축",
        "subject": "시험",
        "body": "본문",
        "items": [{"id": "0001", "approvalRevision": 1}],
    }
    bad = copy.deepcopy(snapshots)
    bad[0]["classification"]["dept"] = "시설"
    with pytest.raises(ValueError, match="스냅샷"):
        review.send(metadata, attachment(storage, bad), "tester")
    result = review.send(metadata, blob, "tester")
    assert result["status"] == "sent" and len(sent) == 1
    assert review.send(metadata, blob, "tester")["status"] == "sent" and len(sent) == 1
    assert get_stats(storage, review, scope="sent")["departments"] == {"건축": 1}


def test_unknown_mail_result_requires_server_confirmation(services, monkeypatch):
    storage, review, similar = services
    register(storage)
    analyze(storage, review, similar)
    approve(storage, review, similar)
    for key, value in {
        "SMTP_HOST": "test.invalid",
        "SMTP_FROM": "voc@example.invalid",
        "VOC_DEPT_EMAILS": '{"건축":"building@example.invalid"}',
    }.items():
        monkeypatch.setenv(key, value)

    class SMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, **kwargs):
            pass

        def send_message(self, message):
            raise ConnectionResetError("시험용 연결 중단")

    monkeypatch.setattr("backend.review.service.smtplib.SMTP", SMTP)
    metadata = {
        "requestKey": "unknown-key-123",
        "dept": "건축",
        "subject": "시험",
        "body": "본문",
        "items": [{"id": "0001", "approvalRevision": 1}],
    }
    with pytest.raises(Conflict, match="불명확"):
        review.send(metadata, attachment(storage, review.active_snapshots()), "tester")
    assert review.state("0001")["status"] == "approved"
    with pytest.raises(Conflict, match="결과 확인"):
        review.transition(
            "0001", review.get("0001")["reviewVersion"], "reopen", "다시 검토", "tester"
        )
    delivery = review.deliveries()[0]
    review.resolve_delivery(
        delivery["id"], "failed", "메일 서버에서 수신 거절 확인", "tester"
    )
    review.transition(
        "0001", review.get("0001")["reviewVersion"], "reopen", "다시 검토", "tester"
    )
    assert get_stats(storage, review)["approvedCount"] == 0


def test_original_file_change_is_detected(services):
    storage, _, _ = services
    register(storage)
    storage.original("0001")
    from pathlib import Path

    Path(storage.source("0001")["file_path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="SOURCE_FILE_CHANGED"):
        storage.original("0001")


def test_cancel_during_embedding_is_excluded_before_return(services):
    storage, review, similar = services
    register(storage)
    analyze(storage, review, similar)
    approved = approve(storage, review, similar)
    similar.sync()

    class CancelDuringEmbedding(FakeEncoder):
        cancelled = False

        def encode(self, texts, **kwargs):
            if not self.cancelled:
                self.cancelled = True
                review.transition(
                    "0001",
                    approved["reviewVersion"],
                    "reopen",
                    "검색 중 승인 취소",
                    "tester",
                )
            return super().encode(texts, **kwargs)

    similar._model = CancelDuringEmbedding()
    query = {
        "title": "오송역 엘리베이터 고장 재문의",
        "question": "오송역 엘리베이터 고장으로 다시 확인 요청합니다.",
        "receivedAt": "2026-11-17T09:00:00+09:00",
    }
    result = similar.find_similar_cases("query", query, {}, threshold=0)
    assert result["comparableCount"] == 0
    assert result["departmentCounts"] == {}


def test_invalid_evidence_is_flagged_and_not_exposed_as_display_text(services):
    storage, review, similar = services
    register(storage)

    class InvalidEvidenceQwen(FakeQwen):
        def call_qwen(self, title, question, catalog, retry=False):
            raw, _ = super().call_qwen(title, question, catalog, retry)
            raw["evidence"]["journey"] = {"text": "잘못된 출력 형식"}
            return raw, json.dumps(raw, ensure_ascii=False)

    value = analyze_complaint(storage, InvalidEvidenceQwen(), similar, "0001")
    assert value["fieldReviews"]["journey"]["code"] == "INSUFFICIENT_EVIDENCE"
    assert "journey" not in value["evidence"]
    assert all(isinstance(v, str) for v in value["evidence"].values())
