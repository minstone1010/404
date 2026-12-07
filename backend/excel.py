"""원본 Excel 입력과 마스킹. 원본 파일은 해시 이름으로 보존한다."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import zipfile
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from .masking import mask_record as mask_record
from .masking import mask_text as mask_text

KST = ZoneInfo("Asia/Seoul")


def normalize_receipt_no(value, number_format="General") -> str:
    if value is None or isinstance(value, bool):
        raise ValueError("EMPTY_OR_INVALID_ID")
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or int(value) != value or value < 0:
            raise ValueError("INVALID_NUMERIC_ID")
        text = str(int(value))
        if re.fullmatch(r"0+", number_format):
            text = text.zfill(len(number_format))
        elif re.fullmatch(r"0+(?:-0+)+", number_format):
            sizes = [len(part) for part in number_format.split("-")]
            text = text.zfill(sum(sizes))
            parts = []
            for size in reversed(sizes[1:]):
                parts.insert(0, text[-size:])
                text = text[:-size]
            text = "-".join([text, *parts])
    else:
        text = str(value).strip()
    if not text or text.startswith("="):
        raise ValueError("EMPTY_OR_INVALID_ID")
    return text


def cell_text(value) -> str:
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=KST).isoformat(timespec="seconds")
            if value.tzinfo is None
            else value.isoformat(timespec="seconds")
        )
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time(), KST).isoformat()
    return "" if value is None else str(value).strip()


def content_hash(record: dict) -> str:
    return hashlib.sha256(
        json.dumps(record, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def canonical_header(value) -> str:
    text = cell_text(value)
    aliases = {
        "접수번호": ("접수번호", "민원번호"),
        "접수일": ("접수일", "접수일자", "접수일시"),
        "질문": ("질문", "민원내용", "내용"),
    }
    compact = re.sub(r"\s", "", text)
    return next((key for key, names in aliases.items() if compact in names), text)


def read_voc_workbook(
    data: bytes, catalog: dict, receipt_nos: list[str] | None = None
) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 256 * 1024 * 1024:
                raise ValueError("WORKBOOK_TOO_LARGE")
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError):
        raise ValueError(
            "INVALID_WORKBOOK: 손상되었거나 지원하지 않는 엑셀입니다."
        ) from None
    try:
        for sheet in ("시스템 양식", "분석 항목(수기)"):
            if sheet not in wb.sheetnames:
                raise ValueError(f"SHEET_MISSING: {sheet}")
        ws = wb["시스템 양식"]
        headers = [
            canonical_header(v) for v in next(ws.iter_rows(values_only=True), ())
        ]
        missing = [h for h in catalog["requiredHeaders"] if h not in headers]
        if missing:
            raise ValueError("REQUIRED_COLUMNS_MISSING: " + ", ".join(missing))
        if len([h for h in headers if h]) != len(set(h for h in headers if h)):
            raise ValueError("DUPLICATE_HEADERS")
        # 수기 시트는 조합표가 아닌 열별 허용값 목록이다. 기준 변경은 업로드로 자동 적용하지 않는다.
        values = list(wb["분석 항목(수기)"].iter_rows(values_only=True))
        for col, key in enumerate(catalog["order"], 1):
            if (
                len(values) < 2
                or len(values[1]) <= col
                or cell_text(values[1][col]).replace(" ", "")
                != catalog["taxonomy"][key]["label"].replace(" ", "")
            ):
                raise ValueError(f"TAXONOMY_HEADER_MISMATCH: {key}")
            actual = [
                cell_text(r[col])
                for r in values[2:]
                if len(r) > col and cell_text(r[col])
            ]
            if actual != catalog["taxonomy"][key]["options"]:
                raise ValueError(f"TAXONOMY_MISMATCH: {key}")
        positions = {h: i for i, h in enumerate(headers)}
        records, errors, seen = {}, [], {}
        duplicate_count = 0
        conflicts = set()
        wanted = set(receipt_nos) if receipt_nos else None
        for row_no, cells in enumerate(ws.iter_rows(min_row=2), 2):
            if not any(c.value is not None for c in cells):
                continue
            try:
                c = cells[positions["접수번호"]]
                voc_id = normalize_receipt_no(c.value, c.number_format)
                if wanted is not None and voc_id not in wanted:
                    continue
                record = {
                    c["key"]: cell_text(cells[positions[c["header"]]].value)
                    if c["header"] in positions
                    else ""
                    for c in catalog["columns"]
                }
                record["receiptNo"] = voc_id
                if not record["question"]:
                    raise ValueError("EMPTY_QUESTION")
                received = record["receivedAt"]
                try:
                    dt = datetime.fromisoformat(received.replace("/", "-"))
                    record["receivedAt"] = (
                        dt.replace(tzinfo=KST)
                        if dt.tzinfo is None
                        else dt.astimezone(KST)
                    ).isoformat(timespec="seconds")
                except ValueError:
                    raise ValueError("INVALID_RECEIVED_AT") from None
                digest = content_hash(record)
                if voc_id in seen:
                    if seen[voc_id] != digest:
                        conflicts.add(voc_id)
                        records.pop(voc_id, None)
                        errors.append(
                            {
                                "row": row_no,
                                "id": voc_id,
                                "code": "DUPLICATE_ID_CONFLICT",
                            }
                        )
                    else:
                        duplicate_count += 1
                    continue
                seen[voc_id] = digest
                records[voc_id] = {
                    "id": voc_id,
                    "row": row_no,
                    "record": record,
                    "inputHash": digest,
                }
            except ValueError as exc:
                errors.append({"row": row_no, "code": str(exc)})
        if wanted:
            for missing_id in sorted(wanted - set(seen)):
                errors.append({"id": missing_id, "code": "ID_NOT_FOUND"})
        return {
            "records": list(records.values()),
            "errors": errors,
            "duplicateCount": duplicate_count,
            "headers": headers,
        }
    finally:
        wb.close()


@lru_cache(maxsize=2)
def _original_rows(
    file_path: str, expected_hash: str, mtime: int, catalog_json: str
) -> dict:
    catalog = json.loads(catalog_json)
    data = Path(file_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError("SOURCE_FILE_CHANGED")
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb["시스템 양식"]
        headers = [canonical_header(v) for v in next(ws.iter_rows(values_only=True))]
        return {
            row_number: {
                c["key"]: cell_text(values[headers.index(c["header"])])
                if c["header"] in headers
                else ""
                for c in catalog["columns"]
            }
            for row_number, values in enumerate(
                ws.iter_rows(min_row=2, values_only=True), 2
            )
        }
    finally:
        wb.close()


def get_original(
    file_path: str, expected_hash: str, row_number: int, catalog: dict
) -> dict:
    stat = Path(file_path).stat()
    records = _original_rows(
        file_path,
        expected_hash,
        stat.st_mtime_ns,
        json.dumps(catalog, ensure_ascii=False, sort_keys=True),
    )
    if row_number not in records:
        raise ValueError("SOURCE_ROW_MISSING")
    return dict(records[row_number])
