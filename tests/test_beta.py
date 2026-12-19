"""메일 없는 Excel 베타: 잠정 추천의 근거·정보 누출 방지·초기화 재실행을 검증한다."""

import json

from fastapi.testclient import TestClient
from test_voc_flow import FakeEncoder, FakeQwen, approve, record_for, register, workbook
from test_voc_flow import services as services

from backend.analysis import analyze_complaint, compare_department_with_cases
from backend.beta import prepare_beta
from backend.excel import read_voc_workbook
from backend.main import create_app
from backend.routing import map_department
from backend.stats import get_stats


def beta_records():
    past = [
        record_for(
            f"old-{n}",
            day=n,
            question=f"오송역 엘리베이터 고장으로 복구 일정과 우회 경로 안내를 요청합니다. 추가 요청 {n}건입니다.",
        )
        for n in range(1, 4)
    ]
    target = record_for(
        "target",
        day=5,
        question="오송역 엘리베이터 고장과 복구 일정 안내를 다시 요청합니다.",
    )
    target["deptPath"] = "전기처"
    future = record_for("future", day=6)
    future["deptPath"] = "전기처"
    duplicate = dict(target, receiptNo="duplicate", receivedAt=past[0]["receivedAt"])
    return [*past, target, future, duplicate]


def test_qwen_department_and_minilm_exclude_current_future_and_duplicate(services):
    storage, review, similarity = services
    storage.catalog["jurisdictions"] = {"오송역": "시험 관할"}
    data = workbook(storage.catalog, beta_records())
    setup = prepare_beta(storage, review, similarity, data, "beta.xlsx", ["target"])
    preview = setup["referencePreview"]["target"]
    assert preview["departmentCounts"] == {"시설": 3}
    assert preview["sourceCounts"] == {"dummy_excel": 3}
    assert set(preview["caseIds"]) == {"old-1", "old-2", "old-3"}

    class BuildingQwen(FakeQwen):
        def call_qwen(self, title, question, catalog, retry=False):
            raw, _ = super().call_qwen(title, question, catalog, retry)
            raw["departmentCandidates"][0]["department"] = "건축"
            raw["departmentReviewReason"] = "clear"
            return raw, json.dumps(raw, ensure_ascii=False)

    result = analyze_complaint(storage, BuildingQwen(), similarity, "target", True)
    assert result["classification"]["dept"] == "건축"
    assert result["recommendation"]["source"] == "qwen"
    assert result["fieldReviews"]["dept"]["code"] == "QWEN_DEPARTMENT_HISTORY_CONFLICT"
    assert result["similarCases"]["departmentCounts"] == {"시설": 3}
    assert get_stats(storage, review)["receivedCount"] == 1
    assert get_stats(storage, review)["approvedCount"] == 0


def test_prepare_retry_reuses_batch_and_preserves_review(services):
    storage, review, similarity = services
    data = workbook(storage.catalog, beta_records())
    first = prepare_beta(storage, review, similarity, data, "beta.xlsx", ["target"])
    analysis = analyze_complaint(storage, FakeQwen(), similarity, "target")
    review.ensure(analysis)
    item = review.get("target")
    review.save(
        "target",
        item["reviewVersion"],
        {"dept": "건축"},
        item["flags"],
        "시험 확정값",
        "tester",
    )
    second = prepare_beta(storage, review, similarity, data, "beta.xlsx", ["target"])
    assert first["batchId"] == second["batchId"]
    assert len(storage.batches()) == 1
    assert review.get("target")["classification"]["dept"] == "건축"


def test_tied_history_keeps_qwen_candidate_without_conflict(services):
    storage, _, _ = services
    recommendation = {"source": "qwen", "department": "전기", "candidates": ["전기"]}
    similar = {"status": "ready", "departmentCounts": {"시설": 3, "건축": 3}}
    result = compare_department_with_cases(recommendation, similar, storage.catalog)
    assert result["department"] == "전기" and result["historyConflict"] is None


def test_beta_department_alias_is_explicit_and_labelled(services):
    storage, _, similarity = services
    assert map_department("서울본부 여객처", storage.catalog) is None
    assert map_department("서울본부 여객처", storage.catalog, allow_beta=True) == "영업"
    record = record_for("seed")
    record["deptPath"] = "서울본부 여객처"
    result = similarity.seed(
        read_voc_workbook(workbook(storage.catalog, [record]), storage.catalog)
    )
    assert result["provisionalMappings"] == 1
    with storage.connect() as db:
        case = json.loads(db.execute("SELECT payload FROM similar_cases").fetchone()[0])
    assert case["mappingSource"] == "beta_alias"


