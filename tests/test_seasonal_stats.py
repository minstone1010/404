import json
from datetime import date
from backend.stats import seasonal_stats
from backend.storage import Storage


def test_seasonal_window_holdout_and_duplicate_sources(tmp_path):
    storage = Storage(tmp_path)
    def record(year, title):
        return {"title": title, "question": "", "receivedAt": f"{year}-07-01T09:00:00+09:00"}
    with storage.connect(write=True) as db:
        for key, year in [('old', 2021), ('first', 2022), ('both', 2025), ('holdout', 2025), ('new', 2026)]:
            r = record(year, '객실 냉난방')
            db.execute("INSERT INTO similar_cases VALUES (?,?,NULL,NULL)", (key, json.dumps({"record":r})))
        for key in ('both', 'holdout', 'sourceonly'):
            r = record(2025, '승차권 환불')
            db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?)",
                       (key,'','','',1,'',r['receivedAt'],json.dumps(r)))
        db.execute("INSERT INTO reference_exclusions VALUES ('holdout')")
    report = seasonal_stats(storage, date(2026, 12, 31))
    assert report['years'] == [2022, 2023, 2024, 2025]
    assert [(c['month'], c['topic'], c['n']) for c in report['cells']] == [
        ('2022-07','냉난방',1), ('2025-07','환불·수수료',2)]
    report = seasonal_stats(storage, date(2027, 1, 1))
    assert report['years'] == [2023, 2024, 2025, 2026]
    assert [c['month'] for c in report['cells']] == ['2025-07','2026-07']
