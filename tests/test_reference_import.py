import json
import threading
import time

from fastapi.testclient import TestClient
from test_voc_flow import FakeEncoder, FakeQwen, record_for, workbook

from backend.main import create_app
from backend.reference_import import ReferenceImport


def wait_for(client, phase):
    for _ in range(500):
        job = client.get("/api/reference-cases/status").json()["job"]
        if job and job["phase"] == phase:
            return job
        time.sleep(0.01)
    raise AssertionError(job)


def test_checkpoint_restart_and_duplicate(tmp_path, monkeypatch):
    monkeypatch.setenv("VOC_MASKING_MODE", "rules")
    monkeypatch.setattr(ReferenceImport, "batch_size", 1)
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    storage = app.state.storage
    data = workbook(
        storage.catalog,
        [
            record_for("a", question="테스트 010-1234-1234"),
            record_for("b", question="다른 민원"),
        ],
    )
    original = app.state.similarity.seed
    entered, proceed = threading.Event(), threading.Event()

    def block(*args):
        entered.set()
        assert proceed.wait(5)
        return original(*args)

    monkeypatch.setattr(app.state.similarity, "seed", block)
    url = "/api/reference-cases"
    with TestClient(app) as client:
        assert client.post(url, files={"file": ("test.xlsx", data)}).status_code == 202
        assert entered.wait(5)
        assert (
            client.post(url, files={"file": ("renamed.xlsx", data)}).status_code == 409
        )
        assert client.post(url + "/control/pause").is_success
        proceed.set()
        assert wait_for(client, "paused")["processed"] == 1
        with storage.connect() as db:
            row = db.execute("SELECT payload FROM similar_cases").fetchone()
            assert "010-1234" not in row[0]
            assert "answer" not in json.loads(row[0])["record"]
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    with TestClient(app) as client:
        assert wait_for(client, "paused")["registered"] == 1
        assert client.post(url + "/control/resume").is_success
        assert wait_for(client, "done")["registered"] == 2
    assert not (tmp_path / "reference.pending").exists()
    assert app.state.similarity.index_status()["ready"] == 2


def test_invalid_workbook_can_be_discarded(tmp_path):
    app = create_app(tmp_path, FakeQwen(), FakeEncoder())
    with TestClient(app) as client:
        url = "/api/reference-cases"
        assert client.post(url, files={"file": ("bad.xlsx", b"bad")}).status_code == 202
        assert wait_for(client, "failed")["processed"] == 0
        assert client.post(url + "/control/cancel").is_success
        assert not (tmp_path / "reference.pending").exists()