def test_reference_survives_draft_and_hold_but_never_returns_after_revocation(services):
    storage, review, similarity = services
    records = beta_records()[:4]
    register(storage, records)
    old_id, target_id = records[0]["receiptNo"], records[-1]["receiptNo"]
    parsed = read_voc_workbook(workbook(storage.catalog, records), storage.catalog)
    for row in parsed["records"]:
        review.ensure(analyze_complaint(storage, FakeQwen(), similarity, row["id"]))
    # 참고 자료를 검토함 등록 뒤에 가져와도 누락되지 않는다.
    assert similarity.seed(parsed)["registered"] == 4
    review.transition(old_id, 1, "hold", "첫 검토 보류", "tester")
    target = storage.original(target_id)

    def hits():
        return {
            row["id"]: (row["labelSource"], row["department"])
            for row in similarity.find_similar_cases(
                target_id, target, {}, threshold=0
            )["items"]
        }

    assert hits()[old_id] == ("dummy_excel", "시설")
    approved = approve(storage, review, similarity, old_id, dept="건축")
    assert hits()[old_id] == ("human_approved", "건축")
    review.transition(
        old_id, approved["reviewVersion"], "reopen", "승인 취소", "tester"
    )
    similarity.seed(parsed)
    assert old_id not in hits()
    approve(storage, review, similarity, old_id, dept="전기")
    assert hits()[old_id] == ("human_approved", "전기")


