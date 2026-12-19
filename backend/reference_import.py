"""One resumable reference import per single-worker server."""

import hashlib
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from tempfile import NamedTemporaryFile

from .excel import read_voc_workbook
from .masking import reference_batch_size
from .storage import Conflict


class ReferenceImport:
    batch_size = 16

    def __init__(self, similarity):
        self.similarity = similarity
        self.storage = similarity.storage
        self.path = self.storage.directory / "reference.pending"
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="reference-import")
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.active = False
        with self.storage.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS reference_job(id INTEGER PRIMARY KEY, state TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS imported_references(digest TEXT PRIMARY KEY)"
            )
            row = db.execute("SELECT state FROM reference_job WHERE id=1").fetchone()
        self.job = json.loads(row[0]) if row else None
        if self.job and self.job["phase"] in ("reading", "masking", "pausing"):
            self.job["phase"] = "paused"
        if not self.job or self.job["phase"] in ("done", "cancelled"):
            self.path.unlink(missing_ok=True)

    def status(self):
        with self.lock:
            if not self.job:
                return None
            result = dict(self.job)
            result.pop("digest")
            if (
                self.active
                and self.stop.is_set()
                and result["phase"] in ("reading", "masking")
            ):
                result["phase"] = "pausing"
            return result

    def _save(self, db, job):
        db.execute(
            "INSERT OR REPLACE INTO reference_job VALUES (1,?)", (json.dumps(job),)
        )

    def _update(self, **values):
        job = self.job | values
        with self.storage.connect(write=True) as db:
            self._save(db, job)
            if job["phase"] == "done" and job["registered"]:
                db.execute(
                    "INSERT OR IGNORE INTO imported_references VALUES (?)",
                    (job["digest"],),
                )
        self.job = job

    def submit(self, data):
        digest = hashlib.sha256(data).hexdigest()
        with self.lock:
            with self.storage.connect() as db:
                if db.execute(
                    "SELECT 1 FROM imported_references WHERE digest=?", (digest,)
                ).fetchone():
                    raise Conflict("이미 등록한 파일입니다.")
            if (
                self.job
                and self.job["digest"] == digest
                and self.job["phase"] != "done"
            ):
                raise Conflict("이미 접수한 파일입니다. 현재 작업 상태를 확인하세요.")
            if self.active or (self.job and self.job["phase"] in ("paused", "failed")):
                raise Conflict("진행 중인 과거 민원 등록을 완료하거나 취소해 주세요.")
            with NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                f.write(data)
            os.replace(f.name, self.path)
            self.job = dict(
                digest=digest,
                phase="reading",
                total=0,
                processed=0,
                registered=0,
                unmapped=0,
                errors=0,
                duplicates=0,
                eta=None,
            )
            self._start()
        return {"accepted": True}

    def _start(self):
        self._update(phase="reading", eta=None, error=None)
        self.stop.clear()
        self.active = True
        self.pool.submit(self._run)

    def control(self, action):
        with self.lock:
            if action == "pause" and self.active:
                self.stop.set()
            elif (
                not self.active
                and self.job
                and self.job["phase"] in ("paused", "failed")
            ):
                if action == "resume":
                    self._start()
                elif action == "cancel":
                    self._update(phase="cancelled", digest="", eta=None)
                    self.path.unlink(missing_ok=True)
                else:
                    raise Conflict("현재 작업은 일시정지할 수 없습니다.")
            else:
                raise Conflict(
                    "작업 상태가 변경되었습니다. 새로고침 후 다시 시도하세요."
                )
        return {"accepted": True}

    def _run(self):
        try:
            data = self.path.read_bytes()
            if hashlib.sha256(data).hexdigest() != self.job["digest"]:
                raise ValueError("FILE_CHANGED")
            parsed = read_voc_workbook(data, self.storage.catalog)
            records = parsed["records"]
            start = self.job["processed"]
            self._update(
                phase="masking",
                total=len(records),
                errors=len(parsed["errors"]),
                duplicates=parsed["duplicateCount"],
            )
            batch_size = reference_batch_size(self.batch_size)
            began = time.monotonic()
            for pos in range(start, len(records), batch_size):
                if self.stop.is_set():
                    self._update(phase="paused", eta=None)
                    return
                batch = records[pos : pos + batch_size]
                end = pos + len(batch)
                next_job = dict(self.job)

                def checkpoint(db, count, unmapped):
                    # Commit the cursor and corresponding masked rows together.
                    rate = (time.monotonic() - began) / (end - start)
                    next_job.update(
                        processed=end,
                        registered=self.job["registered"] + count,
                        unmapped=self.job["unmapped"] + unmapped,
                        eta=round(rate * (len(records) - end)),
                        perSecond=round(1 / max(rate, 1e-9), 2),
                    )
                    self._save(db, next_job)

                self.similarity.seed({"records": batch, "errors": []}, checkpoint)
                self.job = next_job
            self._update(phase="done", eta=None)
            self.path.unlink(missing_ok=True)
        except Exception as exc:
            logging.getLogger(__name__).error(
                "참고 자료 등록 실패 (%s)", type(exc).__name__
            )
            reason = (
                "엑셀 형식 또는 필수 열 확인 필요"
                if self.job["phase"] == "reading"
                else type(exc).__name__
            )
            self._update(phase="failed", eta=None, error=reason)
        finally:
            with self.lock:
                self.active = False
            if self.similarity.on_change:
                self.similarity.on_change()

    def close(self):
        self.stop.set()
        self.pool.shutdown(wait=True)
