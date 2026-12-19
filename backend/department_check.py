"""Evidence-bound checks for closely related department pairs."""

import re
from collections import Counter

GUIDANCE = (
    "역명은 배경일 수 있다. 고객이 점검하거나 비용을 조정해 달라는 대상과 그 소속을 우선한다. "
    "원인 '시설물'은 부서명이 아니다. 객실 냉난방·송풍, 열차 내 화장실, 객실 좌석 등받이·테이블, "
    "좌석에 붙은 충전 콘센트·전원 단자 점검은 차량이다. 전기 사용 자체로 전기나 시설로 보내지 않는다. "
    "역 대합실 비품을 객실로 추정하지 않는다. 방음벽 자체 설치·보수는 시설이다. "
    "역 고객주차장 요금·정산·할인·환불, 정산기 및 출차 차단기 이용은 경영이다. "
    "승차권을 주차 할인 증빙으로 써도 주차 요금 문제면 경영이다. "
    "열차 운임, 승차권 구매·환불·할인·영수증 발급은 영업이다. "
    "단순 승차권번호나 연락처는 요청이 아니다. 서로 다른 두 요청이 있거나 대상이 불명확하면 확인이 필요하다."
)

# Require the target itself. A station name, '결제', or '시설물' is insufficient.
RULES = (
    (
        "onboard",
        "차량",
        r"(?:객실|열차내|전동차내|기차안)(?:의|안의|내)?(?:화장실|냉난방|난방|냉방|송풍|좌석|테이블|충전|콘센트)|좌석(?:의|에설치된|에부착된|주변)?(?:전원장치|콘센트|충전단자|등받이|테이블|온도와송풍)",
    ),
    (
        "barrier",
        "시설",
        r"방음벽.{0,20}(?:설치|보수|수리|파손|교체|증설|높여|높이조정)",
    ),
    (
        "parking",
        "경영",
        r"주차(?:장)?(?:의|이용)?(?:요금|비|정산|사전정산|할인|료|비용|차단기|환불)|출차차단기|주차장.{0,30}(?:정산기|차단기|출차)",
    ),
    (
        "rail_fare",
        "영업",
        r"(?:열차운임|승차권|열차표|기차표)(?:의|을|을취소하고)?(?:영수증|환불|반환|취소|구입|구매|재발급|운임|예매|결제|할인)|운임영수증",
    ),
)


def rule_matches(title, question):
    text = re.sub(r"\s+", "", title + " " + question)
    matches = {}
    for key, department, pattern in RULES:
        if key == "onboard" and re.search(
            r"대합실|맞이방|역사내|승강장|역대기실", text
        ):
            continue
        if re.search(pattern, text):
            matches[key] = department
    return matches


def routing_signals(title, question, similar):
    matches = rule_matches(title, question)
    votes = Counter()
    if similar.get("status") == "ready":
        for item in similar.get("items", [])[:10]:
            if item.get("comparable") and item["score"] >= 0.75:
                votes[item["department"]] += 1
    total = sum(votes.values())
    leader = ""
    if total >= 3:
        dept, count = votes.most_common(1)[0]
        if count / total >= 0.8:
            leader = dept
    return matches, dict(votes), leader
