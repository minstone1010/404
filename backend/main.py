"""실행: python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"""

from __future__ import annotations

import hmac
import json
import logging
import os
import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .analysis import (
    QwenAnalyzer,
    QwenUnavailable,
    analyze_complaint,
    compare_department_with_cases,
    search_similar_cases,
)
from .excel import read_voc_workbook
from .masking import MaskingUnavailable, masking_mode, masking_status
from .monthly_report import MONTH_PATTERN, get_monthly_report
from .reference_import import ReferenceImport
from .review.service import ReviewService
from .similarity import SimilarityService
from .stats import get_stats, seasonal_stats
from .storage import ROOT, Conflict, Storage


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalyzeRequest(RequestModel):
    receiptNos: list[str] = Field(default_factory=list)
    limit: int | None = Field(default=None, ge=1, le=12500)
    withSimilarity: bool = False
    skipAnalyzed: bool = False


class ReviewPatch(RequestModel):
    expectedReviewVersion: int = Field(ge=1)
    classification: dict[str, str] = Field(default_factory=dict)
    confirmations: list[str] = Field(default_factory=list)
    comment: str = ""


class VersionItem(RequestModel):
    id: str
    expectedReviewVersion: int = Field(ge=1)


class ApprovalRequest(RequestModel):
    items: list[VersionItem] = Field(min_length=1)


class TransitionRequest(RequestModel):
    expectedReviewVersion: int = Field(ge=1)
    reason: str = Field(min_length=1)


class AdoptRequest(RequestModel):
    expectedReviewVersion: int = Field(ge=1)
    analysisId: str


class DeliveryItem(RequestModel):
    id: str
    approvalRevision: int = Field(ge=1)


class MailRequest(RequestModel):
    requestKey: str = Field(min_length=8, max_length=100)
    dept: str
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1)
    items: list[DeliveryItem] = Field(min_length=1)


class ResolveDelivery(RequestModel):
    status: str
    reason: str = Field(min_length=1)


def reviewer(x_review_token: Annotated[str | None, Header()] = None):
    token = os.getenv("VOC_REVIEW_TOKEN")
    if token and not hmac.compare_digest(x_review_token or "", token):
        from fastapi import HTTPException

        raise HTTPException(401, "검토자 토큰을 확인하세요.")
    return "configured-reviewer" if token else "local-reviewer"


def require_mail_enabled():
    if os.getenv("VOC_ENABLE_MAIL") != "1":
        from fastapi import HTTPException

        raise HTTPException(404, "이 베타에서는 메일 기능을 사용하지 않습니다.")


