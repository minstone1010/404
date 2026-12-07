"""검토 DB의 단일 쓰기 책임. 수정값과 승인 스냅샷을 분리한다."""

from __future__ import annotations

import hashlib
import io
import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from uuid import uuid4

from openpyxl import load_workbook

from ..analysis import build_review_summary, final_choice, visible_classification
from ..storage import Conflict, dumps, now

_APPROVED_DEPT = "json_extract(payload,'$.snapshot.classification.dept')"
_READY_FOR_EXPORT = "json_extract(payload,'$.status')='approved' AND json_type(payload,'$.snapshot')='object'"


class ReviewService:
    def __init__(self, storage):
        self.storage = storage
        with storage.connect(review=True) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reviews (voc_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS review_events (
                    id INTEGER PRIMARY KEY, voc_id TEXT NOT NULL, at TEXT NOT NULL,
                    actor TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (voc_id TEXT PRIMARY KEY, version INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, status TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS delivery_items (
                    delivery_id TEXT NOT NULL, voc_id TEXT NOT NULL, approval_revision INTEGER NOT NULL,
                    PRIMARY KEY(delivery_id, voc_id), FOREIGN KEY(delivery_id) REFERENCES deliveries(id)
                );
            """)
            db.execute(
                f"CREATE INDEX IF NOT EXISTS reviews_export_dept ON reviews({_APPROVED_DEPT}) "
                f"WHERE {_READY_FOR_EXPORT}"
            )
            db.execute("""
                CREATE INDEX IF NOT EXISTS reviews_reference_revision ON reviews(voc_id)
                WHERE json_extract(payload,'$.approvalRevision') > 0
            """)

    def reset_inbox(self):
        with self.storage.connect() as db:
            db.execute(
                "ATTACH DATABASE ? AS review_db",
                (str(self.storage.directory / "review.sqlite3"),),
            )
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM batches WHERE json_extract(payload,'$.status') IN ('queued','running') LIMIT 1").fetchone():
                raise Conflict("분석이 진행 중입니다. 분석을 마치거나 중단한 뒤 초기화해 주세요.")
            if db.execute("SELECT 1 FROM review_db.deliveries WHERE status IN ('sending','unknown') LIMIT 1").fetchone():
                raise Conflict("발송 상태를 확인한 뒤 초기화해 주세요.")
            for table in ("delivery_items", "deliveries", "review_events", "outbox", "reviews"):
                db.execute(f"DELETE FROM review_db.{table}")
            db.execute("DELETE FROM main.similar_cases WHERE json_extract(payload,'$.labelSource')='human_approved'")
            for table in ("analyses", "batches", "sources"):
                db.execute(f"DELETE FROM main.{table}")

    @staticmethod
    def _load(db, voc_id):
        row = db.execute(
            "SELECT payload FROM reviews WHERE voc_id=?", (voc_id,)
        ).fetchone()
        if not row:
            raise KeyError(voc_id)
        return json.loads(row[0])

    @staticmethod
    def _check(value, expected):
        if value["version"] != expected:
            raise Conflict(
                "다른 작업으로 값이 변경됐습니다. 최신 값을 다시 읽어주세요."
            )

    @staticmethod
    def _write(db, value, action, actor, event):
        if actor != "analysis":
            value["hasHumanChanges"] = True
        value["version"] += 1
        db.execute(
            "UPDATE reviews SET payload=? WHERE voc_id=?", (dumps(value), value["id"])
        )
        db.execute(
            "INSERT INTO review_events(voc_id,at,actor,action,payload) VALUES(?,?,?,?,?)",
            (value["id"], now(), actor, action, dumps(event)),
        )

    @staticmethod
    def _enqueue(db, value):
        db.execute(
            "INSERT INTO outbox VALUES (?,?) ON CONFLICT(voc_id) DO UPDATE SET version=excluded.version",
            (value["id"], value["version"]),
        )

    def ensure(self, analysis):
        value = {
            "id": analysis["vocId"],
            "analysisId": analysis["analysisId"],
            "classification": analysis["classification"],
            "status": "review",
            "version": 1,
            "approvalRevision": 0,
            "resolutions": {},
            "holdReason": "",
            "snapshot": None,
            "hasHumanChanges": False,
        }
        with self.storage.connect(review=True, write=True) as db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO reviews VALUES (?,?)",
                (value["id"], dumps(value)),
            )
            if inserted.rowcount == 0:
                current = self._load(db, value["id"])
                untouched = (
                    current["status"] == "review"
                    and not current.get("hasHumanChanges", current["version"] > 1)
                    and not current["resolutions"]
                    and not current.get("snapshot")
                )
                if untouched and current["analysisId"] != analysis["analysisId"]:
                    previous = current["analysisId"]
                    current.update(
                        analysisId=analysis["analysisId"],
                        classification=analysis["classification"],
                        hasHumanChanges=False,
                    )
                    self._write(
                        db,
                        current,
                        "미검토 AI 초안 갱신",
                        "analysis",
                        {
                            "previousAnalysisId": previous,
                            "analysisId": analysis["analysisId"],
                        },
                    )

    def state(self, voc_id):
        with self.storage.connect(review=True) as db:
            return self._load(db, voc_id)

    def unresolved(self, value, analysis):
        issues = {
            k: v
            for k, v in analysis["fieldReviews"].items()
            if k != "개인정보" and k not in value["resolutions"]
        }
        for key in self.storage.catalog["order"]:
            current = value["classification"].get(key)
            if not final_choice(key, current, self.storage.catalog) and not (
                key == "note" and not current
            ):
                issues.setdefault(
                    key,
                    {
                        "code": "DRAFT_UNRESOLVED",
                        "message": f"{self.storage.catalog['taxonomy'][key]['label']}: 담당자가 구체적인 값을 확정하세요.",
                        "resolved": False,
                    },
                )
        return issues

    def get(self, voc_id):
        value = self.state(voc_id)
        analysis = self.storage.analysis(value["analysisId"])
        source = self.storage.source(voc_id)
        latest = self.storage.latest_analysis(voc_id)
        issues = self.unresolved(value, analysis)
        # 원시 모델 출력·분류표 전체는 목록 응답에 포함하지 않는다.
        result = {
            k: v
            for k, v in analysis.items()
            if k not in ("rawOutput", "catalogSnapshot")
        }
        result.update(
            id=voc_id,
            fileName=source["file_name"],
            sourceRow=source["row_number"],
            record=json.loads(source["record_json"]),
            classification=visible_classification(
                value["classification"], self.storage.catalog
            ),
            initialClassification=visible_classification(
                analysis["classification"], self.storage.catalog
            ),
            flags=list(issues),
            fieldReviews={
                k: dict(v, resolved=k in value["resolutions"])
                for k, v in analysis["fieldReviews"].items()
                if k != "개인정보"
            },
            resolutions=value["resolutions"],
            reviewVersion=value["version"],
            status=value["status"],
            holdReason=value["holdReason"],
            approvalRevision=value["approvalRevision"],
            latestAnalysisId=latest["analysisId"] if latest else value["analysisId"],
        )
        result["reviewSummary"] = result["reason"] = build_review_summary(
            issues, analysis["similarCases"], self.storage.catalog["departmentNames"]
        )
        for key, issue in issues.items():
            result["fieldReviews"].setdefault(key, issue)
        return result

    def list(self):
        with self.storage.connect(review=True) as db:
            ids = [
                r[0]
                for r in db.execute("SELECT voc_id FROM reviews ORDER BY rowid DESC")
            ]
        return [self.get(voc_id) for voc_id in ids]

    def departments(self, directory, *, summary=False):
        with self.storage.connect(review=True) as db:
            counts = dict(
                db.execute(
                    f"SELECT {_APPROVED_DEPT}, count(*) FROM reviews WHERE {_READY_FOR_EXPORT} "
                    f"GROUP BY {_APPROVED_DEPT}"
                )
            )
        groups = [
            {
                "dept": dept,
                "name": name,
                "email": directory.get(dept),
                "readyCount": counts.get(dept, 0),
            }
            for dept, name in self.storage.catalog["departmentNames"].items()
        ]
        if not summary:
            # 기존 상세 응답을 쓰는 호출자도 승인 건만 읽는다.
            with self.storage.connect(review=True) as db:
                approved = db.execute(
                    f"SELECT voc_id, {_APPROVED_DEPT} AS dept FROM reviews "
                    f"WHERE {_READY_FOR_EXPORT} ORDER BY rowid DESC"
                ).fetchall()
            ready = {group["dept"]: [] for group in groups}
            for row in approved:
                if row["dept"] in ready:
                    item = self.get(row["voc_id"])
                    if (
                        item["status"] == "approved"
                        and item["classification"]["dept"] == row["dept"]
                    ):
                        ready[row["dept"]].append(item)
            for group in groups:
                group["ready"] = ready[group["dept"]]
                group["readyCount"] = len(group["ready"])
        return groups

    def department_records(self, dept, page=None, page_size=50):
        if dept not in self.storage.catalog["departmentNames"]:
            raise KeyError(dept)
        where = f"{_READY_FOR_EXPORT} AND {_APPROVED_DEPT}=?"
        with self.storage.connect(review=True) as db:
            db.execute("BEGIN")
            total = db.execute(
                f"SELECT count(*) FROM reviews WHERE {where}", (dept,)
            ).fetchone()[0]
            query = (
                "SELECT json_extract(payload,'$.snapshot') FROM reviews "
                f"WHERE {where} ORDER BY rowid DESC"
            )
            params = [dept]
            if page is not None:
                page = min(page, max(1, (total + page_size - 1) // page_size))
                query += " LIMIT ? OFFSET ?"
                params.extend([page_size, (page - 1) * page_size])
            snapshots = [json.loads(row[0]) for row in db.execute(query, params)]
        return {
            "total": total,
            "page": page,
            "items": [
                {
                    "id": s["id"],
                    "status": "approved",
                    "record": s["record"],
                    "classification": visible_classification(
                        s["classification"], self.storage.catalog
                    ),
                    "approvalRevision": s["approvalRevision"],
                    "flags": [],
                }
                for s in snapshots
            ],
        }

    def inbox(self, page=1, page_size=50, status="all", dept="", query=""):
        """원본 전체에 검토 상태를 결합한다. 미분석 건의 AI 값은 만들지 않는다."""
        if status not in ("all", "pending", "review", "hold", "approved", "attention"):
            raise ValueError("조회 상태를 확인하세요.")
        with self.storage.connect(review=True) as db:
            db.execute(
                "ATTACH DATABASE ? AS voc",
                (str(self.storage.directory / "voc.sqlite3"),),
            )
            joined = """
                FROM voc.sources s
                LEFT JOIN reviews r ON r.voc_id=s.voc_id
                LEFT JOIN voc.analyses a ON a.id=json_extract(r.payload,'$.analysisId')
            """
            state = "coalesce(json_extract(r.payload,'$.status'),'pending')"
            attention = f"""({state} IN ('review','hold') AND EXISTS (
                SELECT 1 FROM json_each(a.payload,'$.fieldReviews') f
                WHERE f.key != '개인정보' AND NOT EXISTS (
                    SELECT 1 FROM json_each(r.payload,'$.resolutions') resolved
                    WHERE resolved.key=f.key
                )
            ))"""
            counts = dict.fromkeys(
                ("all", "pending", "review", "hold", "approved", "attention"), 0
            )
            for row in db.execute(
                f"SELECT {state} AS status,count(*) AS n,sum({attention}) AS attention {joined} GROUP BY {state}"
            ):
                key = "approved" if row["status"] == "sent" else row["status"]
                counts[key] += row["n"]
                counts["all"] += row["n"]
                counts["attention"] += row["attention"] or 0
            conditions, params = [], []
            if status == "attention":
                conditions.append(attention)
            elif status == "approved":
                conditions.append(f"{state} IN ('approved','sent')")
            elif status != "all":
                conditions.append(f"{state}=?")
                params.append(status)
            if dept:
                conditions.append("json_extract(r.payload,'$.classification.dept')=?")
                params.append(dept)
            if query.strip():
                conditions.append(
                    "(instr(s.voc_id,?)>0 OR instr(json_extract(s.record_json,'$.title'),?)>0)"
                )
                params.extend([query.strip()] * 2)
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            total = db.execute(f"SELECT count(*) {joined}{where}", params).fetchone()[0]
            page = min(page, max(1, (total + page_size - 1) // page_size))
            rows = db.execute(
                f"SELECT s.*,{state} AS status,{attention} AS attention {joined}{where} "
                "ORDER BY s.received_at,s.voc_id LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size],
            ).fetchall()
        items = []
        for row in rows:
            if row["status"] != "pending":
                value = self.get(row["voc_id"])
            else:
                value = {
                    "id": row["voc_id"],
                    "fileName": row["file_name"],
                    "sourceRow": row["row_number"],
                    "record": json.loads(row["record_json"]),
                    "status": "pending",
                    "classification": visible_classification(
                        {}, self.storage.catalog, pending=True
                    ),
                    "summary": "AI 분석 전",
                    "reason": "AI 분석 전입니다. 원본을 먼저 확인할 수 있습니다.",
                    "flags": [],
                }
            value["needsAttention"] = bool(row["attention"])
            items.append(value)
        return {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "counts": counts,
        }

    def save(self, voc_id, expected, classification, confirmations, comment, actor):
        catalog = self.storage.catalog
        for key, value in classification.items():
            if (
                key not in catalog["taxonomy"]
                or not isinstance(value, str)
                or value
                not in [
                    catalog["draftValues"]["unknown"],
                    *catalog["taxonomy"][key]["options"],
                    *(
                        [catalog["draftValues"]["notApplicable"]]
                        if not catalog["taxonomy"][key]["required"]
                        else []
                    ),
                ]
            ):
                raise ValueError(f"허용되지 않은 분류: {key}")
        if any(k not in [*catalog["order"], "개인정보"] for k in confirmations):
            raise ValueError("확인 항목을 확인하세요.")
        with self.storage.connect(review=True, write=True) as db:
            value = self._load(db, voc_id)
            self._check(value, expected)
            if value["status"] not in ("review", "hold"):
                raise Conflict("승인·발송된 민원은 먼저 재검토로 전환하세요.")
            before = dict(value["classification"])
            value["classification"].update(classification)
            for key in set(classification) | set(confirmations):
                if key != "개인정보" and not final_choice(
                    key, value["classification"][key], catalog
                ):
                    value["resolutions"].pop(key, None)
                    continue
                value["resolutions"][key] = {
                    "actor": actor,
                    "at": now(),
                    "comment": comment
                    or ("값 수정" if key in classification else "현재 값 확인"),
                }
            self._write(
                db,
                value,
                "수정·확인",
                actor,
                {
                    "before": before,
                    "after": value["classification"],
                    "confirmations": confirmations,
                    "comment": comment,
                },
            )
        return self.get(voc_id)

    def approve(self, items, actor):
        if not items or len({i["id"] for i in items}) != len(items):
            raise ValueError("중복 없는 승인 대상이 필요합니다.")
        with self.storage.connect(review=True, write=True) as db:
            for item in items:
                value = self._load(db, item["id"])
                expected = item["expectedReviewVersion"]
                if (
                    value["status"] in ("approved", "sent")
                    and value.get("approvedFromVersion") == expected
                ):
                    continue
                self._check(value, expected)
                if value["status"] not in ("review", "hold"):
                    raise Conflict("검토 상태에서만 승인할 수 있습니다.")
                analysis = self.storage.analysis(value["analysisId"])
                if analysis["catalogHash"] != self.storage.catalog_hash:
                    raise Conflict("분류 기준이 변경됐습니다. 새 분석을 적용하세요.")
                for key, field in self.storage.catalog["taxonomy"].items():
                    current = value["classification"].get(key, "")
                    if not current and not field["required"]:
                        current = value["classification"][key] = self.storage.catalog[
                            "draftValues"
                        ]["notApplicable"]
                    if not final_choice(key, current, self.storage.catalog):
                        raise ValueError(f"필수 분류를 확정하세요: {field['label']}")
                unresolved = self.unresolved(value, analysis)
                if unresolved:
                    raise ValueError("확인하지 않은 항목: " + ", ".join(unresolved))
                source = self.storage.source(value["id"])
                value["approvalRevision"] += 1
                value["approvedFromVersion"] = expected
                value["status"] = "approved"
                value["holdReason"] = ""
                snapshot = {
                    "id": value["id"],
                    "analysisId": value["analysisId"],
                    "approvalRevision": value["approvalRevision"],
                    "classification": dict(value["classification"]),
                    "initialClassification": analysis["classification"],
                    "record": json.loads(source["record_json"]),
                    "approvedBy": actor,
                    "approvedAt": now(),
                    "catalogHash": analysis["catalogHash"],
                    "changedFields": [
                        k
                        for k in self.storage.catalog["order"]
                        if value["classification"][k] != analysis["classification"][k]
                    ],
                }
                value["snapshot"] = snapshot
                self._write(db, value, "승인", actor, snapshot)
                self._enqueue(db, value)
        return [self.get(i["id"]) for i in items]

    def transition(self, voc_id, expected, action, reason, actor):
        if not reason.strip():
            raise ValueError("보류·재검토 사유를 입력하세요.")
        with self.storage.connect(review=True, write=True) as db:
            value = self._load(db, voc_id)
            self._check(value, expected)
            if action == "hold" and value["status"] not in ("review", "hold"):
                raise Conflict("승인된 민원은 먼저 재검토로 전환하세요.")
            self._assert_not_sending(db, voc_id)
            value.update(
                status="hold" if action == "hold" else "review",
                holdReason=reason,
                snapshot=None,
            )
            self._write(
                db,
                value,
                "보류" if action == "hold" else "승인 취소·재검토",
                actor,
                {"reason": reason},
            )
            if value["approvalRevision"] > 0:
                self._enqueue(db, value)
        return self.get(voc_id)

    def adopt(self, voc_id, expected, analysis_id, actor):
        analysis = self.storage.analysis(analysis_id)
        if analysis["vocId"] != voc_id:
            raise ValueError("다른 민원의 분석 결과입니다.")
        with self.storage.connect(review=True, write=True) as db:
            value = self._load(db, voc_id)
            self._check(value, expected)
            if value["status"] not in ("review", "hold"):
                raise Conflict("새 분석을 적용하려면 먼저 재검토로 전환하세요.")
            value.update(
                analysisId=analysis_id,
                classification=analysis["classification"],
                resolutions={},
                status="review",
                holdReason="",
                snapshot=None,
            )
            self._write(db, value, "새 분석 적용", actor, {"analysisId": analysis_id})
        return self.get(voc_id)

    def active_snapshots(self):
        with self.storage.connect(review=True) as db:
            return [
                v["snapshot"]
                for r in db.execute("SELECT payload FROM reviews")
                if (v := json.loads(r[0]))["status"] in ("approved", "sent")
                and v["snapshot"]
            ]

    def states(self):
        with self.storage.connect(review=True) as db:
            return {
                v["id"]: v
                for r in db.execute("SELECT payload FROM reviews")
                if (v := json.loads(r[0]))
            }

    def reference_states(self):
        # 초안·최초 보류는 참고 라벨을 가리지 않는다. 승인 이력이 있는 ID만 반환한다.
        with self.storage.connect(review=True) as db:
            rows = db.execute("""
                SELECT voc_id, json_extract(payload,'$.status') AS status,
                       json_extract(payload,'$.approvalRevision') AS approvalRevision,
                       json_extract(payload,'$.snapshot.classification.dept') AS department
                FROM reviews WHERE json_extract(payload,'$.approvalRevision') > 0
            """)
            return {row["voc_id"]: dict(row) for row in rows}

    def history(self):
        with self.storage.connect(review=True) as db:
            return [
                dict(r, payload=json.loads(r["payload"]))
                for r in db.execute(
                    "SELECT * FROM review_events ORDER BY id DESC LIMIT 1000"
                )
            ]

    def deliveries(self):
        with self.storage.connect(review=True) as db:
            return [
                dict(json.loads(r["payload"]), status=r["status"])
                for r in db.execute("SELECT * FROM deliveries ORDER BY rowid DESC")
            ]

    def resolve_delivery(self, delivery_id, status, reason, actor):
        if status not in ("sent", "failed") or not reason.strip():
            raise ValueError("메일 서버에서 확인한 결과와 확인 사유가 필요합니다.")
        with self.storage.connect(review=True, write=True) as db:
            row = db.execute(
                "SELECT * FROM deliveries WHERE id=?", (delivery_id,)
            ).fetchone()
            if not row:
                raise KeyError(delivery_id)
            if row["status"] != "unknown":
                raise Conflict("결과가 불명확한 발송만 확인 처리할 수 있습니다.")
            payload = json.loads(row["payload"])
            payload.update(
                status=status,
                resolutionReason=reason,
                resolvedBy=actor,
                resolvedAt=now(),
            )
            if status == "sent":
                payload["sentAt"] = now()
            for item in db.execute(
                "SELECT * FROM delivery_items WHERE delivery_id=?", (delivery_id,)
            ).fetchall():
                value = self._load(db, item["voc_id"])
                if (
                    status == "sent"
                    and value["approvalRevision"] == item["approval_revision"]
                ):
                    value["status"] = "sent"
                self._write(
                    db,
                    value,
                    "메일 결과 확인: " + status,
                    actor,
                    {"deliveryId": delivery_id, "reason": reason},
                )
            db.execute(
                "UPDATE deliveries SET status=?,payload=? WHERE id=?",
                (status, dumps(payload), delivery_id),
            )
        return payload

    @staticmethod
    def _assert_not_sending(db, voc_id):
        if db.execute(
            "SELECT 1 FROM delivery_items i JOIN deliveries d ON d.id=i.delivery_id WHERE i.voc_id=? AND d.status IN ('sending','unknown')",
            (voc_id,),
        ).fetchone():
            raise Conflict("발송 중이거나 결과 확인이 필요한 민원입니다.")

    def send(self, metadata, attachment: bytes, actor):
        # 실제 주소·SMTP가 없으면 성공 처리하지 않는다.
        host, sender = os.getenv("SMTP_HOST"), os.getenv("SMTP_FROM")
        directory = json.loads(os.getenv("VOC_DEPT_EMAILS", "{}"))
        recipient = directory.get(metadata["dept"])
        if not host or not sender or not recipient:
            raise ValueError("SMTP_HOST, SMTP_FROM, VOC_DEPT_EMAILS 설정이 필요합니다.")
        if not metadata["subject"].strip() or not metadata["body"].strip():
            raise ValueError("제목과 본문이 필요합니다.")
        if "\n" in metadata["subject"] or "\r" in metadata["subject"]:
            raise ValueError("메일 제목에는 줄바꿈을 넣을 수 없습니다.")
        if len(attachment) > 30 * 1024 * 1024:
            raise ValueError("첨부 파일이 너무 큽니다.")
        items = metadata["items"]
        if not items or len({i["id"] for i in items}) != len(items):
            raise ValueError("중복 없는 발송 대상이 필요합니다.")
        request_key = metadata["requestKey"]
        fingerprint = hashlib.sha256(dumps(metadata).encode() + attachment).hexdigest()
        delivery_id = str(uuid4())
        with self.storage.connect(review=True, write=True) as db:
            previous = db.execute(
                "SELECT status,payload FROM deliveries WHERE request_key=?",
                (request_key,),
            ).fetchone()
            if previous:
                previous_payload = json.loads(previous["payload"])
                if previous_payload["fingerprint"] != fingerprint:
                    raise Conflict("같은 발송 요청 키의 내용이 다릅니다.")
                if previous["status"] == "sent":
                    return previous_payload
                raise Conflict(
                    "이미 시도한 요청입니다. 발송 이력에서 결과를 확인하세요."
                )
            snapshots = []
            for item in items:
                value = self._load(db, item["id"])
                if (
                    value["status"] != "approved"
                    or value["approvalRevision"] != item["approvalRevision"]
                    or value["snapshot"]["classification"]["dept"] != metadata["dept"]
                ):
                    raise Conflict(
                        "첨부 생성 이후 승인값이 변경됐습니다. 파일을 다시 생성하세요."
                    )
                self._assert_not_sending(db, item["id"])
                snapshots.append(value["snapshot"])
            self._validate_attachment(attachment, snapshots)
            folder = self.storage.directory / "attachments"
            folder.mkdir(exist_ok=True)
            (folder / f"{delivery_id}.xlsx").write_bytes(attachment)
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = (
                sender,
                recipient,
                metadata["subject"],
            )
            message["Message-ID"] = f"<{delivery_id}@voc.local>"
            message.set_content(metadata["body"])
            message.add_attachment(
                attachment,
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=f"KORAIL_VOC_{metadata['dept']}.xlsx",
            )
            payload = {
                "id": delivery_id,
                "fingerprint": fingerprint,
                "status": "sending",
                "dept": metadata["dept"],
                "to": recipient,
                "subject": metadata["subject"],
                "count": len(items),
                "at": now(),
            }
            db.execute(
                "INSERT INTO deliveries VALUES (?,?,?,?)",
                (delivery_id, request_key, "sending", dumps(payload)),
            )
            db.executemany(
                "INSERT INTO delivery_items VALUES (?,?,?)",
                [(delivery_id, i["id"], i["approvalRevision"]) for i in items],
            )
        status = "unknown"
        try:
            with smtplib.SMTP(
                host, int(os.getenv("SMTP_PORT", "587")), timeout=30
            ) as smtp:
                if os.getenv("SMTP_STARTTLS", "1") == "1":
                    smtp.starttls(context=ssl.create_default_context())
                if os.getenv("SMTP_USER"):
                    smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                refused = smtp.send_message(message)
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)
            status = "sent"
        except (
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
            smtplib.SMTPAuthenticationError,
            ConnectionRefusedError,
        ):
            status = "failed"
        except (OSError, smtplib.SMTPException):
            status = "unknown"
        payload.update(status=status, sentAt=now() if status == "sent" else None)
        with self.storage.connect(review=True, write=True) as db:
            db.execute(
                "UPDATE deliveries SET status=?,payload=? WHERE id=?",
                (status, dumps(payload), delivery_id),
            )
            for item in items:
                value = self._load(db, item["id"])
                if status == "sent":
                    value["status"] = "sent"
                self._write(
                    db,
                    value,
                    "메일 " + status,
                    actor,
                    {
                        "deliveryId": delivery_id,
                        "approvalRevision": item["approvalRevision"],
                    },
                )
        if status != "sent":
            raise Conflict(
                "발송 실패"
                if status == "failed"
                else "발송 결과가 불명확합니다. 중복 발송 전에 메일 서버 기록을 확인하세요."
            )
        return payload

    def _validate_attachment(self, attachment, snapshots):
        wb = load_workbook(io.BytesIO(attachment), read_only=True, data_only=False)
        try:
            ws = wb["민원 목록"]
            rows = list(ws.iter_rows(values_only=True))
            expected_headers = [
                c["header"] for c in self.storage.catalog["columns"]
            ] + [
                "[확정] " + self.storage.catalog["taxonomy"][k]["label"]
                for k in self.storage.catalog["order"]
            ]
            if list(rows[0]) != expected_headers or len(rows) - 1 != len(snapshots):
                raise ValueError("첨부 파일의 열·건수가 승인 대상과 다릅니다.")
            expected = {s["id"]: s for s in snapshots}
            seen = set()
            for row in rows[1:]:
                voc_id = str(row[0])
                if voc_id not in expected or voc_id in seen:
                    raise ValueError("첨부의 민원 ID가 승인 대상과 다릅니다.")
                seen.add(voc_id)
                snapshot = expected[voc_id]
                values = [
                    snapshot["record"].get(c["key"], "")
                    for c in self.storage.catalog["columns"]
                ]
                values += [
                    self.storage.catalog["departmentNames"].get(
                        snapshot["classification"][k], ""
                    )
                    if k == "dept"
                    else snapshot["classification"][k]
                    for k in self.storage.catalog["order"]
                ]
                if ["" if v is None else str(v) for v in row] != values:
                    raise ValueError("첨부 내용이 승인 스냅샷과 다릅니다.")
        finally:
            wb.close()
