"""로컬 BERT 마스킹 모델과 기존 VOC 레코드의 연결 지점."""

from __future__ import annotations

import os
import re
import threading

_engine = None
_engine_lock = threading.RLock()


class MaskingUnavailable(RuntimeError):
    pass


def masking_mode() -> str:
    mode = os.getenv("VOC_MASKING_MODE", "local").strip().lower()
    if mode not in {"local", "rules"}:
        raise MaskingUnavailable("VOC_MASKING_MODE는 local 또는 rules여야 합니다.")
    return mode


def _load_engine():
    # 지연 로딩으로 서버 시작 시 모델을 중복 적재하지 않는다.
    import torch

    from masking.이름개선_20261026.runtime_names import NameImproved

    device = os.getenv("VOC_MASKING_DEVICE") or (
        "cuda" if torch.cuda.is_available() else "cpu"
    )
    return NameImproved(device=device)


def _mask_rules(text: str) -> str:
    text = re.sub(
        r"(?<!\d)01[016789][\s.\-]*\d{3,4}[\s.\-]*\d{4}(?!\d)", "[연락처]", text
    )
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[이메일]", text)
    return re.sub(r"(?<!\d)\d{2,4}-\d{2,6}-\d{4,8}(?!\d)", "[번호]", text)


def mask_text(text: str) -> str:
    """모델 탐지 후 기존 연락처·번호 규칙도 적용한다. 실패 시 원문을 반환하지 않는다."""
    global _engine
    mode = masking_mode()
    if not text or mode == "rules":
        return _mask_rules(text)
    # 원본 엔진은 최근 토큰 확률을 보관하므로 초기화와 추론을 모두 직렬화한다.
    with _engine_lock:
        try:
            if _engine is None:
                _engine = _load_engine()
            from masking.engine import mask_text as replace_spans

            masked = replace_spans(text, _engine.detect(text))
        except Exception:
            raise MaskingUnavailable(
                "로컬 마스킹 모델을 실행할 수 없습니다. "
                "모델 의존성과 masking/setup_weights.py --check-only 결과를 확인하세요."
            ) from None
    return _mask_rules(masked)


def mask_record(record: dict) -> dict:
    result = dict(record)
    handler = record.get("handler", "")
    for key in ("title", "question", "answer"):
        text = result.get(key, "")
        if handler:
            text = text.replace(handler, "[처리자]")
        result[key] = mask_text(text)
    if result.get("answer"):
        result["answer"] = re.sub(
            r"한국철도공사[^\n]*?(?:에게|연락주시면)",
            "한국철도공사 [담당부서] [담당자] [연락처]에게",
            result["answer"],
        )
    result["handler"] = "[처리자]" if handler else ""
    return result