def test_department_summary_and_export_use_only_current_approved_snapshots(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    storage, review, similarity = (
        app.state.storage,
        app.state.review,
        app.state.similarity,
    )
    with TestClient(app) as client:
        register(storage, beta_records()[:4])
        for voc_id in ("old-1", "old-2", "old-3", "target"):
            review.ensure(analyze_complaint(storage, FakeQwen(), similarity, voc_id))
        approved = approve(storage, review, similarity, "old-1", dept="건축")
        approve(storage, review, similarity, "old-2", dept="건축")
        approve(storage, review, similarity, "old-3", dept="전기")

        def unexpected_read(*args):
            raise AssertionError("요약·확정 엑셀은 검토 상세를 조립하지 않아야 합니다.")

        with monkeypatch.context() as patches:
            patches.setattr(review, "list", unexpected_read)
            patches.setattr(review, "get", unexpected_read)
            groups = client.get("/api/review/departments?summary=true").json()
            assert all("ready" not in g for g in groups)
            assert {g["dept"]: g["readyCount"] for g in groups if g["readyCount"]} == {
                "건축": 2,
                "전기": 1,
            }
            page = client.get(
                "/api/review/departments/건축/records?page=2&pageSize=1"
            ).json()
            assert page["total"] == 2 and page["page"] == 2
            assert len(page["items"]) == 1
            exported = client.get("/api/review/departments/건축/records").json()
            assert {row["id"] for row in exported["items"]} == {"old-1", "old-2"}
            assert all(
                row["classification"]["dept"] == "건축" for row in exported["items"]
            )
            assert (
                client.get("/api/review/departments/없는부서/records").status_code
                == 404
            )
        review.transition(
            "old-1", approved["reviewVersion"], "reopen", "승인 취소", "tester"
        )
        assert client.get("/api/review/departments/건축/records").json()["total"] == 1
        # 기존 호출의 승인 상세 응답도 유지한다.
        legacy = next(
            g
            for g in client.get("/api/review/departments").json()
            if g["dept"] == "건축"
        )
        assert [item["id"] for item in legacy["ready"]] == ["old-2"]


def test_api_prepares_references_but_registers_only_selected_complaint(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    with TestClient(app) as client:
        data = workbook(app.state.storage.catalog, beta_records())
        response = client.post(
            "/api/batches",
            files={"file": ("beta.xlsx", data)},
            data={"receiptNos": "target", "useExcelReference": "true"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["count"] == 1
        assert response.json()["reference"]["registered"] == 6
        assert client.get("/api/stats").json()["receivedCount"] == 1


def test_mail_is_disabled_even_if_smtp_is_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("VOC_ENABLE_MAIL", raising=False)
    monkeypatch.setenv("SMTP_HOST", "must-not-contact.invalid")
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    with TestClient(app) as client:
        assert client.get("/api/health").json()["mailEnabled"] is False
        response = client.post(
            "/api/review/mail/send",
            data={"metadata": "{}"},
            files={"attachment": ("test.xlsx", b"not used")},
        )
        assert response.status_code == 404
        assert app.state.review.deliveries() == []


def test_large_reference_pool_is_searched_in_full(services):
    storage, review, similarity = services
    records = [
        record_for(str(n), question=f"부산역 화장실 파손 확인 요청 {n}")
        for n in range(120)
    ]
    for record in records:
        record["title"] = "부산역 화장실 파손"
    records += beta_records()[:3]
    similarity.seed(
        read_voc_workbook(workbook(storage.catalog, records), storage.catalog)
    )
    query = {
        "title": "오송역 엘리베이터",
        "question": "엘리베이터 고장 복구 안내",
        "receivedAt": "2026-11-17T09:00:00+09:00",
    }
    result = similarity.find_similar_cases("query", query, {}, threshold=0)
    assert result["prefiltered"] is False
    assert result["examinedCases"] == 123
    assert result["comparableCount"] == 3


def test_full_registration_keeps_existing_review_and_reports_distinct_counts(services):
    storage, review, similarity = services
    data = workbook(storage.catalog, beta_records())
    prepare_beta(storage, review, similarity, data, "beta.xlsx", ["target"])
    analysis = analyze_complaint(storage, FakeQwen(), similarity, "target")
    review.ensure(analysis)
    review.save("target", 1, {"dept": "건축"}, [], "기존 검토값", "tester")
    full = prepare_beta(
        storage, review, similarity, data, "beta.xlsx", ["target"], register_all=True
    )
    assert full["registeredCount"] == 6
    assert review.get("target")["classification"]["dept"] == "건축"
    assert storage.intake_summary() == {
        "registeredCount": 6,
        "analyzedCount": 1,
        "pendingCount": 5,
    }
    retry = prepare_beta(
        storage, review, similarity, data, "beta.xlsx", ["target"], register_all=True
    )
    assert retry["batchId"] == full["batchId"]
    assert storage.intake_summary()["registeredCount"] == 6


def test_source_preview_pages_cover_all_rows_without_ai_results(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    records = [record_for(str(n)) for n in range(105)]
    data = workbook(app.state.storage.catalog, records)
    with TestClient(app) as client:
        batch = client.post("/api/batches", files={"file": ("all.xlsx", data)}).json()
        seen = []
        for page in (1, 2, 3):
            response = client.get(f"/api/batches/{batch['id']}/records?page={page}")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["total"] == 105
            seen.extend(row["id"] for row in payload["items"])
            assert all("classification" not in row for row in payload["items"])
        assert seen == [str(n) for n in range(105)]
        summary = client.get("/api/intake/summary").json()
        assert summary == {
            "registeredCount": 105,
            "analyzedCount": 0,
            "pendingCount": 105,
            "approvedCount": 0,
        }


def test_inbox_lists_pending_and_analyzed_rows_and_requires_human_approval(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    storage, review, similarity = (
        app.state.storage,
        app.state.review,
        app.state.similarity,
    )
    records = [record_for(f"VOC-{n:03}") for n in range(105)]
    with TestClient(app) as client:
        client.post(
            "/api/batches",
            files={"file": ("all.xlsx", workbook(storage.catalog, records))},
        )
        seen = []
        for page in (1, 2, 3):
            payload = client.get(f"/api/review/inbox?page={page}").json()
            assert payload["total"] == 105
            assert payload["counts"]["pending"] == 105
            assert all(
                row["status"] == "pending" and not row["flags"]
                for row in payload["items"]
            )
            assert all(not row.get("analysisId") for row in payload["items"])
            assert all(
                set(row["classification"].values()) == {"분석 전"}
                for row in payload["items"]
            )
            seen.extend(row["id"] for row in payload["items"])
        assert seen == [r["receiptNo"] for r in records]
        for voc_id in ("VOC-000", "VOC-001"):
            review.ensure(analyze_complaint(storage, FakeQwen(), similarity, voc_id))
        flagged = client.get("/api/review/inbox?status=attention").json()
        assert flagged["total"] == 2
        assert all(row["needsAttention"] for row in flagged["items"])
        assert (
            client.post(
                "/api/review/approve",
                json={"items": [{"id": "VOC-000", "expectedReviewVersion": 1}]},
            ).status_code
            == 422
        )
        item = review.get("VOC-000")
        saved = review.save(
            "VOC-000", 1, {"dept": "건축"}, item["flags"], "담당자 확인", "tester"
        )
        # 주황 표시를 모두 확인해도 자동 승인하지 않는다.
        ready = client.get("/api/review/inbox?query=VOC-000").json()["items"][0]
        assert ready["status"] == "review" and not ready["needsAttention"]
        assert client.get("/api/intake/summary").json()["approvedCount"] == 0
        assert client.get("/api/review/inbox?status=attention").json()["total"] == 1
        approved = client.post(
            "/api/review/approve",
            json={
                "items": [
                    {"id": "VOC-000", "expectedReviewVersion": saved["reviewVersion"]}
                ]
            },
        ).json()[0]
        final = client.get("/api/review/inbox?status=approved&dept=건축").json()
        assert final["total"] == 1 and not final["items"][0]["needsAttention"]
        assert final["counts"] == {
            "all": 105,
            "pending": 103,
            "review": 1,
            "hold": 0,
            "approved": 1,
            "attention": 1,
        }
        assert (
            client.get("/api/review/inbox?query=VOC-104").json()["items"][0]["status"]
            == "pending"
        )
        assert client.get("/api/review/inbox?status=unknown").status_code == 422
        client.post(
            "/api/review/complaints/VOC-000/reopen",
            json={
                "expectedReviewVersion": approved["reviewVersion"],
                "reason": "담당자 재검토",
            },
        )
        assert client.get("/api/review/inbox?status=approved").json()["total"] == 0
        assert (
            client.get("/api/review/inbox?query=VOC-000").json()["items"][0]["status"]
            == "review"
        )


def test_default_analysis_covers_entire_file_without_auto_approval(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    records = [record_for(str(n)) for n in range(4)]
    with TestClient(app) as client:
        batch = client.post(
            "/api/batches",
            files={"file": ("all.xlsx", workbook(app.state.storage.catalog, records))},
        ).json()
        response = client.post(
            f"/api/batches/{batch['id']}/analyze", json={"withSimilarity": False}
        )
        assert response.status_code == 200
        assert response.json()["targets"] == ["0", "1", "2", "3"]
        import time

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if (
                client.get(f"/api/batches/{batch['id']}/progress").json()["status"]
                == "completed"
            ):
                break
            time.sleep(0.01)
    # lifespan은 실행 스레드 종료를 기다린다.
    assert len(app.state.review.list()) == 4
    assert all(row["status"] == "review" for row in app.state.review.list())
    assert app.state.review.active_snapshots() == []


def test_reference_only_department_labels_remain_searchable_without_votes(services):
    storage, _, similarity = services
    records = beta_records()[:4]
    records[0]["deptPath"] = "안전보건처 (확인 필요)"
    records[1]["deptPath"] = "공단 이관"
    parsed = read_voc_workbook(workbook(storage.catalog, records), storage.catalog)
    assert similarity.seed(parsed)["registered"] == 4
    target = parsed["records"][-1]
    result = similarity.find_similar_cases(target["id"], target["record"], {}, threshold=0)
    assert result["departmentCounts"] == {"시설": 1}
    excluded = {r["department"] for r in result["candidates"] if not r["comparable"]}
    assert excluded == {"공단 이관", "안전보건처 (확인 필요)"}


def test_index_reuses_vectors_and_refreshes_changed_text(services):
    storage, review, similarity = services

    class CountingEncoder(FakeEncoder):
        count = 0

        def encode(self, texts, **kwargs):
            self.count += len(texts)
            return super().encode(texts, **kwargs)

    encoder = CountingEncoder()
    similarity._model = encoder
    records = beta_records()[:3]

    def seed():
        similarity.seed(read_voc_workbook(workbook(storage.catalog, records), storage.catalog))
        similarity.prepare()

    seed()
    assert encoder.count == 3
    assert similarity.index_status()["ready"] == 3
    records[0]["deptPath"] = "전기처"
    seed()
    assert encoder.count == 3
    records[0]["question"] = "역 승강장 조명이 고장났습니다."
    seed()
    assert encoder.count == 4
    restored = type(similarity)(storage, review, encoder)
    restored.prepare()
    assert restored.index_status()["vectors"] == 3
    assert encoder.count == 4
    restored.prepare(rebuild=True)
    assert encoder.count == 7


def test_reference_api_prepares_index_without_search(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    with TestClient(app) as client:
        data = workbook(app.state.storage.catalog, beta_records()[:3])
        response = client.post("/api/reference-cases", files={"file": ("past.xlsx", data)})
        assert response.status_code == 202
        import time
        for _ in range(500):
            job = client.get("/api/reference-cases/status").json()["job"]
            if job["phase"] == "done":
                break
            time.sleep(0.01)
        assert job["registered"] == 3
        assert client.post("/api/reference-cases", files={"file": ("copy.xlsx", data)}).status_code == 409
        assert not (tmp_path / "reference.pending").exists()
    # Lifespan shutdown waits for all queued builds.
    status = app.state.similarity.index_status()
    assert status["ready"] == status["total"] == status["vectors"] == 3
    assert status["error"] is None
