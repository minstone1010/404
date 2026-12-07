"""7개 분류의 근거 누락 회귀 및 명시적으로 실행하는 실제 Qwen 품질 점검."""

import json
import os
from pathlib import Path

import pytest
from test_voc_flow import FakeQwen, record_for, register
from test_voc_flow import services as services

from backend.analysis import (
    PROMPT_VERSION,
    QwenAnalyzer,
    QwenUnavailable,
    analyze_complaint,
    build_qwen_prompt,
    canonical_choice,
    source_spans,
    validate_result,
    verified_evidence,
)


def test_prompt_contract_separates_seven_fields_from_department_candidates(services):
    storage, _, _ = services
    prompt = build_qwen_prompt(storage.catalog)
    schema = json.loads(prompt.split("[반환 형식: 두 객체의 7개 키를 모두 유지]\n")[1])
    expected = set(storage.catalog["order"]) - {"dept"}
    assert set(schema["classification"]) == set(schema["evidenceIds"]) == expected
    assert len(expected) == 7
    assert {"department", "evidenceId", "reason"} == set(schema["departmentCandidates"][0])
    for field in expected:
        assert storage.catalog["taxonomy"][field]["label"] in prompt
    assert "최종 판단은 담당자" in prompt


def test_format_normalization_preserves_original_quotes_without_inventing_evidence(
    services,
):
    storage, _, _ = services
    raw, _ = FakeQwen().call_qwen("", "", storage.catalog)
    raw["classification"].update(cause2="결제·환불", note="")
    raw["evidence"]["category"] = "엘리베이터 문이 닫히지 않습니다"
    raw["evidence"]["cause1"] = "존재하지 않는 근거"
    classification, _, issues = validate_result(
        raw, "시설 확인", "엘리베이터\n문이 닫히지 않습니다", storage.catalog
    )
    assert classification["cause2"] == "결제 · 환불"
    assert "category" not in issues
    assert issues["cause1"]["code"] == "INSUFFICIENT_EVIDENCE"
    assert "note" not in issues
    assert (
        canonical_choice(
            "시설물 고장", storage.catalog["taxonomy"]["cause1"]["options"]
        )
        == "시설물 고장"
    )


def test_missing_evidence_is_repaired_once_with_field_feedback(services):
    storage, review, similar = services
    register(storage)

    class JourneyOnlyFirst(FakeQwen):
        calls = 0

        def call_qwen(self, title, question, catalog, retry=False):
            self.calls += 1
            raw, _ = super().call_qwen(title, question, catalog, retry)
            if self.calls == 1:
                raw["evidence"] = {"journey": "엘리베이터"}
            else:
                assert set(retry["invalidFields"]) == {
                    "category",
                    "cause1",
                    "cause2",
                    "place1",
                    "place2",
                    "note",
                }
            return raw, json.dumps(raw, ensure_ascii=False)

    analyzer = JourneyOnlyFirst()
    result = analyze_complaint(storage, analyzer, similar, "0001")
    assert analyzer.calls == 2
    assert result["analysisChecks"]["selectedAttempt"] == 2
    assert result["analysisChecks"]["remainingClassificationIssues"] == 0
    assert len(result["evidence"]) == 7
    review.ensure(result)
    assert review.get("0001")["status"] == "review"
    assert review.active_snapshots() == []


def test_evidence_ids_resolve_only_to_real_source_spans(services):
    storage, _, _ = services
    title = "설비 문의"
    question = "엘리베이터 문이 닫히지 않습니다. 수리해 주세요."
    raw, _ = FakeQwen().call_qwen(title, question, storage.catalog)
    keys = storage.catalog["order"][:-1]
    raw["evidenceIds"] = dict.fromkeys(keys, "Q1")
    raw["evidenceIds"]["cause2"] = "Q999"
    # 번호가 잘못되면 기존 자유 인용으로 우회하지 않는다.
    raw["evidence"]["cause2"] = "엘리베이터"
    sources = source_spans(title, question)
    assert all(s in title + "\n" + question for s in sources.values())
    evidence = verified_evidence(raw, title + "\n" + question, keys, sources)
    assert evidence["category"] == "엘리베이터 문이 닫히지 않습니다."
    _, _, issues = validate_result(raw, title, question, storage.catalog)
    assert set(issues) == {"cause2"}
    assert "cause2" not in evidence


