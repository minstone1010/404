"""Monthly report figures from receipts, reference cases, and approved snapshots."""

import re
from calendar import monthrange
from collections import Counter
from datetime import datetime

from .excel import KST
from .stats import _receipt_topic

MONTH_PATTERN = r"^20[0-9]{2}-(0[1-9]|1[0-2])$"


def _month_start(value):
    if not re.fullmatch(MONTH_PATTERN, value):
        raise ValueError("월은 YYYY-MM 형식으로 선택하세요.")
    return datetime.fromisoformat(f"{value}-01").replace(tzinfo=KST)


def _next_month(start):
    return start.replace(
        year=start.year + (start.month == 12), month=start.month % 12 + 1
    )


def _cutoff_aligned(start, cutoff):
    days = monthrange(start.year, start.month)[1]
    if cutoff.day > days:
        return _next_month(start)
    return cutoff.replace(year=start.year, month=start.month)


def _receipt_counts(db, start, end, include_references):
    sql = """
        SELECT receipt_topic(json_extract(record_json,'$.title'),
                             json_extract(record_json,'$.question')) AS topic,
               count(*) AS n
        FROM sources WHERE received_at >= ? AND received_at < ?
        GROUP BY topic
    """
    bounds = (start.isoformat(), end.isoformat())
    registered = Counter({row["topic"]: row["n"] for row in db.execute(sql, bounds)})
    if not include_references:
        return registered, Counter()

    sql = """
        SELECT receipt_topic(json_extract(payload,'$.record.title'),
                             json_extract(payload,'$.record.question')) AS topic,
               count(*) AS n
        FROM similar_cases c
        WHERE json_extract(payload,'$.record.receivedAt') >= ?
          AND json_extract(payload,'$.record.receivedAt') < ?
          AND json_extract(payload,'$.labelSource') = 'dummy_excel'
          AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.voc_id = c.voc_id)
          AND NOT EXISTS (SELECT 1 FROM reference_exclusions e WHERE e.voc_id = c.voc_id)
        GROUP BY topic
    """
    reference = Counter({row["topic"]: row["n"] for row in db.execute(sql, bounds)})
    return registered, reference


def _period(start, end, registered, reference, snapshots):
    selected = [
        s["classification"]
        for s in snapshots
        if start.isoformat() <= s["record"]["receivedAt"] < end.isoformat()
    ]
    causes = Counter(s["cause1"] for s in selected if s.get("cause1"))
    departments = Counter(s["dept"] for s in selected if s.get("dept"))
    return {
        "month": start.strftime("%Y-%m"),
        "start": start.isoformat(),
        "endExclusive": end.isoformat(),
        "registered": registered.total(),
        "reference": reference.total(),
        "received": registered.total() + reference.total(),
        "approved": len(selected),
    }, causes, departments


def _change(current, previous):
    return {
        "delta": current - previous if previous is not None else None,
        "percent": round((current - previous) * 100 / previous, 1) if previous else None,
    }


def _rows(current, previous, names=None):
    names = names or {}
    keys = current.keys() | (previous.keys() if previous is not None else set())
    order = sorted(
        keys, key=lambda key: (-current[key], -(previous[key] if previous else 0), key)
    )
    return [
        {
            "label": names.get(key, key),
            "current": current[key],
            "previous": previous[key] if previous is not None else None,
            **_change(current[key], previous[key] if previous is not None else None),
        }
        for key in order
    ]


def _facts(current, comparison, change, topics, departments, recurring):
    facts = [f"선택한 집계 범위의 접수 건수는 {current['received']:,}건입니다."]
    if comparison and comparison["received"]:
        delta = change["delta"]
        direction = "증가" if delta > 0 else "감소"
        facts.append(
            "비교 기간과 접수 건수가 같습니다."
            if not delta
            else f"{comparison['month'][:4]}년 {int(comparison['month'][5:])}월({comparison['received']:,}건)보다 "
            f"{abs(delta):,}건({abs(change['percent']):.1f}%) {direction}했습니다."
        )
    lead = next((row for row in topics if row["current"]), None)
    if lead:
        facts.append(f"가장 많이 접수된 주제는 {lead['label']}({lead['current']:,}건)입니다.")
    if departments and current["approved"]:
        lead = departments[0]
        facts.append(
            f"기준 월 승인 {current['approved']:,}건 중 {lead['label']} 배정은 "
            f"{lead['current']:,}건입니다."
        )
    if recurring:
        facts.append(f"{recurring[0]['label']} 주제가 기준 월과 과거 같은 달에 모두 접수됐습니다.")
    return facts


def get_monthly_report(storage, review, month, compare=None, source="registered", now=None):
    now = (now or datetime.now(KST)).astimezone(KST).replace(microsecond=0)
    start = _month_start(month)
    end = min(_next_month(start), now)
    if start >= end:
        raise ValueError("집계할 수 있는 월을 선택하세요.")
    comparison_start = _month_start(compare) if compare else None
    if comparison_start and comparison_start >= start:
        raise ValueError("비교 기간은 기준 월보다 이전이어야 합니다.")
    include_references = source == "preview"
    provisional = end < _next_month(start)

    def period_end(value):
        return _cutoff_aligned(value, end) if provisional else _next_month(value)

    # The receipt and comparison breakdowns share one read snapshot.
    with storage.connect() as db:
        db.execute("BEGIN")
        db.create_function("receipt_topic", 2, _receipt_topic, deterministic=True)
        actual, reference = _receipt_counts(db, start, end, include_references)
        current_topics = actual + reference
        other_actual, other_reference = (
            _receipt_counts(db, comparison_start, period_end(comparison_start), include_references)
            if comparison_start
            else (Counter(), Counter())
        )
        historical = {}
        for year in range(start.year - 2, start.year):
            earlier = start.replace(year=year)
            reg, ref = _receipt_counts(db, earlier, period_end(earlier), include_references)
            historical[str(year)] = reg + ref

    snapshots = review.active_snapshots()
    current, cause_counts, department_counts = _period(start, end, actual, reference, snapshots)
    comparison = None
    old_causes, old_departments = Counter(), Counter()
    if comparison_start:
        comparison, old_causes, old_departments = _period(
            comparison_start, period_end(comparison_start), other_actual, other_reference, snapshots
        )
    has_receipts = comparison is not None and comparison["received"] > 0
    has_approvals = comparison is not None and comparison["approved"] > 0
    change = _change(current["received"], comparison["received"] if has_receipts else None)
    topics = _rows(current_topics, other_actual + other_reference if has_receipts else None)
    causes = _rows(cause_counts, old_causes if has_approvals else None)
    departments = _rows(
        department_counts, old_departments if has_approvals else None,
        storage.catalog["departmentNames"],
    )
    recurring = [
        {
            "label": topic,
            "current": count,
            "history": [
                {"year": int(year), "count": values[topic]}
                for year, values in historical.items()
                if values[topic] > 0
            ],
        }
        for topic, count in sorted(current_topics.items(), key=lambda item: (-item[1], item[0]))
        if any(values[topic] > 0 for values in historical.values())
    ][:3]
    return {
        "source": source,
        "preparedAt": now.isoformat(),
        "provisional": provisional,
        "current": current,
        "comparison": comparison,
        "change": change,
        "topics": topics,
        "causes": causes,
        "departments": departments,
        "recurring": recurring,
        "facts": _facts(current, comparison, change, topics, departments, recurring),
    }
