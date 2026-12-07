"""실제 Qwen·MiniLM 실행: VOC_RUN_LIVE=1 python -m pytest tests/test_live_model.py -s

임시 DB만 사용하며 부서 선택은 연동 시험값이다. 업무 관할의 정답 평가가 아니다.
"""

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app

pytestmark = pytest.mark.skipif(
    os.getenv("VOC_RUN_LIVE") != "1", reason="실제 모델 다운로드·실행은 명시적으로 실행"
)


def test_real_excel_qwen_review_statistics(tmp_path):
    source = Path(
        os.getenv(
            "VOC_SMOKE_EXCEL",
            str(Path.home() / "동아대_VOC_코멘트양식_가상데이터완성.xlsx"),
        )
    )
    app = create_app(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/api/batches",
            files={"file": (source.name, source.read_bytes())},
            data={"receiptNos": "902503"},
        )
        assert response.status_code == 200, response.text
        batch = response.json()
        assert batch["ids"] == ["902503"]
        response = client.post(
            f"/api/batches/{batch['id']}/analyze", json={"receiptNos": ["902503"]}
        )
        assert response.status_code == 200, response.text
        deadline = time.monotonic() + 3600
        while time.monotonic() < deadline:
            progress = client.get(f"/api/batches/{batch['id']}/progress").json()
            if progress["status"] not in ("queued", "running"):
                break
            time.sleep(1)
        assert progress["done"] == 1, progress
        item = client.get("/api/review/complaints/902503").json()
        assert item["summary"] and item["model"] == "Qwen/Qwen3-8B"
        original_initial = dict(item["classification"])
        # 빈 필수 항목은 테스트 담당자가 확정한다. 실제 관할 검증을 뜻하지 않는다.
        changes = {
            k: v["options"][0]
            for k, v in app.state.storage.catalog["taxonomy"].items()
            if v["required"] and item["classification"][k] not in v["options"]
        }
        changes["dept"] = "건축"
        response = client.patch(
            "/api/review/complaints/902503",
            json={
                "expectedReviewVersion": item["reviewVersion"],
                "classification": changes,
                "confirmations": item["flags"],
                "comment": "실제 모델 연동 시험: 담당자 확인값",
            },
        )
        assert response.status_code == 200, response.text
        saved = response.json()
        response = client.post(
            "/api/review/approve",
            json={
                "items": [
                    {"id": "902503", "expectedReviewVersion": saved["reviewVersion"]}
                ]
            },
        )
        assert response.status_code == 200, response.text
        stats = client.get("/api/stats").json()
        assert stats["departments"] == {"건축": 1}
        assert stats["receivedCount"] == 1
        assert (
            client.get("/api/review/complaints/902503").json()["initialClassification"]
            == original_initial
        )
        # 실제 MiniLM 임베딩과 승인 사례 검색·집계를 확인한다.
        vectors = app.state.similarity._encode(
            "오송역 승강장 엘리베이터 고장과 복구 일정 안내 요청"
        )
        assert vectors.shape[1] == 384
        query = {
            "title": "오송역 엘리베이터 복구 일정 재문의",
            "question": "오송역 엘리베이터 고장 복구 일정과 대체 이동 안내를 알려주세요.",
            "receivedAt": "2026-11-17T09:00:00+09:00",
        }
        similar = app.state.similarity.find_similar_cases("live-query", query, {})
        assert [v["id"] for v in similar["items"]] == ["902503"], similar
        assert similar["departmentCounts"] == {"건축": 1}
        output = {
            "model": item["model"],
            "summary": item["summary"],
            "initialClassification": original_initial,
            "finalClassification": saved["classification"],
            "stats": stats,
            "minilmDimensions": vectors.shape[1],
            "similarCases": similar,
        }
        artifact = Path(__file__).resolve().parents[1] / "var" / "smoke-result.json"
        artifact.parent.mkdir(exist_ok=True)
        artifact.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        print(json.dumps(output, ensure_ascii=False, indent=2))