@pytest.mark.parametrize("broken_json", [False, True])
def test_failed_repair_keeps_better_candidate_and_does_not_hide_issues(
    services, broken_json
):
    storage, _, similar = services
    register(storage)

    class WorseRepair(FakeQwen):
        calls = 0

        def call_qwen(self, title, question, catalog, retry=False):
            self.calls += 1
            raw, _ = super().call_qwen(title, question, catalog, retry)
            if self.calls == 1:
                raw["evidence"]["category"] = "생성한 허위 구절"
            elif broken_json:
                raise ValueError("QWEN_INVALID_JSON")
            else:
                raw["classification"] = {}
            return raw, json.dumps(raw, ensure_ascii=False)

    analyzer = WorseRepair()
    result = analyze_complaint(storage, analyzer, similar, "0001")
    assert analyzer.calls == 2
    assert result["analysisChecks"]["selectedAttempt"] == 1
    assert result["analysisChecks"]["remainingClassificationIssues"] == 1
    assert result["fieldReviews"]["category"]["code"] == "INSUFFICIENT_EVIDENCE"
    assert "category" not in result["evidence"]
    assert result["classification"]["journey"] == "역 방문"


def test_ambiguous_required_values_stay_blank_without_forced_retry(services):
    storage, _, similar = services
    register(storage, [record_for("unknown", question="확인 부탁드립니다.")])

    class UnknownQwen(FakeQwen):
        calls = 0

        def call_qwen(self, title, question, catalog, retry=False):
            self.calls += 1
            keys = [k for k in catalog["order"] if k != "dept"]
            raw = {
                "summary": "문의 내용 확인 요청",
                "classification": dict.fromkeys(keys, ""),
                "evidence": dict.fromkeys(keys, ""),
                "entities": {},
            }
            return raw, json.dumps(raw, ensure_ascii=False)

    analyzer = UnknownQwen()
    result = analyze_complaint(storage, analyzer, similar, "unknown")
    assert analyzer.calls == 1
    assert result["analysisChecks"]["remainingClassificationIssues"] == 6
    assert "note" not in result["fieldReviews"]


CLEAR_CASES = [
    (
        "lift",
        "승강설비 이용 불가",
        "여객역인 서울역 대합실 엘리베이터 문이 닫히지 않아 이용할 수 없었습니다. 집에 돌아와 글을 남깁니다. 시설을 점검하고 수리해 주세요.",
        {
            "journey": "역 방문",
            "category": "물적",
            "cause1": "시설물",
            "cause2": "고장",
            "place1": "역",
            "place2": "여객",
            "note": "엘리베이터",
        },
    ),
    (
        "staff",
        "응대 태도 개선",
        "KTX 열차 안에서 열차팀장이 제 질문에 반말로 고함을 질렀습니다. 응대 태도를 개선해 주세요.",
        {
            "journey": "수송",
            "category": "인적",
            "cause1": "서비스",
            "cause2": "불친절",
            "place1": "기차",
            "place2": "KTX",
            "note": "열차팀장/여객전무",
        },
    ),
    (
        "policy",
        "환불 제도 개선",
        "코레일톡으로 승차권을 반환할 때 수수료를 부과하는 규정 자체를 바꿔 주세요. 앱 오류나 결제 실패는 없었습니다.",
        {
            "category": "제도적",
            "cause1": "승차권",
            "cause2": "결제 · 환불",
            "place1": "기타",
            "place2": "온라인",
            "note": "해당 없음",
        },
    ),
    (
        "vague",
        "문의",
        "확인 부탁드립니다.",
        {
            **dict.fromkeys(
                ["journey", "category", "cause1", "cause2", "place1", "place2"],
                "담당자 확인 필요",
            ),
            "note": "해당 없음",
        },
    ),
]


