from unittest.mock import Mock
import pytest
from backend.analysis import check_routing
from backend.department_check import rule_matches, routing_signals


@pytest.mark.parametrize(
    "text,expected",
    [
        ("객실 좌석 등받이가 고장", {"onboard": "차량"}),
        ("대합실 좌석 콘센트 점검", {}),
        ("방음벽 설치 요청", {"barrier": "시설"}),
        ("승차권으로 주차 할인 요청", {"parking": "경영"}),
        ("주차 후 승차권 환불 문의", {"rail_fare": "영업"}),
        ("주차 요금과 승차권 영수증", {"parking": "경영", "rail_fare": "영업"}),
    ],
)
def test_boundary(text, expected):
    assert rule_matches(text, "") == expected


def history(n):
    return dict(
        status="ready", items=[dict(score=0.9, department="시설", comparable=True)] * n
    )


def test_min_cases():
    assert routing_signals("", "", history(2))[2] == ""
    assert routing_signals("", "", history(3))[2] == "시설"


@pytest.mark.parametrize(
    "title,n,valid,expected",
    [
        ("방음벽 설치", 0, True, "시설"),
        ("방음벽 설치", 0, False, "차량"),
        ("점검 요청", 3, True, "차량"),
        ("객실 냉방", 0, True, "차량"),
    ],
)
def test_conflict(title, n, valid, expected):
    analyzer = Mock()

    def response(sources, *args):
        return dict(
            departmentReviewReason="clear",
            departmentCandidates=[
                dict(
                    department="시설",
                    reason="방음벽",
                    evidenceId=next(iter(sources)) if valid else "invalid",
                )
            ],
        )

    analyzer.recheck_department.side_effect = response
    rec = check_routing(
        analyzer,
        dict(title=title, question="점검해주세요"),
        {"taxonomy": {"dept": {"options": ["시설", "차량"]}}},
        history(n),
        dict(department="차량", code=""),
    )
    assert rec["department"] == expected
    assert analyzer.recheck_department.call_count == int(title != "객실 냉방")
    if analyzer.recheck_department.called:
        assert rec["code"] == "DEPARTMENT_RECHECK"
