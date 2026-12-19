"""Offline, read-only comparison. Never supply the recorded department to Qwen."""

import argparse
import json
import os
import random
import sqlite3
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .analysis import QwenAnalyzer, analyze_complaint
from .excel import get_original
from .storage import ROOT


class EvaluationInput:
    def __init__(self, catalog, record):
        self.catalog = catalog
        self.record = {k: record[k] for k in ("title", "question")}

    def original(self, voc_id):
        return self.record

    def save_analysis(self, voc_id, payload):
        return payload


def samples(directory, per_class, paired, seed):
    catalog = json.loads((ROOT / "config/voc_catalog.json").read_text())
    rng = random.Random(seed)
    db = sqlite3.connect(
        (directory / "voc.sqlite3").resolve().as_uri() + "?mode=ro", uri=True
    )
    groups = defaultdict(list)
    comparison = []
    try:
        for (payload,) in db.execute(
            "SELECT payload FROM similar_cases ORDER BY voc_id"
        ):
            row = json.loads(payload)
            if (
                row.get("mappingSource") == "catalog"
                and row["labelSource"] == "dummy_excel"
            ):
                groups[row["department"]].append(row["record"])
        for path, digest, row, payload in db.execute("""
            SELECT s.file_path,s.file_hash,s.row_number,a.payload
            FROM sources s JOIN analyses a ON a.voc_id=s.voc_id AND s.input_hash=a.input_hash
            WHERE coalesce(json_extract(a.payload,'$.inferenceEngine'),'transformers')='transformers'
            ORDER BY a.rowid
        """):
            comparison.append(
                (path, digest, row, json.loads(payload)["classification"])
            )
    finally:
        db.close()
    jobs = []
    for dept, rows in sorted(groups.items()):
        for row in rng.sample(rows, min(per_class, len(rows))):
            jobs.append((EvaluationInput(catalog, row), dept, None))
    for path, digest, row, before in rng.sample(
        comparison, min(paired, len(comparison))
    ):
        record = get_original(path, digest, row, catalog)
        jobs.append((EvaluationInput(catalog, record), None, before))
    rng.shuffle(jobs)
    return jobs, {k: len(v) for k, v in groups.items()}


def run(args):
    if not os.getenv("QWEN_BASE_URL"):
        raise ValueError("QWEN_BASE_URL required")
    analyzer = QwenAnalyzer()
    analyzer.ensure_ready()
    jobs, counts = samples(args.directory, args.per_class, args.paired, args.seed)
    start = time.monotonic()

    def predict(job):
        try:
            p = analyze_complaint(
                job[0], analyzer, None, "evaluation", use_similarity=False
            )
            return p["classification"], p["recommendation"]["candidates"], None
        except Exception as exc:
            return {}, [], type(exc).__name__

    matrix = defaultdict(Counter)
    hits, agreement, failures = Counter(), Counter(), Counter()
    total_paired = all_equal = 0
    with ThreadPoolExecutor(args.workers) as pool:
        for i, ((_, label, before), (pred, candidates, error)) in enumerate(
            zip(jobs, pool.map(predict, jobs)), 1
        ):
            if error:
                failures[error] += 1
            if label is not None:
                matrix[label][pred.get("dept", "실패")] += 1
                hits[label] += int(label in candidates[:2])
            else:
                total_paired += 1
                all_equal += int(before == pred)
                for key, value in before.items():
                    agreement[key] += int(pred.get(key) == value)
            if i % 8 == 0:
                print(i, len(jobs), dict(failures), flush=True)
    result = dict(
        model=analyzer.model_id,
        seed=args.seed,
        workers=args.workers,
        seconds=round(time.monotonic() - start, 2),
        population=counts,
        confusion=matrix,
        top2=hits,
        paired=total_paired,
        agreement=agreement,
        all_equal=all_equal,
        failures=failures,
    )
    print(json.dumps(result, ensure_ascii=False))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=ROOT / "var/public-demo")
    parser.add_argument("--per-class", type=int, default=20)
    parser.add_argument("--paired", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "var/vllm-evaluation.json"
    )
    run(parser.parse_args())
