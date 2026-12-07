"""분석 DB 및 원본 위치 인덱스. 검토 DB의 업무 SQL은 review 모듈이 소유한다."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .excel import KST, get_original, mask_record

ROOT = Path(__file__).resolve().parents[1]


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def now():
    return datetime.now(KST).isoformat(timespec="seconds")


class Conflict(ValueError):
    pass


class Storage:
    def __init__(self, directory: str | Path, catalog_path: str | Path | None = None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.catalog = json.loads(
            Path(catalog_path or ROOT / "config/voc_catalog.json").read_text()
        )
        self.catalog_hash = hashlib.sha256(dumps(self.catalog).encode()).hexdigest()
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sources (
                    voc_id TEXT PRIMARY KEY, file_path TEXT NOT NULL, file_hash TEXT NOT NULL,
                    file_name TEXT NOT NULL, row_number INTEGER NOT NULL, input_hash TEXT NOT NULL,
                    received_at TEXT NOT NULL, record_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY, voc_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    input_hash TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS analyses_voc ON analyses(voc_id, created_at);
                CREATE TABLE IF NOT EXISTS reference_exclusions (voc_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS similar_cases (
                    voc_id TEXT PRIMARY KEY, payload TEXT NOT NULL, embedding BLOB,
                    embedding_model TEXT
                );
                CREATE INDEX IF NOT EXISTS sources_received_at ON sources(received_at);
                CREATE INDEX IF NOT EXISTS similar_cases_received_at
                ON similar_cases(json_extract(payload,'$.record.receivedAt'));
                CREATE TRIGGER IF NOT EXISTS exclude_validation_cases
                BEFORE INSERT ON similar_cases
                WHEN EXISTS (SELECT 1 FROM reference_exclusions WHERE voc_id=NEW.voc_id)
                BEGIN SELECT RAISE(IGNORE); END;
            """)

    @contextmanager
    def connect(self, review=False, write=False):
        path = self.directory / ("review.sqlite3" if review else "voc.sqlite3")
        db = sqlite3.connect(path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def register(self, data: bytes, filename: str, parsed: dict) -> dict:
        digest = hashlib.sha256(data).hexdigest()
        folder = self.directory / "uploads"
        folder.mkdir(exist_ok=True)
        path = folder / f"{digest}.xlsx"
        path.write_bytes(data)
        ids, conflicts, duplicates = (
            [],
            list(parsed["errors"]),
            parsed["duplicateCount"],
        )
        with self.connect(write=True) as db:
            for item in parsed["records"]:
                old = db.execute(
                    "SELECT input_hash FROM sources WHERE voc_id=?", (item["id"],)
                ).fetchone()
                if old:
                    if old["input_hash"] != item["inputHash"]:
                        conflicts.append(
                            {
                                "row": item["row"],
                                "id": item["id"],
                                "code": "EXISTING_ID_CONFLICT",
                            }
                        )
                        continue
                    duplicates += 1
                else:
                    record = mask_record(item["record"])
                    db.execute(
                        "INSERT INTO sources VALUES (?,?,?,?,?,?,?,?)",
                        (
                            item["id"],
                            str(path),
                            digest,
                            filename,
                            item["row"],
                            item["inputHash"],
                            record["receivedAt"],
                            dumps(record),
                        ),
                    )
                ids.append(item["id"])
            batch = {
                "id": str(uuid4()),
                "name": filename,
                "count": len(ids),
                "ids": ids,
                "errors": conflicts,
                "duplicateCount": duplicates,
                "status": "ready",
                "done": 0,
                "failed": 0,
                "targets": [],
                "analysisErrors": [],
                "createdAt": now(),
            }
            db.execute(
                "INSERT INTO batches VALUES (?,?,?)",
                (batch["id"], filename, dumps(batch)),
            )
        return batch

    def source(self, voc_id: str) -> dict:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM sources WHERE voc_id=?", (voc_id,)
            ).fetchone()
        if not row:
            raise KeyError(voc_id)
        return dict(row)

    def original(self, voc_id: str) -> dict:
        source = self.source(voc_id)
        record = get_original(
            source["file_path"], source["file_hash"], source["row_number"], self.catalog
        )
        record.update(receiptNo=voc_id, receivedAt=source["received_at"])
        return record

    def sources(self) -> list[dict]:
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM sources ORDER BY received_at, voc_id"
                )
            ]

    def analyzed_ids(self) -> set[str]:
        with self.connect() as db:
            return {r[0] for r in db.execute("SELECT DISTINCT voc_id FROM analyses")}

    def intake_summary(self) -> dict:
        with self.connect() as db:
            registered = db.execute("SELECT count(*) FROM sources").fetchone()[0]
            analyzed = db.execute(
                "SELECT count(DISTINCT a.voc_id) FROM analyses a JOIN sources s ON s.voc_id=a.voc_id"
            ).fetchone()[0]
        return {
            "registeredCount": registered,
            "analyzedCount": analyzed,
            "pendingCount": registered - analyzed,
        }

    def batch_records(self, batch_id: str, page=1, page_size=50) -> dict:
        batch = self.batch(batch_id)
        total = len(batch["ids"])
        page = min(page, max(1, (total + page_size - 1) // page_size))
        with self.connect() as db:
            rows = db.execute(
                "SELECT s.voc_id,s.row_number,s.record_json FROM json_each(?) b JOIN sources s ON s.voc_id=b.value ORDER BY CAST(b.key AS INTEGER) LIMIT ? OFFSET ?",
                (dumps(batch["ids"]), page_size, (page - 1) * page_size),
            ).fetchall()
        return {
            "items": [
                {
                    "id": r["voc_id"],
                    "sourceRow": r["row_number"],
                    "record": json.loads(r["record_json"]),
                }
                for r in rows
            ],
            "page": page,
            "pageSize": page_size,
            "total": total,
        }

    def batches(self) -> list[dict]:
        with self.connect() as db:
            return [
                json.loads(r[0])
                for r in db.execute("SELECT payload FROM batches ORDER BY rowid DESC")
            ]

    def batch(self, batch_id: str) -> dict:
        with self.connect() as db:
            row = db.execute(
                "SELECT payload FROM batches WHERE id=?", (batch_id,)
            ).fetchone()
        if not row:
            raise KeyError(batch_id)
        return json.loads(row[0])

    def update_batch(self, batch_id: str, **patch):
        with self.connect(write=True) as db:
            row = db.execute(
                "SELECT payload FROM batches WHERE id=?", (batch_id,)
            ).fetchone()
            if not row:
                raise KeyError(batch_id)
            value = json.loads(row[0])
            value.update(patch)
            db.execute(
                "UPDATE batches SET payload=? WHERE id=?", (dumps(value), batch_id)
            )
        return value

    def claim_batch(self, batch_id: str, targets: list[str]):
        with self.connect(write=True) as db:
            row = db.execute(
                "SELECT payload FROM batches WHERE id=?", (batch_id,)
            ).fetchone()
            if not row:
                raise KeyError(batch_id)
            batch = json.loads(row[0])
            if batch["status"] in ("queued", "running"):
                raise Conflict("이미 분석 중인 배치입니다.")
            if not targets or not set(targets).issubset(batch["ids"]):
                raise ValueError("분석 대상 ID를 확인하세요.")
            batch.update(
                status="queued",
                targets=list(dict.fromkeys(targets)),
                done=0,
                failed=0,
                analysisErrors=[],
                stopRequested=False,
            )
            db.execute(
                "UPDATE batches SET payload=? WHERE id=?", (dumps(batch), batch_id)
            )
        return batch

    def save_analysis(self, voc_id: str, payload: dict) -> dict:
        source = self.source(voc_id)
        value = dict(
            payload,
            analysisId=str(uuid4()),
            vocId=voc_id,
            createdAt=now(),
            inputHash=source["input_hash"],
            catalogVersion=self.catalog["version"],
            catalogHash=self.catalog_hash,
            catalogSnapshot=self.catalog,
        )
        with self.connect() as db:
            db.execute(
                "INSERT INTO analyses VALUES (?,?,?,?,?)",
                (
                    value["analysisId"],
                    voc_id,
                    value["createdAt"],
                    source["input_hash"],
                    dumps(value),
                ),
            )
        return value

    def analysis(self, analysis_id: str) -> dict:
        with self.connect() as db:
            row = db.execute(
                "SELECT payload FROM analyses WHERE id=?", (analysis_id,)
            ).fetchone()
        if not row:
            raise KeyError(analysis_id)
        return json.loads(row[0])

    def latest_analysis(self, voc_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT payload FROM analyses WHERE voc_id=? ORDER BY rowid DESC LIMIT 1",
                (voc_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None
