"""Read-only paired department evaluation with a disjoint, time-filtered retrieval index."""

import argparse
import json
import random
import sqlite3
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .analysis import QwenAnalyzer, analyze_complaint
from .review.service import ReviewService
from .similarity import SimilarityService
from .storage import Storage


def partition(rows, count=25, seed=20261219):
    groups = defaultdict(list)
    for row in rows:
        if (
            row["labelSource"] == "dummy_excel"
            and row.get("mappingSource") == "catalog"
        ):
            groups[row["department"]].append(row)
    # Repeat the sampling order of the previous vLLM evaluation to exclude its 80 examples.
    previous = random.Random(42)
    excluded = {
        row["fingerprint"]
        for _, group in sorted(groups.items())
        for row in previous.sample(group, min(20, len(group)))
    }
    rng = random.Random(seed)
    selected = []
    for _, group in sorted(groups.items()):
        pool = {r["fingerprint"]: r for r in group if r["fingerprint"] not in excluded}
        chosen = rng.sample(list(pool.values()), count)
        selected.extend(chosen)
        excluded.update(r["fingerprint"] for r in chosen)
    rng.shuffle(selected)
    return selected, excluded


class Input:
    def __init__(self, catalog, row):
        self.catalog = catalog
        self.record = {
            key: row["record"][key] for key in ("title", "question", "receivedAt")
        }

    def original(self, key):
        return self.record

    def save_analysis(self, key, payload):
        return payload


def evaluate(source, output):
    analyzer = QwenAnalyzer()
    analyzer.ensure_ready()
    with tempfile.TemporaryDirectory() as tmp:
        storage = Storage(Path(tmp))
        with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as src:
            items = [
                json.loads(r[0])
                for r in src.execute(
                    "SELECT payload FROM similar_cases ORDER BY voc_id"
                )
            ]
            selected, excluded = partition(items)
            keep = {
                r["id"]
                for r in items
                if r["fingerprint"] not in excluded
                and r["labelSource"] == "dummy_excel"
            }
            with storage.connect(write=True) as target:
                target.executemany(
                    "INSERT INTO similar_cases VALUES (?,?,?,?)",
                    (
                        row
                        for row in src.execute(
                            "SELECT voc_id,payload,embedding,embedding_model FROM similar_cases"
                        )
                        if row[0] in keep
                    ),
                )
        assert not keep.intersection(row["id"] for row in selected)
        search = SimilarityService(storage, ReviewService(storage))
        search.prepare()
        print(
            "Test",
            len(selected),
            "Reference",
            len(keep),
            "Excluded",
            len(excluded),
            flush=True,
        )

        def test(row):
            result = analyze_complaint(
                Input(storage.catalog, row), analyzer, search, row["id"], True
            )
            rec = result["recommendation"]
            sim = result["similarCases"]
            if sim["status"] != "ready":
                raise RuntimeError("Retrieval failed")
            return dict(
                expected=row["department"],
                predicted=rec["department"],
                candidates=rec["candidates"],
                rules=rec["ruleIds"],
                review=bool(result["fieldReviews"].get("dept")),
                check=rec.get("routingCheck"),
                available=sim["availablePastCases"],
                key=row["fingerprint"],
                version=result["promptVersion"],
            )

        start = time.monotonic()
        with ThreadPoolExecutor(12) as pool, output.open("w") as out:
            for i, item in enumerate(pool.map(test, selected), 1):
                print(json.dumps(item, ensure_ascii=False), file=out, flush=True)
                if i % 10 == 0:
                    print(i, round(time.monotonic() - start, 1), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    evaluate(args.source, args.output)
