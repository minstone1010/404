"""실제 Excel·Qwen·MiniLM을 사용하는 메일 제외 베타 결합 시험."""

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.beta import prepare_beta
from backend.main import create_app

pytestmark = pytest.mark.skipif(
    os.getenv("VOC_RUN_LIVE") != "1", reason="실제 모델 시험은 VOC_RUN_LIVE=1로 실행"
)


def test_excel_beta_without_mail(tmp_path):
    path = Path(
        os.getenv(
            "VOC_SMOKE_EXCEL",
            str(
                Path(__file__).resolve().parents[2]
                / "동아대_VOC_코멘트양식_가상데이터완성.xlsx"
            ),
        )
    )
    app = create_app(tmp_path)
    prepared = prepare_beta(
        app.state.storage,
        app.state.review,
        app.state.similarity,
        path.read_bytes(),
        path.name,
        ["905000"],
    )
    with TestClient(app) as client:
        assert client.get("/api/health").json()["mailEnabled"] is False
        assert client.get("/api/stats").json()["receivedCount"] == 1
        response = client.post(
            f"/api/batches/{prepared['batchId']}/analyze",
            json={"limit": 1, "withSimilarity": True},
        )
        assert response.status_code == 200, response.text
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            progress = client.get(f"/api/batches/{prepared['batchId']}/progress").json()
            if progress["status"] not in ("queued", "running"):
                break
            time.sleep(0.5)
        assert progress["done"] == 1, progress
        item = client.get("/api/review/complaints/905000").json()
        assert item["recommendation"]["provisional"] is True
        assert item["recommendation"]["departmentCounts"] == {"시설": 4}
        assert "dept" in item["flags"]
        similar = item["similarCases"]
        assert similar["status"] == "ready", similar
        assert sum(similar["departmentCounts"].values()) == similar["comparableCount"]
        assert all(v["id"] != "905000" for v in similar["items"])
        patch = {
            k: field["options"][0]
            for k, field in app.state.storage.catalog["taxonomy"].items()
            if field["required"] and item["classification"][k] not in field["options"]
        }
        patch["dept"] = "건축"
        response = client.patch(
            "/api/review/complaints/905000",
            json={
                "expectedReviewVersion": item["reviewVersion"],
                "classification": patch,
                "confirmations": item["flags"],
                "comment": "메일 제외 베타 연동 시험: 최종 부서 시험값",
            },
        )
        assert response.status_code == 200, response.text
        version = response.json()["reviewVersion"]
        response = client.post(
            "/api/review/approve",
            json={"items": [{"id": "905000", "expectedReviewVersion": version}]},
        )
        assert response.status_code == 200, response.text
        approved_stats = client.get("/api/stats").json()
        assert approved_stats["departments"] == {"건축": 1}
        assert (
            len(
                next(
                    g
                    for g in client.get("/api/review/departments").json()
                    if g["dept"] == "건축"
                )["ready"]
            )
            == 1
        )
        approved = client.get("/api/review/complaints/905000").json()
        response = client.post(
            "/api/review/complaints/905000/reopen",
            json={
                "expectedReviewVersion": approved["reviewVersion"],
                "reason": "시험용 승인 취소",
            },
        )
        assert response.status_code == 200, response.text
        assert client.get("/api/stats").json()["approvedCount"] == 0
        assert app.state.review.deliveries() == []
        result = {
            "receiptNo": "905000",
            "model": item["model"],
            "summary": item["summary"],
            "recommendation": item["recommendation"],
            "similarCases": similar,
            "approvedStats": approved_stats,
            "cancelledApprovedCount": 0,
            "mailEnabled": False,
            "reference": prepared["reference"],
        }
        output = Path(__file__).resolve().parents[1] / "var" / "beta-smoke-result.json"
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
