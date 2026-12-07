"""모델 연결, 개인정보 노출 방지, 원본 보존을 검증한다."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_voc_flow import FakeEncoder, FakeQwen, record_for, workbook

from backend import masking
from backend.main import create_app
from masking.engine import Span, mask_text, resolve


@pytest.fixture(autouse=True)
def isolated_engine(monkeypatch):
    monkeypatch.setenv("VOC_MASKING_MODE", "local")
    monkeypatch.setattr(masking, "_engine", None)


def test_local_model_is_loaded_once_for_concurrent_calls(monkeypatch):
    loads = []

    class Detector:
        def detect(self, text):
            start = text.index("홍길동")
            return [Span(start, start + 3, "name", 0.99, "model")]

    def load():
        loads.append(True)
        return Detector()

    monkeypatch.setattr(masking, "_load_engine", load)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(masking.mask_text, ["홍길동 010-1234-5678"] * 8))
    assert results == ["[이름] [연락처]"] * 8
    assert len(loads) == 1


def test_rules_mode_is_explicit_and_does_not_load_model(monkeypatch):
    monkeypatch.setenv("VOC_MASKING_MODE", "rules")

    def unexpected_load():
        pytest.fail("규칙 모드는 BERT를 적재하지 않아야 합니다.")

    monkeypatch.setattr(masking, "_load_engine", unexpected_load)
    assert masking.mask_text("010.1234.5678 test@example.com 02-123-4567") == (
        "[연락처] [이메일] [번호]"
    )


def test_local_model_is_default_and_invalid_mode_is_rejected(monkeypatch):
    monkeypatch.delenv("VOC_MASKING_MODE", raising=False)
    assert masking.masking_mode() == "local"
    monkeypatch.setenv("VOC_MASKING_MODE", "typo")
    with pytest.raises(masking.MaskingUnavailable):
        masking.mask_text("홍길동")


def test_model_failure_blocks_upload_without_storing_plaintext(tmp_path, monkeypatch):
    def failed_load():
        raise RuntimeError("민감한 원문이나 내부 경로를 응답에 포함하지 않습니다.")

    monkeypatch.setattr(masking, "_load_engine", failed_load)
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    record = record_for("mask-failure", question="홍길동 010-1234-5678")
    with TestClient(app) as client:
        response = client.post(
            "/api/batches",
            files={"file": ("input.xlsx", workbook(app.state.storage.catalog, [record]))},
        )
    assert response.status_code == 503
    assert "민감한" not in response.text and "홍길동" not in response.text
    assert app.state.storage.sources() == []
    assert app.state.storage.batches() == []


def test_model_masks_are_saved_and_original_remains_separate(tmp_path, monkeypatch):
    class Detector:
        def detect(self, text):
            values = {"홍길동": "name", "서울시 중구 세종대로 12": "address"}
            return [
                Span(text.index(value), text.index(value) + len(value), kind)
                for value, kind in values.items()
                if value in text
            ]

    monkeypatch.setattr(masking, "_load_engine", Detector)
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    record = record_for("mask-ok", question="홍길동 주소 서울시 중구 세종대로 12")
    record.update(handler="김담당", answer="김담당에게 연락 010-1234-5678")
    with TestClient(app) as client:
        response = client.post(
            "/api/batches",
            files={"file": ("input.xlsx", workbook(app.state.storage.catalog, [record]))},
        )
        assert client.get("/api/health").json()["maskingMode"] == "local"
    assert response.status_code == 200, response.text
    stored = json.loads(app.state.storage.source("mask-ok")["record_json"])
    assert stored["question"] == "[이름] 주소 [주소]"
    assert stored["handler"] == "[처리자]"
    assert stored["answer"] == "[처리자]에게 연락 [연락처]"
    assert app.state.storage.original("mask-ok")["question"] == record["question"]
    assert record["handler"] == "김담당"


def test_overlap_union_does_not_leave_a_partial_identifier():
    text = "가나다라마바사아자차"
    spans = [Span(1, 5, "address"), Span(3, 8, "name")]
    assert [(s.start, s.end) for s in resolve(spans, len(text))] == [(1, 8)]
    assert mask_text(text, spans) == "가[이름]자차"
