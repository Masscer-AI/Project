"""Deterministic article 17 and 32 checks. The catalog is still provisional."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

CATALOG_VERSION = "1.0.0-candidate"
CATALOG_STATUS = "provisional"
CATALOG_CUTOFF = "2026-12-15"

UMA_PERIODS = (
    (date(2025, 2, 1), date(2026, 2, 1), Decimal("113.14")),
    (date(2026, 2, 1), date(2027, 2, 1), Decimal("117.31")),
)

ACTIVITIES = {
    "VIII": {
        "label": "Comercialización de vehículos",
        "identify": (">=", 3210),
        "notice": (">=", 6420),
        "art32_umas": 3210,
        "accumulate": True,
    },
    "V": {
        "label": "Inmuebles",
        "identify": ("always", None),
        "notice": (">=", 8025),
        "art32_umas": 8025,
        "accumulate": True,
    },
    "XV": {
        "label": "Uso o goce de inmuebles",
        "identify": (">", 1605),
        "notice": (">=", 3210),
        "art32_umas": 3210,
        "accumulate": True,
    },
}

CASH_INSTRUMENTS = {"cash"}
TRANSFER_INSTRUMENTS = {"spei", "other"}


def uma_on(day: date) -> Decimal | None:
    for start, end, value in UMA_PERIODS:
        if start <= day < end:
            return value
    return None


def _limit(umas: int, day: date) -> Decimal | None:
    uma = uma_on(day)
    if uma is None:
        return None
    return uma * Decimal(umas)


def _crosses(amount: Decimal | None, operator: str, umas: int | None, day: date):
    if operator == "always":
        return True, None, uma_on(day)
    if amount is None:
        return None, None, uma_on(day)
    limit = _limit(umas, day)
    uma = uma_on(day)
    if limit is None:
        return None, None, uma
    if operator == ">=":
        return amount >= limit, limit, uma
    if operator == ">":
        return amount > limit, limit, uma
    return None, limit, uma


def _finding(code: str, state: str, amount, limit, uma, umas) -> dict:
    return {
        "code": code,
        "state": state,
        "amount": _text(amount),
        "limit": _text(limit),
        "uma": _text(uma),
        "umas": umas,
    }


def _text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def evaluate_act(activity: str, legal_date: date, base_mxn, vat_mxn, instrument: str) -> list[dict]:
    rule = ACTIVITIES[activity]
    identify_op, identify_umas = rule["identify"]
    notice_op, notice_umas = rule["notice"]
    identified, identify_limit, uma = _crosses(base_mxn, identify_op, identify_umas, legal_date)
    noticed, notice_limit, _uma = _crosses(base_mxn, notice_op, notice_umas, legal_date)
    findings = [
        _finding(
            "identify",
            _state(identified),
            base_mxn,
            identify_limit,
            uma,
            identify_umas,
        ),
        _finding(
            "individual_notice",
            _state(noticed),
            base_mxn,
            notice_limit,
            uma,
            notice_umas,
        ),
    ]
    art32_amount = None
    if base_mxn is not None and vat_mxn is not None:
        art32_amount = base_mxn + vat_mxn
    art32_hit, art32_limit, _uma = _crosses(
        art32_amount, ">=", rule["art32_umas"], legal_date
    )
    findings.append(
        _finding(
            "art32",
            _state(art32_hit),
            art32_amount,
            art32_limit,
            uma,
            rule["art32_umas"],
        )
    )
    if art32_hit is not True:
        cash_state = "no"
    elif instrument in CASH_INSTRUMENTS:
        cash_state = "yes"
    elif instrument in TRANSFER_INSTRUMENTS:
        cash_state = "no"
    else:
        cash_state = "review"
    findings.append(
        _finding("cash", cash_state, art32_amount, art32_limit, uma, rule["art32_umas"])
    )
    return findings


def _state(hit) -> str:
    if hit is None:
        return "missing"
    if hit:
        return "yes"
    return "no"


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    day_number = min(day.day, _month_length(year, month))
    return date(year, month, day_number)


def _month_length(year: int, month: int) -> int:
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    return (next_month - date(year, month, 1)).days


def accumulation_findings(acts: list[dict]) -> dict[str, dict]:
    """Map act id to an accumulation finding. Acts are dicts with id, activity, legal_date, base_mxn."""
    grouped: dict[str, list[dict]] = {}
    for act in acts:
        rule = ACTIVITIES.get(act["activity"])
        if rule is None or not rule["accumulate"] or act["base_mxn"] is None:
            continue
        identified, _limit, _uma = _crosses(
            act["base_mxn"],
            rule["identify"][0],
            rule["identify"][1],
            act["legal_date"],
        )
        if identified is not True:
            continue
        noticed, _notice_limit, _uma = _crosses(
            act["base_mxn"],
            rule["notice"][0],
            rule["notice"][1],
            act["legal_date"],
        )
        if noticed is True:
            continue
        grouped.setdefault(act["activity"], []).append(act)

    results = {}
    for activity, rows in grouped.items():
        rule = ACTIVITIES[activity]
        ordered = sorted(rows, key=lambda row: (row["legal_date"], str(row["id"])))
        cursor = 0
        while cursor < len(ordered):
            start = ordered[cursor]
            window_end = _add_months(start["legal_date"], 6)
            cycle = []
            for row in ordered[cursor:]:
                if row["legal_date"] > window_end:
                    break
                cycle.append(row)
            umas = {uma_on(row["legal_date"]) for row in cycle}
            total = sum((row["base_mxn"] for row in cycle), Decimal("0"))
            if None in umas or len(umas) > 1:
                finding = _finding("accumulation", "review", total, None, None, rule["notice"][1])
            else:
                hit, limit, uma = _crosses(
                    total, rule["notice"][0], rule["notice"][1], cycle[-1]["legal_date"]
                )
                finding = _finding(
                    "accumulation",
                    _state(hit),
                    total,
                    limit,
                    uma,
                    rule["notice"][1],
                )
            for row in cycle:
                results[str(row["id"])] = finding
            cursor += len(cycle)
    return results


def profile_deviation(declared_monthly_mxn, month_totals: dict[str, Decimal]) -> dict:
    if declared_monthly_mxn is None:
        return {"status": "not_declared", "months": []}
    months = []
    status = "within"
    for key, total in sorted(month_totals.items()):
        over = total > declared_monthly_mxn
        if over:
            status = "deviation"
        months.append(
            {
                "month": key,
                "total": _text(total),
                "declared": _text(declared_monthly_mxn),
                "over": over,
            }
        )
    return {"status": status, "months": months}


def beneficial_owner_check(person_type: str, metadata: dict | None) -> dict:
    meta = metadata if isinstance(metadata, dict) else {}
    if person_type == "persona_fisica":
        if meta.get("is_own_controller", True):
            return {"status": "own", "names": []}
        controller = meta.get("controller") if isinstance(meta.get("controller"), dict) else None
        controllers = [controller] if controller else []
    else:
        raw = meta.get("controllers")
        controllers = raw if isinstance(raw, list) else []
    if not controllers:
        return {"status": "missing", "names": []}
    missing = []
    above = []
    for item in controllers:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        raw_percentage = item.get("ownership_percentage")
        if raw_percentage is None or str(raw_percentage).strip() == "":
            missing.append(name or "sin nombre")
            continue
        try:
            percentage = Decimal(str(raw_percentage).strip())
        except (InvalidOperation, ValueError):
            missing.append(name or "sin nombre")
            continue
        if percentage > Decimal("25"):
            above.append(name or "sin nombre")
    if missing:
        return {"status": "percentage_missing", "names": missing}
    if not above:
        return {"status": "none_above_25", "names": []}
    return {"status": "identified", "names": above}
