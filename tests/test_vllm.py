"""vLLM 연결, 공란 없는 추천과 중단 가능한 동시 처리를 검증한다."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from test_voc_flow import FakeEncoder, FakeQwen, record_for, register, workbook
from test_voc_flow import services as services

from backend.analysis import (
    QwenAnalyzer,
    QwenUnavailable,
    analyze_complaint,
)
from backend.main import create_app
from backend.stats import get_stats


def test_remote_request_uses_nonempty_schema_and_source_ids(services, monkeypatch):
    storage, _, _ = services
    monkeypatch.setenv("QWEN_BASE_URL", "http://vllm.test/v1")
    analyzer = QwenAnalyzer()

    def respond(request):
        body = json.loads(request.content)
        assert body["chat_template_kwargs"]["enable_thinking"] is False
        schema = body["response_format"]["json_schema"]["schema"]
        fields = schema["properties"]["classification"]
        assert len(fields["required"]) == 7
        assert all("" not in f["enum"] for f in fields["properties"].values())
        assert "해당 없음" in fields["properties"]["note"]["enum"]
        assert body["messages"][1]["content"]
        raw, _ = FakeQwen().call_qwen("", "", storage.catalog)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(raw)}}]}
        )

    analyzer._client = httpx.Client(transport=httpx.MockTransport(respond))
    raw, _ = analyzer.call_qwen("설비 문의", "엘리베이터 고장", storage.catalog)
    assert raw["classification"]["cause1"] == "시설물"


def test_no_blank_predictions_and_unknown_cannot_be_approved(services):
    storage, review, similar = services
    register(storage)

    class Uncertain(FakeQwen):
        def call_qwen(self, title, question, catalog, retry=False):
            raw, _ = super().call_qwen(title, question, catalog, retry)
            raw["classification"].update(place2="", note="")
            return raw, json.dumps(raw)

    result = analyze_complaint(storage, Uncertain(), similar, "0001")
    assert all(
        isinstance(v, str) and v.strip() for v in result["classification"].values()
    )
    assert result["classification"]["note"] == "해당 없음"
    assert result["classification"]["place2"] == "담당자 확인 필요"
    review.ensure(result)
    item = review.get("0001")
    saved = review.save(
        "0001", item["reviewVersion"], {"dept": "건축"}, item["flags"], "", "tester"
    )
    assert "place2" in saved["flags"]
    with pytest.raises(ValueError):
        review.approve(
            [{"id": "0001", "expectedReviewVersion": saved["reviewVersion"]}], "tester"
        )
    with pytest.raises(ValueError):
        review.save("0001", saved["reviewVersion"], {"cause1": ""}, [], "", "tester")
    ready = review.save(
        "0001", saved["reviewVersion"], {"place2": "여객"}, [], "", "tester"
    )
    final = review.approve(
        [{"id": "0001", "expectedReviewVersion": ready["reviewVersion"]}], "tester"
    )[0]
    assert final["status"] == "approved"
    assert all(final["classification"].values())
    assert get_stats(storage, review)["editRates"]["place2"]["filled"] == 1


def test_bounded_parallel_jobs_stop_after_inflight_records_are_saved(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("VOC_ANALYSIS_CONCURRENCY", "4")

    class Controlled(FakeQwen):
        def __init__(self):
            self.count = 0
            self.lock = threading.Lock()
            self.started = threading.Event()
            self.release = threading.Event()

        def call_qwen(self, title, question, catalog, retry=False):
            with self.lock:
                self.count += 1
                if self.count == 4:
                    self.started.set()
            assert self.release.wait(5)
            return super().call_qwen(title, question, catalog, retry)

    analyzer = Controlled()
    app = create_app(tmp_path, analyzer, FakeEncoder())
    with TestClient(app) as client:
        data = workbook(
            app.state.storage.catalog, [record_for(str(n)) for n in range(20)]
        )
        batch = client.post("/api/batches", files={"file": ("all.xlsx", data)}).json()
        client.post(f"/api/batches/{batch['id']}/analyze", json={})
        assert analyzer.started.wait(5)
        stopped = client.post(f"/api/batches/{batch['id']}/stop")
        assert stopped.status_code == 200 and stopped.json()["stopRequested"]
        analyzer.release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            progress = client.get(f"/api/batches/{batch['id']}/progress").json()
            if progress["status"] == "interrupted":
                break
            time.sleep(0.01)
        assert progress["status"] == "interrupted"
        assert progress["done"] == 4 and progress["failed"] == 0
        assert analyzer.count == 4
        assert len(app.state.review.list()) == 4
        assert all(c["status"] == "review" for c in app.state.review.list())


def test_unavailable_engine_does_not_claim_or_fail_whole_batch(tmp_path):
    class Unavailable(FakeQwen):
        def ensure_ready(self):
            raise QwenUnavailable("vLLM 준비 중")

    app = create_app(tmp_path, Unavailable(), FakeEncoder())
    with TestClient(app) as client:
        batch = client.post(
            "/api/batches",
            files={"file": ("one.xlsx", workbook(app.state.storage.catalog))},
        ).json()
        response = client.post(f"/api/batches/{batch['id']}/analyze", json={})
        assert response.status_code == 503
        assert (
            client.get(f"/api/batches/{batch['id']}/progress").json()["status"]
            == "ready"
        )
        assert app.state.storage.intake_summary()["analyzedCount"] == 0


def test_skip_analyzed_preserves_saved_results_and_counts_full_batch(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    store = app.state.storage
    batch = register(store, [record_for("a"), record_for("b")])
    first = analyze_complaint(store, FakeQwen(), app.state.similarity, "a")
    app.state.review.ensure(first)
    with TestClient(app) as client:
        url = f"/api/batches/{batch['id']}"
        response = client.post(url + "/analyze", json={"skipAnalyzed": True})
        assert response.json()["done"] == 1
        for _ in range(500):
            result = client.get(url + "/progress").json()
            if result["status"] == "completed":
                break
            time.sleep(0.01)
        assert result["done"] == 2 and result["percent"] == 100
        assert store.latest_analysis("a")["analysisId"] == first["analysisId"]
        assert store.latest_analysis("b")


def test_evaluation_hides_labels_and_does_not_change_review_data(services):
    from backend.evaluate_vllm import samples
    from backend.excel import read_voc_workbook

    storage, review, similar = services
    historical = record_for("history")
    parsed = read_voc_workbook(workbook(storage.catalog, [historical]), storage.catalog)
    similar.seed(parsed)
    register(storage)
    saved = analyze_complaint(storage, FakeQwen(), similar, "0001")
    review.ensure(saved)
    jobs, counts = samples(storage.directory, 1, 1, 42)
    assert len(jobs) == 2
    assert counts == {"시설": 1}
    for inputs, label, prior in jobs:
        assert set(inputs.original("test")) == {"title", "question"}
        assert (label is None) != (prior is None)
        assert inputs.save_analysis("test", {"ok": True}) == {"ok": True}
    assert storage.analyzed_ids() == {"0001"}
    assert storage.latest_analysis("0001")["analysisId"] == saved["analysisId"]