@pytest.mark.skipif(
    os.getenv("VOC_RUN_LIVE") != "1", reason="실제 Qwen 실행은 명시적으로 선택"
)
def test_real_qwen_recommendations_and_evidence(services):
    import torch

    storage, review, similar = services
    # 현재 사용 중인 모델과 함께 실행할 때 평가 프로세스의 메모리를 제한한다.
    if torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(0.44)
    analyzer = QwenAnalyzer()
    records = [
        dict(record_for(voc_id, question=question), title=title)
        for voc_id, title, question, _ in CLEAR_CASES
    ]
    register(storage, records)
    report = {
        "model": analyzer.model_id,
        "promptVersion": PROMPT_VERSION,
        "scope": "소수 예시의 분류·근거 점검. 운영 정확도 평가가 아님.",
        "clearCases": [],
        "comparisons": [],
    }
    for i, (voc_id, _, _, expected) in enumerate(CLEAR_CASES):
        torch.manual_seed(20261118 + i)
        result = analyze_complaint(storage, analyzer, similar, voc_id)
        review.ensure(result)
        report["clearCases"].append(
            {
                "id": voc_id,
                "classification": result["classification"],
                "expected": expected,
                "checks": result["analysisChecks"],
                "issues": result["fieldReviews"],
            }
        )
        print(json.dumps(report["clearCases"][-1], ensure_ascii=False), flush=True)
        assert {k: result["classification"][k] for k in expected} == expected, report[
            "clearCases"
        ][-1]
        assert review.get(voc_id)["status"] == "review"
        assert all(
            q
            in storage.original(voc_id)["title"]
            + "\n"
            + storage.original(voc_id)["question"]
            for q in result["evidence"].values()
        )
        if voc_id != "vague":
            assert result["analysisChecks"]["remainingClassificationIssues"] == 0
    comparison_file = os.getenv("VOC_QWEN_COMPARE_CASES")
    if comparison_file:
        cases = json.loads(Path(comparison_file).read_text())
        register(storage, [c["record"] for c in cases])
        for i, case in enumerate(cases):
            torch.manual_seed(100 + i)
            result = analyze_complaint(storage, analyzer, similar, case["id"])
            before = case["before"]
            before_issues = {
                k: v["code"]
                for k, v in before["fieldReviews"].items()
                if k in storage.catalog["order"][:-1]
            }
            after_issues = {
                k: v["code"]
                for k, v in result["fieldReviews"].items()
                if k in storage.catalog["order"][:-1]
            }
            report["comparisons"].append(
                {
                    "id": case["id"],
                    "before": before["classification"],
                    "after": result["classification"],
                    "beforeIssues": before_issues,
                    "afterIssues": after_issues,
                    "checks": result["analysisChecks"],
                }
            )
            print(json.dumps(report["comparisons"][-1], ensure_ascii=False), flush=True)
    assert review.active_snapshots() == []
    output = Path(__file__).resolve().parents[1] / "var" / "qwen-quality-result.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


def test_reanalysis_updates_only_untouched_drafts_and_preserves_human_decisions(
    services,
):
    storage, review, similar = services
    register(storage)
    first = analyze_complaint(storage, FakeQwen(), similar, "0001")
    review.ensure(first)
    second = analyze_complaint(storage, FakeQwen(), similar, "0001")
    review.ensure(second)
    assert review.get("0001")["analysisId"] == second["analysisId"]
    assert review.get("0001")["status"] == "review"
    third = analyze_complaint(storage, FakeQwen(), similar, "0001")
    review.ensure(third)
    assert review.get("0001")["analysisId"] == third["analysisId"]
    item = review.get("0001")
    review.save(
        "0001", item["reviewVersion"], {"dept": "건축"}, [], "담당자 수정", "tester"
    )
    fourth = analyze_complaint(storage, FakeQwen(), similar, "0001")
    review.ensure(fourth)
    preserved = review.get("0001")
    assert preserved["analysisId"] == third["analysisId"]
    assert preserved["latestAnalysisId"] == fourth["analysisId"]
    assert preserved["classification"]["dept"] == "건축"
    assert review.active_snapshots() == []


@pytest.mark.parametrize("valid_reference", [True, False])
def test_journey_pass_changes_only_the_grounded_journey(services, valid_reference):
    storage, _, similarity = services
    register(storage)
    original = analyze_complaint(storage, FakeQwen(), similarity, "0001")

    class SeparateJourney(FakeQwen):
        def classify_journey(self, sources, catalog):
            return {"journey": "수송", "evidenceId": "Q1" if valid_reference else "Q999"}

    revised = analyze_complaint(storage, SeparateJourney(), similarity, "0001")
    expected = dict(original["classification"])
    if valid_reference:
        expected["journey"] = "수송"
    assert revised["classification"] == expected
    assert revised["recommendation"] == original["recommendation"]
    assert revised["fieldReviews"] == original["fieldReviews"]
    assert revised["evidence"] == {
        **original["evidence"],
        "journey": storage.original("0001")["question"] if valid_reference else original["evidence"]["journey"],
    }
    assert revised["analysisChecks"]["journeyPass"] == (
        "applied" if valid_reference else "original_retained"
    )


