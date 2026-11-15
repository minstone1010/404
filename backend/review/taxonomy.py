"""분류 8항목과 처리부서 이름 (frontend/src/data/taxonomy.ts와 같은 내용).

담당자 「분석 항목(수기)」 시트 기준. 항목이 늘어나면 KEYS와 taxonomy.ts를 같이 고친다.
"""

KEYS = ["journey", "category", "cause1", "cause2", "place1", "place2", "note", "dept"]

DEPT_FULL_NAME = {
    "경영": "경영인사처",
    "안전": "안전보건처",
    "영업": "영업처",
    "승무": "승무처",
    "차량": "차량처",
    "시설": "시설처",
    "건축": "건축처",
    "전기": "전기처",
}


def empty_classification():
    return {k: "" for k in KEYS}


def dept_from_name(name):
    """'부산경남본부 시설처', 'KORAIL>부산경남본부>건축처' 같은 이름에서 8개 부서 약칭을 찾는다.

    못 찾으면 '' (검토함에서 '처리부서 확인 필요'로 표시된다).
    """
    if not name:
        return ""
    for one in str(name).split(","):
        parts = [p.strip() for p in one.replace(">", " ").split() if p.strip()]
        for part in reversed(parts):
            for short, full in DEPT_FULL_NAME.items():
                if full in part or part.startswith(short):
                    return short
    return ""
