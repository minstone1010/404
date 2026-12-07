"""과거 참고 사례용 부서명 대응과 역·시설·증상 비교."""


def map_department(path: str, catalog: dict, allow_beta=False) -> str | None:
    hits = set()
    aliases = dict(catalog["departmentAliases"])
    if allow_beta:
        aliases.update(catalog.get("betaDepartmentAliases", {}))
    for entry in path.split(","):
        entry = entry.strip()
        direct = aliases.get(entry)
        leaf = entry.split(">")[-1].strip()
        if direct or aliases.get(leaf):
            hits.add(direct or aliases[leaf])
        elif leaf in catalog["departmentNames"]:
            hits.add(leaf)
        else:
            for name, code in aliases.items():
                if entry.endswith(" " + name):
                    hits.add(code)
    return next(iter(hits)) if len(hits) == 1 else None


def comparison_reasons(facts: dict, other: dict) -> list[str]:
    same_scope = bool(set(facts["stations"]) & set(other["stations"])) or bool(
        facts.get("jurisdiction") and facts["jurisdiction"] == other.get("jurisdiction")
    )
    same_facility = bool(set(facts["facilities"]) & set(other["facilities"]))
    same_symptom = bool(set(facts["symptoms"]) & set(other["symptoms"]))
    return [
        message
        for ok, message in (
            (same_scope, "관할·역 비교 불가"),
            (same_facility, "시설 비교 불가"),
            (same_symptom, "증상 비교 불가"),
        )
        if not ok
    ]