@pytest.mark.parametrize("empty", [True, False])
def test_keywords_only_recover_empty_facility_and_symptom_results(services, empty):
    storage, _, similar = services
    register(storage)

    class KeywordAnalyzer(FakeQwen):
        calls = 0

        def call_qwen(self, title, question, catalog, retry=False):
            raw, _ = super().call_qwen(title, question, catalog, retry)
            if empty:
                raw["entities"]["facilities"] = []
                raw["entities"]["symptoms"] = []
            return raw, json.dumps(raw)

        def extract_keywords(self, sources, stations):
            self.calls += 1
            assert any("엘리베이터" in text for text in sources.values())
            return ["엘리베이터"]

    analyzer = KeywordAnalyzer()
    result = analyze_complaint(storage, analyzer, similar, "0001")
    assert analyzer.calls == int(empty)
    assert result["analysisChecks"]["keywordPass"] == ("recovered" if empty else "existing")
    assert "엘리베이터" in result["entities"]["keywords"]
    if empty:
        assert result["entities"]["facilities"] == result["entities"]["symptoms"] == []


def test_keyword_quotes_reject_paraphrases_generic_words_and_duplicates(monkeypatch):
    analyzer = QwenAnalyzer()
    monkeypatch.setenv("VOC_MASKING_MODE", "rules")
    raw = {"keywords": ["신청", "지연확인서 발급", "서울역", "person@example.com", "지연확인서", "지연확인서"]}
    monkeypatch.setattr(analyzer, "_generate", lambda *args: (raw, ""))
    sources = {"Q1": "서울역 지연확인서 신청 절차가 궁금합니다.", "Q2": "답변은 person@example.com으로 부탁합니다."}
    assert analyzer.extract_keywords(sources, ["서울역"]) == ["지연확인서"]


@pytest.mark.parametrize(
    ("phrases", "expected"),
    [
        (["예매 전에", "정차역 목록", "서울역에서 겪은 일이라 문의드립니다."], ["정차역 목록"]),
        (["승차 마감 시각", "서울역 승차 위치"], ["승차 마감 시각", "서울역 승차 위치"]),
        (["예매 전에"], ["예매 전에"]),
    ],
)
def test_keyword_context_is_filtered_only_when_specific_phrases_remain(monkeypatch, phrases, expected):
    analyzer = QwenAnalyzer()
    monkeypatch.setenv("VOC_MASKING_MODE", "rules")
    monkeypatch.setattr(analyzer, "_generate", lambda *args: ({"keywords": phrases}, ""))
    sources = {f"Q{index}": phrase for index, phrase in enumerate(phrases, 1)}
    assert analyzer.extract_keywords(sources) == expected


def test_voc_discrepancy_review_preserves_explicit_lookup_procedure(monkeypatch):
    analyzer = QwenAnalyzer()
    monkeypatch.setattr(analyzer, "_classify_voc_type_base", lambda *_: "문의")

    def unexpected_generation(*args):
        pytest.fail("절차 문의는 추가 모델 호출을 하지 않아야 합니다.")

    monkeypatch.setattr(analyzer, "_generate", unexpected_generation)
    question = "결제 완료라고 떴는데 승차권이 보이지 않았습니다. 어느 화면에서 발권 상태를 확인하면 되나요?"
    assert analyzer.classify_voc_type("표 조회", question) == "문의"


@pytest.mark.parametrize(("reference", "expected"), [("Q1", "불편개선"), ("Q2", "문의"), (None, "문의")])
def test_voc_discrepancy_review_requires_observed_body_evidence(monkeypatch, reference, expected):
    analyzer = QwenAnalyzer()
    monkeypatch.setattr(analyzer, "_classify_voc_type_base", lambda *_: "문의")

    def generate(prompt, sources, schema, name, max_tokens, temperature):
        assert sources["재검토 대상 문장 번호"] == "Q1"
        assert schema["properties"]["evidenceId"]["enum"] == ["", "Q1"]
        if reference is None:
            raise QwenUnavailable("일시적인 추론 오류")
        return {"decision": "불편개선", "evidenceId": reference}, ""

    monkeypatch.setattr(analyzer, "_generate", generate)
    question = "할인 적용이 완료됐는데 같은 영수증에 일반 요금이 찍혔어요. 이 건을 확인해 주세요."
    assert analyzer.classify_voc_type("주차 요금", question) == expected
