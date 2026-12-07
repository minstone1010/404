import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from backend.analysis import QwenAnalyzer
from backend.excel import KST
from backend.monthly_report import get_monthly_report
from backend.storage import Storage


def _source(db, key, received, title):
    record = json.dumps({"receivedAt": received, "title": title})
    db.execute(
        "INSERT INTO sources VALUES (?, '', '', '', 1, '', ?, ?)",
        (key, received, record),
    )


def _reference(db, key, received, title):
    payload = json.dumps({
        "labelSource": "dummy_excel",
        "record": {"receivedAt": received, "title": title},
    })
    db.execute("INSERT INTO similar_cases(voc_id, payload) VALUES (?, ?)", (key, payload))


def test_report_uses_distinct_sources_and_approvals(tmp_path):
    storage = Storage(tmp_path)
    with storage.connect(write=True) as db:
        _source(db, "nov", "2026-11-01T09:00:00+09:00", "열차 지연")
        _source(db, "nov-unapproved", "2026-11-30T23:59:00+09:00", "좌석 고장")
        _source(db, "dec", "2026-12-01T00:00:00+09:00", "좌석 고장")
        _reference(db, "nov", "2026-11-01T09:00:00+09:00", "열차 지연")
        _reference(db, "old", "2025-11-01T00:00:00+09:00", "열차 지연")
    review = SimpleNamespace(active_snapshots=lambda: [{
        "record": {"receivedAt": "2026-11-01T09:00:00+09:00"},
        "classification": {"cause1": "시설물", "dept": "건축"},
    }])
    now = datetime(2026, 12, 7, tzinfo=KST)
    report = get_monthly_report(storage, review, "2026-11", "2025-11", "preview", now)
    assert report["current"]["received"] == 2
    assert report["comparison"]["reference"] == 1
    assert report["change"] == {"delta": 1, "percent": 100.0}
    assert report["current"]["approved"] == 1
    assert report["departments"][0]["label"] == storage.catalog["departmentNames"]["건축"]
    assert report["causes"][0]["previous"] is None
    assert report["recurring"][0]["history"] == [{"year": 2025, "count": 1}]

    registered = get_monthly_report(storage, review, "2026-11", "2025-11", "registered", now)
    assert registered["comparison"]["received"] == 0
    assert registered["change"] == {"delta": None, "percent": None}


def test_partial_month_comparison_uses_an_equal_cutoff(tmp_path):
    storage = Storage(tmp_path)
    with storage.connect(write=True) as db:
        _source(db, "new-before", "2026-11-10T14:59:59+09:00", "열차 지연")
        _source(db, "new-after", "2026-11-10T15:01:00+09:00", "열차 지연")
        _source(db, "prior-before", "2025-11-10T14:59:59+09:00", "열차 지연")
        _source(db, "prior-after", "2025-11-10T15:01:00+09:00", "열차 지연")
    review = SimpleNamespace(active_snapshots=list)
    cutoff = datetime(2026, 11, 10, 15, tzinfo=KST)
    report = get_monthly_report(storage, review, "2026-11", "2025-11", now=cutoff)
    assert report["provisional"] is True
    assert report["current"]["received"] == report["comparison"]["received"] == 1
    assert report["comparison"]["endExclusive"] == "2025-11-10T15:00:00+09:00"
    with pytest.raises(ValueError, match="이전"):
        get_monthly_report(storage, review, "2026-11", "2026-11", now=cutoff)


def test_draft_keeps_server_figures_and_discards_added_numbers(monkeypatch):
    analyzer = QwenAnalyzer()

    def fake_generate(_prompt, facts, _schema, _name, _limit, _temperature):
        assert facts == {"F1": "접수 10건입니다.", "F2": "반복 민원이 있습니다."}
        return {
            "highlights": ["F2", "F1", "F2"],
            "suggestions": [
                {"factId": "F1", "text": "20% 늘었습니다."},
                {"factId": "F2", "text": "같은 달에 들어온 민원을 유형별로 살펴보세요."},
            ],
        }, ""

    monkeypatch.setattr(analyzer, "_generate", fake_generate)
    draft = analyzer.draft_monthly_report({"facts": ["접수 10건입니다.", "반복 민원이 있습니다."]})
    assert draft["summary"] == ["반복 민원이 있습니다.", "접수 10건입니다."]
    assert draft["suggestions"] == ["같은 달에 들어온 민원을 유형별로 살펴보세요."]
