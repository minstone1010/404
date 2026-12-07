"""메일 없이 현재 Excel로 베타 시험 데이터를 준비한다.

python -m backend.beta prepare --receipt-no 905000
"""

from __future__ import annotations

import argparse
import os
from collections import Counter
from pathlib import Path

from .excel import read_voc_workbook
from .review.service import ReviewService
from .routing import comparison_reasons
from .similarity import SimilarityService, comparison_facts
from .storage import ROOT, Storage, dumps


def prepare_beta(
    storage,
    review,
    similarity,
    data: bytes,
    filename: str,
    receipt_nos: list[str],
    register_all=False,
):
    parsed = read_voc_workbook(data, storage.catalog)
    targets = [r for r in parsed["records"] if r["id"] in receipt_nos]
    missing = set(receipt_nos) - {r["id"] for r in targets}
    if missing:
        raise ValueError("접수번호를 찾지 못했습니다: " + ", ".join(sorted(missing)))
    reference = similarity.seed(parsed)
    register_records = parsed["records"] if register_all else targets
    register_ids = {r["id"] for r in register_records}
    # 준비 명령 재실행은 같은 원본·대상의 기존 배치를 재사용한다.
    batch = next(
        (
            b
            for b in storage.batches()
            if set(b["ids"]) == register_ids
            and b["name"] == filename
            and all(
                storage.source(r["id"])["input_hash"] == r["inputHash"]
                for r in register_records
            )
        ),
        None,
    )
    if batch is None:
        batch = storage.register(data, filename, dict(parsed, records=register_records))
    batch = storage.update_batch(
        batch["id"],
        reference=reference,
        registrationScope="all" if register_all else "sample",
        inputRowCount=len(parsed["records"]),
    )
    previews = {}
    for item in targets:
        facts = comparison_facts(item["record"], catalog=storage.catalog)
        cases = [
            case
            for _, case in similarity.historical_cases(item["id"], item["record"])
            if not comparison_reasons(facts, case["entities"])
        ]
        previews[item["id"]] = {
            "departmentCounts": dict(Counter(case["department"] for case in cases)),
            "sourceCounts": dict(Counter(case["labelSource"] for case in cases)),
            "caseIds": [case["id"] for case in cases[:10]],
        }
    return {
        "dataDirectory": str(storage.directory),
        "batchId": batch["id"],
        "registeredCount": batch["count"],
        "registrationScope": "all" if register_all else "sample",
        "previewReceiptNos": receipt_nos,
        "inputRows": len(parsed["records"]),
        "reference": reference,
        "referencePreview": previews,
        "next": "서버를 실행하고 화면에서 분석 시작을 누르세요. 메일 설정은 필요하지 않습니다.",
    }


def main():
    parser = argparse.ArgumentParser(description="KORAIL VOC 메일 제외 베타")
    parser.add_argument("command", choices=["prepare"])
    parser.add_argument(
        "--excel",
        type=Path,
        default=ROOT.parent / "동아대_VOC_코멘트양식_가상데이터완성.xlsx",
    )
    parser.add_argument(
        "--receipt-no",
        default="905000",
        help="비교 가능한 과거 자료를 미리 확인할 접수번호. 기본 등록 범위는 전체 엑셀입니다.",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="명시적으로 지정할 때만 --receipt-no의 민원만 등록",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.getenv("VOC_DATA_DIR", str(ROOT / "var"))),
    )
    args = parser.parse_args()
    try:
        storage = Storage(args.data_dir)
        review = ReviewService(storage)
        similarity = SimilarityService(storage, review)
        result = prepare_beta(
            storage,
            review,
            similarity,
            args.excel.read_bytes(),
            args.excel.name,
            [v.strip() for v in args.receipt_no.split(",") if v.strip()],
            register_all=not args.sample,
        )
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(2, f"준비 실패: {exc}\n")
    print(dumps(result))


if __name__ == "__main__":
    main()
