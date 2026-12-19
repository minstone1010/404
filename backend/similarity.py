"""MiniLM 검색과 ID별 사례 갱신. 인덱스의 승인 라벨은 조회 시에도 검토 DB와 대조한다."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading

import faiss
import numpy as np

from .masking import mask_reference_records, reference_batch_size
from .routing import comparison_reasons, map_department
from .storage import dumps


def fingerprint(record):
    text = re.sub(r"\s+", "", record["title"] + "\n" + record["question"])
    return hashlib.sha256(text.encode()).hexdigest()


def comparison_facts(record, entities=None, catalog=None):
    entities = entities or {}
    text = record["title"] + "\n" + record["question"]
    facilities = [
        x
        for x in (
            "엘리베이터",
            "에스컬레이터",
            "화장실",
            "전광판",
            "자동발매기",
            "승강장",
            "냉방",
            "난방",
        )
        if x in text
    ]
    specific = [v for v in facilities if v not in ("승강장", "냉방", "난방")]
    if specific:
        facilities = specific
    symptoms = [
        k
        for k, pattern in {
            "고장": r"고장|사용불가|작동.{0,8}않|문.{0,8}(이상|닫히|열리)",
            "냉난방": r"냉방|난방|덥|춥|온도",
            "파손": r"파손|깨졌|부서",
            "안내": r"안내|표지|복구.{0,8}(일정|예정)|우회",
        }.items()
        if re.search(pattern, text)
    ]
    non_stations = {
        "지역",
        "구역",
        "권역",
        "영역",
        "전역",
        "방역",
        "용역",
        "무역",
        "번역",
        "통역",
    }
    stations = [
        s
        for s in dict.fromkeys(
            [*entities.get("stations", []), *re.findall(r"[가-힣A-Za-z0-9]+역", text)]
        )
        if s not in non_stations
    ]
    jurisdictions = (
        {catalog.get("jurisdictions", {}).get(s) for s in stations} - {None}
        if catalog
        else set()
    )
    return {
        "stations": stations,
        "facilities": facilities,
        "symptoms": symptoms,
        "jurisdiction": next(iter(jurisdictions))
        if len(jurisdictions) == 1
        else entities.get("jurisdiction"),
    }


# 역 이름이 달라도 같은 업무의 사례를 찾을 수 있도록 제목에서 구체적인 대상을 비교한다.
_SERVICE_TOPICS = (
    r"환승.{0,8}(?:통로|방향|표지)|안내표지|길찾기",
    r"승차 위치|승차 줄|승하차 안내|호차 (?:번호|표시|안내판)",
    r"승강장 변경|타는 곳 변경|승차홈 변경",
    r"엘리베이터|에스컬레이터|승강기|승강설비",
    r"냉난방|객실 난방|객실 냉방|객실 온도",
    r"발권기|자동발매기|무인발매기",
    r"환불|환급|반환 수수료|취소수수료",
    r"유실물|분실물|분실 신고",
    r"주차",
    r"방음벽",
    r"배수로|철도 부지 배수",
    r"가속|제동|급정거",
    r"좌석.{0,6}(?:테이블|등받이)|객실 테이블",
    r"충전 ?(?:콘센트|단자)|좌석.{0,5}(?:콘센트|전원)",
    r"(?:열차 내|객실) 화장실",
)
_TOPIC_PATTERNS = tuple(re.compile(pattern) for pattern in _SERVICE_TOPICS)


def service_topics(title):
    return {i for i, pattern in enumerate(_TOPIC_PATTERNS) if pattern.search(title)}


class SimilarityService:
    def __init__(self, storage, review, encoder=None):
        self.storage, self.review = storage, review
        self.model_id = os.getenv(
            "MINILM_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        )
        self._model = encoder
        self._lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._cache = None
        self._building = False
        self._error = None
        self.on_change = None

    def index_status(self):
        with self.storage.connect() as db:
            row = db.execute("""
                SELECT count(*) total,
                       count(*) FILTER (WHERE embedding IS NOT NULL AND embedding_model=?) ready,
                       count(*) FILTER (WHERE json_extract(payload,'$.labelSource')='human_approved') approved
                FROM similar_cases
            """, (self.model_id,)).fetchone()
        cache = self._cache
        return dict(row) | {"building": self._building, "error": self._error,
                            "vectors": len(cache[2]) if cache else 0}

    def prepare(self, rebuild=False):
        # SQLite holds durable vectors. Publish a complete in-memory snapshot atomically.
        with self._build_lock:
            self._building = True
            self._error = None
            try:
                if rebuild:
                    self._cache = None
                    with self.storage.connect(write=True) as db:
                        db.execute("UPDATE similar_cases SET embedding=NULL, embedding_model=NULL")
                return self._build()
            except Exception as exc:
                self._error = type(exc).__name__
                raise
            finally:
                self._building = False

    def _build(self):
        with self.storage.connect() as db:
            keys = tuple(db.execute("""
                SELECT voc_id, json_extract(payload,'$.fingerprint')
                FROM similar_cases ORDER BY voc_id
            """).fetchall())
        if self._cache and self._cache[0] == keys:
            return self._cache
        index, owners = None, []
        for start in range(0, len(keys), 128):
            ids = [row[0] for row in keys[start:start + 128]]
            with self.storage.connect() as db:
                rows = db.execute("""
                    SELECT * FROM similar_cases WHERE voc_id IN (SELECT value FROM json_each(?))
                """, (dumps(ids),)).fetchall()
            batch = [(row, json.loads(row["payload"])) for row in rows]
            texts = [
                case["record"]["title"] + "\n" + case["record"]["question"]
                for row, case in batch
                if not row["embedding"] or row["embedding_model"] != self.model_id
            ]
            encoded = iter(self._encode_batch(texts)) if texts else iter(())
            updates = []
            for row, case in batch:
                if row["embedding"] and row["embedding_model"] == self.model_id:
                    vectors = np.load(io.BytesIO(row["embedding"]), allow_pickle=False)
                else:
                    vectors = next(encoded)
                    buffer = io.BytesIO()
                    np.save(buffer, vectors, allow_pickle=False)
                    updates.append((buffer.getvalue(), self.model_id, row["voc_id"], row["payload"]))
                if index is None:
                    index = faiss.IndexFlatIP(vectors.shape[1])
                index.add(vectors)
                owners.extend([(case["id"], case["fingerprint"])] * len(vectors))
            if updates:
                with self.storage.connect(write=True) as db:
                    db.executemany("""
                        UPDATE similar_cases SET embedding=?, embedding_model=?
                        WHERE voc_id=? AND payload=?
                    """, updates)
        self._cache = (keys, index, owners)
        return self._cache

    def _encode(self, text):
        return self._encode_batch([text])[0]

    def _encode_batch(self, texts):
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_id, device=os.getenv("MINILM_DEVICE", "cpu"))
            tokenizer = getattr(self._model, "tokenizer", None)
            chunks, ends = [], []
            for text in texts:
                if tokenizer is None:
                    chunks.append(text)
                else:
                    tokens = tokenizer.encode(text, add_special_tokens=False, verbose=False)
                    chunks.extend(
                        tokenizer.decode(tokens[i : i + 110])
                        for i in range(0, max(1, len(tokens)), 90)
                    )
                ends.append(len(chunks))
            vectors = np.asarray(
                self._model.encode(chunks, normalize_embeddings=True), dtype=np.float32
            )
            return np.split(vectors, ends[:-1])

    @staticmethod
    def _upsert(db, case, reference=False):
        old = db.execute(
            "SELECT payload FROM similar_cases WHERE voc_id=?", (case["id"],)
        ).fetchone()
        previous = json.loads(old[0]) if old else None
        if reference and previous and previous["labelSource"] == "human_approved":
            return
        if previous and previous["fingerprint"] == case["fingerprint"]:
            db.execute(
                "UPDATE similar_cases SET payload=? WHERE voc_id=?",
                (dumps(case), case["id"]),
            )
        else:
            db.execute(
                "INSERT INTO similar_cases VALUES (?,?,NULL,NULL) ON CONFLICT(voc_id) DO UPDATE SET payload=excluded.payload,embedding=NULL,embedding_model=NULL",
                (case["id"], dumps(case)),
            )

    def upsert(self, case):
        case["fingerprint"] = fingerprint(case["record"])
        with self.storage.connect(write=True) as db:
            self._upsert(db, case)

    def seed(self, parsed, checkpoint=None):
        states = self.review.reference_states()
        with self.storage.connect() as db:
            exclusions = {r[0] for r in db.execute("SELECT voc_id FROM reference_exclusions")}
        count, unmapped, provisional = 0, 0, 0
        pending = []
        for item in parsed["records"]:
            if item["id"] in states or item["id"] in exclusions:
                continue
            record = item["record"]
            department = map_department(
                record.get("deptPath", ""), self.storage.catalog, allow_beta=True
            )
            mapping_source = (
                "catalog"
                if map_department(record.get("deptPath", ""), self.storage.catalog)
                else "beta_alias"
            )
            if not department:
                path = record.get("deptPath", "").strip()
                if path != "공단 이관" and not path.endswith("(확인 필요)"):
                    unmapped += 1
                    continue
                department = path
                mapping_source = "reference_only"
            provisional += mapping_source == "beta_alias"
            case = {
                "id": item["id"],
                "record": record,
                "department": department,
                "labelSource": "dummy_excel",
                "mappingSource": mapping_source,
            }
            pending.append(case)
            count += 1
        width = reference_batch_size(32)
        for start in range(0, len(pending), width):
            group = pending[start:start+width]
            masked = mask_reference_records([case["record"] for case in group])
            for case, record in zip(group, masked, strict=True):
                case["record"] = record
                case["entities"] = comparison_facts(record, catalog=self.storage.catalog)
                case["fingerprint"] = fingerprint(record)
        with self.storage.connect(write=True) as db:
            for case in pending:
                self._upsert(db, case, reference=True)
            if checkpoint:
                checkpoint(db, count, unmapped)
        if pending and self.on_change and not checkpoint:
            self.on_change()

        return {
            "registered": count,
            "unmapped": unmapped,
            "provisionalMappings": provisional,
            "errors": parsed["errors"],
        }

    def sync(self):
        with self._sync_lock:
            self._sync_outbox()

    def reset_inbox(self):
        with self._sync_lock:
            self.review.reset_inbox()
            if self.on_change:
                self.on_change()

    def _sync_outbox(self):
        with self.storage.connect(review=True) as db:
            pending = [dict(r) for r in db.execute("SELECT * FROM outbox")]
        for event in pending:
            value = self.review.state(event["voc_id"])
            if value["status"] in ("approved", "sent") and value["snapshot"]:
                snapshot = value["snapshot"]
                analysis = self.storage.analysis(snapshot["analysisId"])
                self.upsert(
                    {
                        "id": value["id"],
                        "record": snapshot["record"],
                        "department": snapshot["classification"]["dept"],
                        "labelSource": "human_approved",
                        "approvalRevision": snapshot["approvalRevision"],
                        "entities": comparison_facts(
                            snapshot["record"],
                            analysis["entities"],
                            self.storage.catalog,
                        ),
                    }
                )
            elif value["approvalRevision"] > 0:
                with self.storage.connect() as db:
                    db.execute(
                        "DELETE FROM similar_cases WHERE voc_id=?", (value["id"],)
                    )
            with self.storage.connect(review=True) as db:
                db.execute(
                    "DELETE FROM outbox WHERE voc_id=? AND version=?",
                    (event["voc_id"], event["version"]),
                )

        if pending and self.on_change:
            self.on_change()

    @staticmethod
    def _eligible_label(case, states):
        state = states.get(case["id"])
        if case["labelSource"] == "dummy_excel":
            return state is None
        return (
            case["labelSource"] == "human_approved"
            and state is not None
            and state["status"] in ("approved", "sent")
            and case.get("approvalRevision") == state["approvalRevision"]
        )

    def historical_cases(self, voc_id, record):
        self.sync()
        current_fingerprint = fingerprint(mask_reference_records([record])[0])
        states = self.review.reference_states()
        with self.storage.connect() as db:
            rows = [
                (r["payload"], json.loads(r["payload"]))
                for r in db.execute("SELECT payload FROM similar_cases")
            ]
        eligible = []
        seen = {current_fingerprint}
        # 승인 라벨을 우선한다. 취소된 ID는 더미 라벨로 복구하지 않는다.
        rows.sort(key=lambda pair: pair[1]["labelSource"] != "human_approved")
        for payload, case in rows:
            if (
                case["id"] == voc_id
                or case["record"]["receivedAt"] >= record["receivedAt"]
                or case["fingerprint"] in seen
                or not self._eligible_label(case, states)
            ):
                continue
            if case["labelSource"] == "human_approved":
                case["department"] = states[case["id"]]["department"]
            seen.add(case["fingerprint"])
            eligible.append((payload, case))
        return eligible

    def find_similar_cases(self, voc_id, record, entities, limit=20, threshold=0.55):
        facts = comparison_facts(record, entities, self.storage.catalog)
        eligible = self.historical_cases(voc_id, record)
        query_topics = service_topics(record["title"])
        topic_matches = {
            case["id"] for _, case in eligible
            if query_topics and query_topics.intersection(service_topics(case["record"]["title"]))
        }
        available_count = len(eligible)
        if not eligible:
            return {
                "status": "ready",
                "comparableCount": 0,
                "departmentCounts": {},
                "sourceCounts": {},
                "items": [],
                "candidates": [],
                "model": self.model_id,
                "threshold": threshold,
                "limit": limit,
                "availablePastCases": available_count,
                "examinedCases": 0,
                "prefiltered": False,
                "poolLimited": False,
            }
        query = self._encode(record["title"] + "\n" + record["question"])
        _, index, owners = self.prepare()
        scores = {}
        if index is not None:
            # Preserve the best cosine across all chunk pairs for each case.
            cutoff = np.nextafter(np.float32(threshold), np.float32(-np.inf)).item()
            for chunk in query:
                _, distances, positions = index.range_search(chunk[None, :], cutoff)
                for pos, distance in zip(positions, distances):
                    key = owners[pos]
                    scores[key] = max(scores.get(key, -np.inf), float(distance))
        ranked = []
        for _, case in eligible:
            score = scores.get((case["id"], case["fingerprint"]))
            if score is None or score < threshold:
                continue
            candidate_facts = case["entities"]
            reasons = [] if case["id"] in topic_matches else comparison_reasons(facts, candidate_facts)
            if case.get("mappingSource") == "reference_only":
                reasons = [*reasons, f"확정 내부 배정 없음 · {case['department']}"]
            ranked.append(
                (
                    case,
                    {
                        "id": case["id"],
                        "title": case["record"]["title"],
                        "department": case["department"],
                        "labelSource": case["labelSource"],
                        "score": round(score, 4),
                        "comparable": not reasons,
                        "exclusionReasons": reasons,
                    },
                )
            )
        # 최초 임베딩 생성은 오래 걸릴 수 있다. 검색 도중 취소된 승인은 반환 직전에도 제외한다.
        current_states = self.review.reference_states()
        eligible_ranked = [
            candidate
            for case, candidate in ranked
            if self._eligible_label(case, current_states)
        ]
        eligible_ranked.sort(key=lambda c: (c["id"] not in topic_matches, -c["score"]))
        candidates = eligible_ranked[:limit]
        items = [c for c in candidates if c["comparable"]]
        departments, sources = {}, {}
        for item in items:
            departments[item["department"]] = departments.get(item["department"], 0) + 1
            sources[item["labelSource"]] = sources.get(item["labelSource"], 0) + 1
        return {
            "status": "ready",
            "comparableCount": len(items),
            "departmentCounts": departments,
            "sourceCounts": sources,
            "items": items,
            "candidates": candidates,
            "model": self.model_id,
            "threshold": threshold,
            "limit": limit,
            "availablePastCases": available_count,
            "examinedCases": len(eligible),
            "prefiltered": False,
            "poolLimited": False,
        }