def create_app(directory: str | Path | None = None, analyzer=None, encoder=None):
    storage = Storage(directory or os.getenv("VOC_DATA_DIR", str(ROOT / "var")))
    review = ReviewService(storage)
    similarity = SimilarityService(storage, review, encoder)
    qwen = analyzer or QwenAnalyzer()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voc-analysis")
    concurrency = max(
        1,
        min(
            16,
            int(
                os.getenv(
                    "VOC_ANALYSIS_CONCURRENCY",
                    "4" if os.getenv("QWEN_BASE_URL") else "1",
                )
            ),
        ),
    )
    stops, task_lock = {}, threading.Lock()

    index_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voc-index")

    def build_index(rebuild=False):
        try:
            similarity.prepare(rebuild)
        except Exception:
            logging.getLogger(__name__).exception("참고 자료 벡터 생성 실패")

    similarity.on_change = lambda: index_worker.submit(build_index)

    imports = ReferenceImport(similarity)

    def flush_index():
        try:
            similarity.sync()
        except Exception:
            # 승인 트랜잭션은 이미 완료됐다. durable outbox는 다음 검색·재시작 때 다시 처리한다.
            logging.getLogger(__name__).exception("유사 사례 인덱스 갱신 대기")

    @asynccontextmanager
    async def lifespan(app):
        for batch in storage.batches():
            if batch["status"] in ("queued", "running"):
                storage.update_batch(batch["id"], status="interrupted")
        # 프로세스 종료 도중 SMTP 결과가 유실되었을 수 있으므로 자동 재발송하지 않는다.
        with storage.connect(review=True) as db:
            db.execute("UPDATE deliveries SET status='unknown' WHERE status='sending'")
        flush_index()
        similarity.on_change()
        yield
        with task_lock:
            for event in stops.values():
                event.set()
        executor.shutdown(wait=True)
        imports.close()
        index_worker.shutdown(wait=True)

    app = FastAPI(title="KORAIL VOC 2안 베타", lifespan=lifespan)
    app.state.storage, app.state.review, app.state.similarity = (
        storage,
        review,
        similarity,
    )

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(MaskingUnavailable)
    async def masking_handler(request, exc):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def validation_handler(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(KeyError)
    async def missing_handler(request, exc):
        return JSONResponse(
            status_code=404, content={"detail": "대상을 찾지 못했습니다."}
        )

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "maskingMode": masking_mode(),
            "model": qwen.model_id,
            "promptVersion": getattr(qwen, "prompt_version", "external-or-test"),
            "inferenceEngine": "vllm" if os.getenv("QWEN_BASE_URL") else "transformers",
            "analysisConcurrency": concurrency,
            "catalogHash": storage.catalog_hash,
            "authentication": "token"
            if os.getenv("VOC_REVIEW_TOKEN")
            else ("public-demo" if os.getenv("VOC_PUBLIC_DEMO") == "1" else "local-only"),
            "mailEnabled": os.getenv("VOC_ENABLE_MAIL") == "1",
        }

    @app.get("/api/catalog")
    def catalog():
        return dict(storage.catalog, hash=storage.catalog_hash)

    @app.get("/api/batches", dependencies=[Depends(reviewer)])
    def batches():
        analyzed = storage.analyzed_ids()
        return [
            dict(
                b,
                analyzedCount=len(set(b["ids"]) & analyzed),
                pendingCount=len(set(b["ids"]) - analyzed),
            )
            for b in storage.batches()
        ]

    @app.get("/api/intake/summary", dependencies=[Depends(reviewer)])
    def intake_summary():
        return dict(
            storage.intake_summary(), approvedCount=len(review.active_snapshots())
        )

    @app.get("/api/batches/{batch_id}/records", dependencies=[Depends(reviewer)])
    def batch_records(
        batch_id: str,
        page: int = Query(1, ge=1),
        pageSize: int = Query(50, ge=1, le=200),
    ):
        return storage.batch_records(batch_id, page, pageSize)

    @app.post("/api/batches", dependencies=[Depends(reviewer)])
    async def create_batch(
        file: UploadFile = File(),
        receiptNos: str = Form(""),
        useExcelReference: bool = Form(False),
    ):
        if not (file.filename or "").lower().endswith(".xlsx"):
            raise ValueError(".xlsx 파일만 등록할 수 있습니다.")
        data = await file.read(30 * 1024 * 1024 + 1)
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("파일은 30MB 이하여야 합니다.")
        wanted = [v.strip() for v in receiptNos.split(",") if v.strip()] or None
        parsed = await run_in_threadpool(
            read_voc_workbook,
            data,
            storage.catalog,
            None if useExcelReference else wanted,
        )
        reference = (
            await run_in_threadpool(similarity.seed, parsed)
            if useExcelReference
            else None
        )
        if useExcelReference and wanted:
            records = [r for r in parsed["records"] if r["id"] in wanted]
            missing = [
                {"id": i, "code": "ID_NOT_FOUND"}
                for i in wanted
                if i not in {r["id"] for r in records}
            ]
            parsed = dict(parsed, records=records, errors=parsed["errors"] + missing)
        with task_lock:
            batch = storage.register(data, Path(file.filename).name, parsed)
            if reference is not None:
                batch = storage.update_batch(batch["id"], reference=reference)
            return batch

    @app.get("/api/batches/{batch_id}/progress", dependencies=[Depends(reviewer)])
    def progress(batch_id: str):
        batch = storage.batch(batch_id)
        total = len(batch["targets"])
        return dict(
            batch,
            percent=round(100 * (batch["done"] + batch["failed"]) / total)
            if total
            else 0,
        )

    def run_analysis(batch_id, targets, with_similarity, stop, completed=0):
        storage.update_batch(batch_id, status="running", concurrency=concurrency)
        done, failed, errors = completed, 0, []
        # 엑셀 캐시를 먼저 데워 첫 동시 요청들이 같은 파일을 중복 파싱하지 않게 한다.
        try:
            if targets and not stop.is_set():
                storage.original(targets[0])
            remaining = iter(targets)
            with ThreadPoolExecutor(
                max_workers=concurrency, thread_name_prefix="voc-inference"
            ) as workers:
                pending = {}

                def fill():
                    while not stop.is_set() and len(pending) < concurrency:
                        voc_id = next(remaining, None)
                        if voc_id is None:
                            break
                        future = workers.submit(
                            analyze_complaint,
                            storage,
                            qwen,
                            similarity,
                            voc_id,
                            with_similarity,
                        )
                        pending[future] = voc_id

                fill()
                while pending:
                    finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in finished:
                        voc_id = pending.pop(future)
                        try:
                            review.ensure(future.result())
                            done += 1
                        except Exception as exc:
                            failed += 1
                            errors.append(
                                {
                                    "id": voc_id,
                                    "error": str(exc)[:300],
                                    "type": type(exc).__name__,
                                }
                            )
                            if isinstance(exc, QwenUnavailable):
                                stop.set()
                    storage.update_batch(
                        batch_id, done=done, failed=failed, analysisErrors=errors
                    )
                    fill()
        except Exception as exc:
            stop.set()
            errors.append({"error": str(exc)[:300], "type": type(exc).__name__})
        finally:
            storage.update_batch(
                batch_id,
                done=done,
                failed=failed,
                analysisErrors=errors,
                status="interrupted"
                if stop.is_set()
                else "completed"
                if not failed
                else "completed_with_errors",
            )
            with task_lock:
                stops.pop(batch_id, None)

    @app.post("/api/batches/{batch_id}/analyze", dependencies=[Depends(reviewer)])
    def analyze(batch_id: str, body: AnalyzeRequest):
        batch = storage.batch(batch_id)
        targets = body.receiptNos or batch["ids"][: body.limit]
        if hasattr(qwen, "ensure_ready"):
            try:
                qwen.ensure_ready()
            except QwenUnavailable as exc:
                raise HTTPException(503, str(exc)) from exc
        stop = threading.Event()
        with task_lock:
            targets = list(dict.fromkeys(targets))
            prior = storage.analyzed_ids() if body.skipAnalyzed else set()
            remaining = [key for key in targets if key not in prior]
            completed = len(targets) - len(remaining)
            claimed = storage.claim_batch(batch_id, targets)
            if completed:
                claimed = storage.update_batch(batch_id, done=completed)
            stops[batch_id] = stop
            executor.submit(run_analysis, batch_id, remaining, body.withSimilarity, stop, completed)
        return claimed

    @app.post("/api/batches/{batch_id}/stop", dependencies=[Depends(reviewer)])
    def stop_analysis(batch_id: str):
        batch = storage.batch(batch_id)
        with task_lock:
            event = stops.get(batch_id)
            if event:
                event.set()
                return storage.update_batch(batch_id, stopRequested=True)
        return batch

    @app.get("/api/reference-cases/status", dependencies=[Depends(reviewer)])
    def reference_status():
        return similarity.index_status() | {"job": imports.status(), "masking": masking_status()}

    @app.post("/api/reference-cases/control/{action}", dependencies=[Depends(reviewer)])
    def reference_control(action: Literal["pause", "resume", "cancel"]):
        return imports.control(action)

    @app.post("/api/reference-cases/rebuild", dependencies=[Depends(reviewer)], status_code=202)
    def rebuild_reference():
        if imports.active:
            raise Conflict("과거 민원 등록 중에는 재구축할 수 없습니다.")
        index_worker.submit(build_index, True)
        return {"queued": True}

    @app.post("/api/reference-cases", dependencies=[Depends(reviewer)], status_code=202)
    async def seed_cases(file: UploadFile = File()):
        data = await file.read(30 * 1024 * 1024 + 1)
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("파일은 30MB 이하여야 합니다.")
        return await run_in_threadpool(imports.submit, data)

    @app.post("/api/review/reset", dependencies=[Depends(reviewer)])
    def reset_inbox():
        with task_lock:
            if stops:
                raise Conflict("분석이 진행 중입니다. 분석을 마치거나 중단한 뒤 초기화해 주세요.")
            similarity.reset_inbox()
            uploads = storage.directory / "uploads"
            if uploads.exists():
                shutil.rmtree(uploads)
        return {"status": "reset"}

    @app.get("/api/review/inbox", dependencies=[Depends(reviewer)])
    def inbox(
        page: int = Query(1, ge=1),
        pageSize: int = Query(50, ge=1, le=200),
        status: str = "all",
        dept: str = "",
        query: str = "",
    ):
        return dict(
            review.inbox(page, pageSize, status, dept, query),
            analysisRunning=any(
                b["status"] in ("queued", "running") for b in storage.batches()
            ),
        )

    @app.get("/api/review/complaints", dependencies=[Depends(reviewer)])
    def complaints(
        status: str | None = None,
        dept: str | None = None,
        page: int = Query(1, ge=1),
        pageSize: int = Query(50, ge=1, le=200),
    ):
        values = review.list()
        counts = {
            s: sum(v["status"] == s for v in values)
            for s in ("review", "hold", "approved", "sent")
        }
        values = [
            v
            for v in values
            if (not status or v["status"] == status)
            and (not dept or v["classification"]["dept"] == dept)
        ]
        return {
            "items": values[(page - 1) * pageSize : page * pageSize],
            "total": len(values),
            "counts": counts,
        }

    @app.get("/api/review/complaints/{voc_id}", dependencies=[Depends(reviewer)])
    def get_complaint(voc_id: str):
        return review.get(voc_id)

    @app.get(
        "/api/review/complaints/{voc_id}/original", dependencies=[Depends(reviewer)]
    )
    def original(voc_id: str):
        record = storage.original(voc_id)
        return {
            "question": [{"text": record["question"]}],
            "answer": [{"text": record["answer"]}],
            "handler": record["handler"],
        }

    @app.patch("/api/review/complaints/{voc_id}")
    def patch(voc_id: str, body: ReviewPatch, actor=Depends(reviewer)):
        return review.save(
            voc_id,
            body.expectedReviewVersion,
            body.classification,
            body.confirmations,
            body.comment,
            actor,
        )

    @app.post("/api/review/approve")
    def approve(
        body: ApprovalRequest,
        background_tasks: BackgroundTasks,
        actor=Depends(reviewer),
    ):
        result = review.approve([v.model_dump() for v in body.items], actor)
        background_tasks.add_task(flush_index)
        return result

    @app.post("/api/review/complaints/{voc_id}/hold")
    def hold(
        voc_id: str,
        body: TransitionRequest,
        background_tasks: BackgroundTasks,
        actor=Depends(reviewer),
    ):
        result = review.transition(
            voc_id, body.expectedReviewVersion, "hold", body.reason, actor
        )
        background_tasks.add_task(flush_index)
        return result

    @app.post("/api/review/complaints/{voc_id}/reopen")
    def reopen(
        voc_id: str,
        body: TransitionRequest,
        background_tasks: BackgroundTasks,
        actor=Depends(reviewer),
    ):
        result = review.transition(
            voc_id, body.expectedReviewVersion, "reopen", body.reason, actor
        )
        background_tasks.add_task(flush_index)
        return result

    @app.post("/api/review/complaints/{voc_id}/adopt")
    def adopt(voc_id: str, body: AdoptRequest, actor=Depends(reviewer)):
        return review.adopt(voc_id, body.expectedReviewVersion, body.analysisId, actor)

    @app.post("/api/review/similarity/sync", dependencies=[Depends(reviewer)])
    def sync():
        similarity.sync()
        return {"status": "synced"}

    @app.get(
        "/api/review/complaints/{voc_id}/similar", dependencies=[Depends(reviewer)]
    )
    def similar(voc_id: str):
        value = review.get(voc_id)
        return similarity.find_similar_cases(
            voc_id, storage.original(voc_id), value["entities"]
        )

    @app.get(
        "/api/review/complaints/{voc_id}/recommendation",
        dependencies=[Depends(reviewer)],
    )
    def current_recommendation(voc_id: str):
        value = review.get(voc_id)
        cases = search_similar_cases(
            similarity,
            voc_id,
            storage.original(voc_id),
            value["entities"],
        )
        recommendation = compare_department_with_cases(
            value.get("recommendation", {}), cases, storage.catalog
        )
        return {"recommendation": recommendation, "similarCases": cases}

    @app.get("/api/review/departments", dependencies=[Depends(reviewer)])
    def departments(summary: bool = False):
        directory = (
            json.loads(os.getenv("VOC_DEPT_EMAILS", "{}"))
            if os.getenv("VOC_ENABLE_MAIL") == "1"
            else {}
        )
        return review.departments(directory, summary=summary)

    @app.get("/api/review/departments/{dept}/records", dependencies=[Depends(reviewer)])
    def department_records(
        dept: str,
        page: int | None = Query(None, ge=1),
        pageSize: int = Query(50, ge=1, le=200),
    ):
        return review.department_records(dept, page, pageSize)

    @app.post("/api/review/mail/send", dependencies=[Depends(require_mail_enabled)])
    async def send(
        metadata: str = Form(), attachment: UploadFile = File(), actor=Depends(reviewer)
    ):
        body = MailRequest.model_validate_json(metadata)
        data = await attachment.read(30 * 1024 * 1024 + 1)
        return await run_in_threadpool(review.send, body.model_dump(), data, actor)

    @app.get("/api/review/history", dependencies=[Depends(reviewer)])
    def history():
        return review.history()

    @app.get("/api/review/deliveries", dependencies=[Depends(reviewer)])
    def deliveries():
        return review.deliveries()

    @app.post(
        "/api/review/deliveries/{delivery_id}/resolve",
        dependencies=[Depends(require_mail_enabled)],
    )
    def resolve_delivery(
        delivery_id: str, body: ResolveDelivery, actor=Depends(reviewer)
    ):
        return review.resolve_delivery(delivery_id, body.status, body.reason, actor)

    @app.get("/api/stats/seasonal", dependencies=[Depends(reviewer)])
    def seasonal():
        return seasonal_stats(storage)

    @app.get("/api/stats/monthly-report", dependencies=[Depends(reviewer)])
    def monthly_report(
        month: Annotated[str, Query(pattern=MONTH_PATTERN)],
        compare: Annotated[str | None, Query(pattern=MONTH_PATTERN)] = None,
        source: Literal["registered", "preview"] = "registered",
    ):
        return get_monthly_report(storage, review, month, compare, source)

    @app.post("/api/stats/monthly-report/draft", dependencies=[Depends(reviewer)])
    def monthly_report_draft(
        month: Annotated[str, Query(pattern=MONTH_PATTERN)],
        compare: Annotated[str | None, Query(pattern=MONTH_PATTERN)] = None,
        source: Literal["registered", "preview"] = "registered",
    ):
        report = get_monthly_report(storage, review, month, compare, source)
        if not report["current"]["received"]:
            raise HTTPException(422, "선택한 기준 월에 접수 자료가 없습니다.")
        try:
            draft = qwen.draft_monthly_report(report)
        except QwenUnavailable as exc:
            raise HTTPException(503, "Qwen3에 연결하지 못했습니다. 잠시 후 다시 시도하세요.") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Qwen3 초안을 검증하지 못했습니다. 다시 시도하거나 직접 작성하세요.") from exc
        return {"report": report, "draft": draft}

    @app.get("/api/stats", dependencies=[Depends(reviewer)])
    def stats(
        start: str | None = None,
        end: str | None = None,
        scope: str = Query("approved", pattern="^(approved|sent)$"),
    ):
        return get_stats(storage, review, start, end, scope)

    return app


app = create_app()
