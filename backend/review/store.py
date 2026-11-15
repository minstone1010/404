"""검토 결과 저장소 (SQLite, outputs/review.sqlite3).

표 3개
- reviews       : 민원별 '사람이 정한' 분류·상태·보류 사유
- review_events : 처리 이력 (수정/승인/보류/되돌림/발송)
- mail_logs     : 메일 발송 기록 (성공·실패 모두)

2안의 voc.sqlite3와 파일을 나눠서, AI 분석 버전(signature)이 바뀌어도 사람이 한 일은 사라지지 않는다.
"""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from backend.config import settings

STATUSES = {"review", "approved", "hold", "sent"}


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ReviewStore:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("REVIEW_DB") or settings.output / "review.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS reviews (
                    voc_id TEXT PRIMARY KEY,
                    classification TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'review',
                    hold_reason TEXT NOT NULL DEFAULT '',
                    ai_department TEXT NOT NULL DEFAULT '',
                    updated_at TEXT,
                    updated_by TEXT
                );
                CREATE TABLE IF NOT EXISTS review_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voc_id TEXT,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '{}',
                    actor TEXT,
                    at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mail_logs (
                    mail_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dept TEXT, to_addr TEXT, subject TEXT,
                    voc_ids TEXT NOT NULL DEFAULT '[]',
                    file_name TEXT, mode TEXT, result TEXT NOT NULL,
                    error TEXT, actor TEXT, sent_at TEXT NOT NULL
                );
                """
            )

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    # ---------- 읽기 ----------
    def all_reviews(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM reviews").fetchall()
        return {r["voc_id"]: self._review(r) for r in rows}

    def review(self, voc_id):
        with self.connect() as db:
            r = db.execute("SELECT * FROM reviews WHERE voc_id=?", (voc_id,)).fetchone()
        return self._review(r) if r else None

    @staticmethod
    def _review(r):
        return dict(
            classification=json.loads(r["classification"]),
            status=r["status"],
            holdReason=r["hold_reason"],
            aiDepartment=r["ai_department"],
            updatedAt=r["updated_at"],
            updatedBy=r["updated_by"],
        )

    def events(self, limit=200, voc_id=None):
        sql, args = "SELECT * FROM review_events", []
        if voc_id:
            sql, args = sql + " WHERE voc_id=?", [voc_id]
        with self.connect() as db:
            rows = db.execute(sql + " ORDER BY event_id DESC LIMIT ?", (*args, limit)).fetchall()
        return [
            dict(id=r["event_id"], vocId=r["voc_id"], action=r["action"],
                 detail=json.loads(r["detail"]), actor=r["actor"], at=r["at"])
            for r in rows
        ]

    def mails(self, limit=200):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM mail_logs ORDER BY mail_id DESC LIMIT ?", (limit,)).fetchall()
        return [
            dict(id=r["mail_id"], dept=r["dept"], to=r["to_addr"], subject=r["subject"],
                 vocIds=json.loads(r["voc_ids"]), fileName=r["file_name"], mode=r["mode"],
                 result=r["result"], error=r["error"], actor=r["actor"], sentAt=r["sent_at"])
            for r in rows
        ]

    # ---------- 쓰기 (모든 변경은 이력 1줄과 함께 한 번에 저장) ----------
    def _upsert(self, db, voc_id, actor, **fields):
        cur = db.execute("SELECT * FROM reviews WHERE voc_id=?", (voc_id,)).fetchone()
        base = self._review(cur) if cur else dict(classification={}, status="review", holdReason="", aiDepartment="")
        cls = fields.get("classification", base["classification"])
        db.execute(
            "INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?,?)",
            (
                voc_id,
                json.dumps(cls, ensure_ascii=False),
                fields.get("status", base["status"]),
                fields.get("hold_reason", base["holdReason"]),
                fields.get("ai_department") or base["aiDepartment"],
                now(),
                actor,
            ),
        )
        return base

    def _event(self, db, voc_id, action, detail, actor):
        db.execute(
            "INSERT INTO review_events (voc_id, action, detail, actor, at) VALUES (?,?,?,?,?)",
            (voc_id, action, json.dumps(detail, ensure_ascii=False), actor, now()),
        )

    def set_classification(self, voc_id, changes, actor, ai_department=""):
        """바뀐 항목만 받아 저장. 이력에는 바뀌기 전·후 값을 남긴다."""
        with self.lock, self.connect() as db:
            cur = db.execute("SELECT * FROM reviews WHERE voc_id=?", (voc_id,)).fetchone()
            old = self._review(cur)["classification"] if cur else {}
            merged = {**old, **changes}
            self._upsert(db, voc_id, actor, classification=merged, ai_department=ai_department)
            self._event(db, voc_id, "수정", {"before": {k: old.get(k, "") for k in changes}, "after": changes}, actor)

    def set_status(self, voc_id, status, actor, action, detail=None, hold_reason="", ai_department=""):
        assert status in STATUSES
        with self.lock, self.connect() as db:
            self._upsert(db, voc_id, actor, status=status, hold_reason=hold_reason, ai_department=ai_department)
            self._event(db, voc_id, action, detail or {}, actor)

    def log_mail(self, dept, to, subject, voc_ids, file_name, mode, result, error, actor):
        with self.lock, self.connect() as db:
            cur = db.execute(
                "INSERT INTO mail_logs (dept, to_addr, subject, voc_ids, file_name, mode, result, error, actor, sent_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (dept, to, subject, json.dumps(voc_ids), file_name, mode, result, error, actor, now()),
            )
            self._event(
                db, None, "발송" if result == "성공" else "발송실패",
                {"dept": dept, "to": to, "count": len(voc_ids), "mailId": cur.lastrowid, "error": error}, actor,
            )
            return cur.lastrowid
