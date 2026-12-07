"""접수일 기준 통계. 분석 초안·더미 완료일은 확정 통계에 포함하지 않는다."""

import re
from collections import Counter
from datetime import datetime

from .excel import KST


def get_stats(storage, review, start=None, end=None, scope="approved"):
    def included(value):
        return (not start or value[:10] >= start) and (not end or value[:10] <= end)

    sources = [s for s in storage.sources() if included(s["received_at"])]
    states = review.states()
    snapshots = [
        s
        for s in review.active_snapshots()
        if included(s["record"]["receivedAt"])
        and (scope != "sent" or states[s["id"]]["status"] == "sent")
    ]
    receipt_trend = Counter(s["received_at"][:10] for s in sources)
    departments = Counter(s["classification"]["dept"] for s in snapshots)
    causes = Counter(s["classification"]["cause1"] for s in snapshots)
    edit_rates = {}
    for key in storage.catalog["order"]:
        changed = sum(
            s["initialClassification"][key] != s["classification"][key]
            for s in snapshots
        )
        filled = sum(
            s["initialClassification"][key]
            in ("", storage.catalog["draftValues"]["unknown"])
            and bool(s["classification"][key])
            for s in snapshots
        )
        edit_rates[key] = {
            "changed": changed,
            "filled": filled,
            "total": len(snapshots),
            "rate": changed / len(snapshots) if snapshots else None,
        }
    return {
        "receivedCount": len(sources),
        "approvedCount": len(snapshots),
        "sentCount": sum(states[s["id"]]["status"] == "sent" for s in snapshots),
        "receiptTrend": dict(sorted(receipt_trend.items())),
        "departments": dict(departments),
        "causes": dict(causes),
        "editRates": edit_rates,
        "scope": scope,
        "start": start,
        "end": end,
    }


# 제목에서 먼저 찾고, 제목만으로 분류할 수 없으면 본문에서 찾는다.
# 한 민원은 첫 번째로 일치한 대표 주제에 한 번만 집계한다.
_TOPIC_RULES = tuple((name, re.compile(pattern)) for name, pattern in [
    ("냉난방", "냉난방|냉방|난방|에어컨|객실 온도"),
    ("승강기·교통약자 지원", "에스컬레이터|엘리베이터|승강기|교통약자|휠체어|유모차"),
    ("환불·수수료", "반환|환불|수수료|환급"),
    ("주차", "주차"),
    ("분실물·수하물", "분실물|유실물|수하물|보관함"),
    ("지연·운행 정보", "지연|정차역|운행 중지|운행 시각"),
    ("환승·승하차 안내", "환승|출입구 표지|하차 동선|승강장 변경|승차 위치|승차홈"),
    ("결제·할인·영수증", "결제|할인|영수증|정산"),
    ("앱·발매기", "발매기|발권기|코레일톡|로그인|예매 화면"),
    ("승차권·예약", "승차권|예약|예매|입석|발권"),
    ("좌석·객실 설비", "좌석|테이블|콘센트|와이파이|충전"),
    ("화장실·청결", "화장실|쓰레기|청소"),
    ("흡연", "흡연|담배"),
    ("소음", "소음|방음벽"),
    ("보행·통로 안전", "바닥 관리|미끄|적치물|안전 통로"),
    ("방송·전광판", "안내 방송|방송 음량|전광판"),
    ("직원 응대·민원 처리", "직원 응대|증빙 자료|민원 진행|불친절"),
    ("동반·휴대", "어린이 동반|자전거|반려동물"),
])


def _receipt_topic(title, question):
    for text in (title, question):
        for name, pattern in _TOPIC_RULES:
            if pattern.search(text or ""):
                return name
    return "기타"


def seasonal_stats(storage, today=None):
    year = (today or datetime.now(KST)).year
    years = list(range(year - 4, year))
    bounds = (f"{years[0]}-01-01", f"{year}-01-01")
    # 동일 접수번호의 최신 접수 원본을 우선한다. 참고용 과거 사례도 포함하되
    # 검증 전용 접수번호는 양쪽 경로에서 제외한다. 벡터는 조회하지 않는다.
    sql = """
        WITH receipts AS (
            SELECT received_at AS received, record_json AS record
            FROM sources s WHERE received_at >= ? AND received_at < ?
              AND NOT EXISTS (SELECT 1 FROM reference_exclusions e WHERE e.voc_id=s.voc_id)
            UNION ALL
            SELECT json_extract(payload,'$.record.receivedAt'),json_extract(payload,'$.record')
            FROM similar_cases c
            WHERE json_extract(payload,'$.record.receivedAt') >= ?
              AND json_extract(payload,'$.record.receivedAt') < ?
              AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.voc_id=c.voc_id)
              AND NOT EXISTS (SELECT 1 FROM reference_exclusions e WHERE e.voc_id=c.voc_id)
        )
        SELECT substr(received,1,7) AS month,
               receipt_topic(json_extract(record,'$.title'),json_extract(record,'$.question')) AS topic,
               count(*) AS n, min(json_extract(record,'$.title')) AS example
        FROM receipts GROUP BY month,topic ORDER BY month,topic
    """
    with storage.connect() as db:
        db.create_function("receipt_topic", 2, _receipt_topic, deterministic=True)
        cells = [dict(row) for row in db.execute(sql, (*bounds, *bounds))]
    return {"years": years, "cells": cells}
