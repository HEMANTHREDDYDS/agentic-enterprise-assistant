"""Scoring functions for the evaluation suites. Pure, no I/O."""

import json
import re
from decimal import Decimal, InvalidOperation


# ---------------------------------------------------------------
# SQL execution accuracy
# ---------------------------------------------------------------

def _normalise(value):
    """Comparable form: numbers rounded to 2 decimals, text
    case-folded and trimmed."""

    if value is None:
        return None

    if isinstance(value, bool):
        return value

    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value).strip().casefold()

    if number.is_nan():
        return str(value).strip().casefold()

    return number.quantize(Decimal("0.01"))


def _row_values(row) -> list:

    values = row.values() if isinstance(row, dict) else row

    return sorted(
        (_normalise(v) for v in values),
        key=lambda v: (type(v).__name__, str(v)),
    )


def _contains(predicted: list, reference: list) -> bool:
    """Every reference value appears in the predicted row
    (multiset containment), so extra columns are allowed."""

    remaining = list(predicted)

    for value in reference:
        if value in remaining:
            remaining.remove(value)
        else:
            return False

    return True


def results_match(predicted_rows, reference_rows) -> bool:
    """Execution accuracy: same number of rows, and each
    reference row is matched by a distinct predicted row that
    contains all its values. Row and column order and column
    names are ignored."""

    if predicted_rows is None:
        return False

    predicted = [_row_values(r) for r in predicted_rows]
    reference = [_row_values(r) for r in reference_rows]

    if len(predicted) != len(reference):
        return False

    unused = list(range(len(predicted)))

    for ref in reference:
        for index in unused:
            if _contains(predicted[index], ref):
                unused.remove(index)
                break
        else:
            return False

    return True


# ---------------------------------------------------------------
# Routing
# ---------------------------------------------------------------

def routing_score(plan: dict, expected_agents, expected_supported) -> dict:

    supported = bool(plan.get("supported"))
    agents = sorted({t["agent"] for t in plan.get("plan") or []})
    expected = sorted(set(expected_agents))

    if not expected_supported:
        correct = not supported
        recall = 1.0 if correct else 0.0
    else:
        correct = supported and agents == expected
        recall = (
            len(set(agents) & set(expected)) / len(expected)
            if supported and expected else 0.0
        )

    return {
        "correct": correct,
        "agent_recall": recall,
        "predicted_agents": agents,
        "predicted_supported": supported,
    }


# ---------------------------------------------------------------
# Groundedness of report numbers
# ---------------------------------------------------------------

NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")

# Evidence and citation labels such as Q1, S2, A3, and list
# numbering are not claims.
LABEL = re.compile(r"\b[A-Z]\d+\b")


def extract_numbers(text: str) -> list[str]:

    cleaned = LABEL.sub(" ", text or "")

    return [m.group(0).replace(",", "") for m in NUMBER.finditer(cleaned)]


def _decimal(raw: str):

    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def _evidence_values(raw_numbers) -> set:
    """Evidence numbers plus their percent / fraction forms."""

    values = set()

    for raw in raw_numbers:
        value = _decimal(raw)
        if value is not None:
            values |= {value, value * 100, value / 100}

    return values


def _supported(claim: str, values) -> bool:
    """The claim equals some evidence value rounded to the
    claim's own precision (42.7 matches 42.71; 27 matches
    26.54; 12.5 does not match 26.54)."""

    number = _decimal(claim)

    if number is None:
        return False

    # 42.7 -> 0.1, 27 -> 1
    places = Decimal(1).scaleb(min(number.as_tuple().exponent, 0))

    return any(v.quantize(places) == number for v in values)


def report_text(report: dict) -> str:

    parts = [report.get("executive_summary", "")]

    for key in ("key_findings", "recommendations"):
        parts.extend(report.get(key) or [])

    return "\n".join(str(p) for p in parts)


def groundedness(report: dict, evidence: dict, ignore_below: int = 10) -> dict:
    """Share of numbers in the report (summary, findings,
    recommendations) that also occur in the evidence. Small
    integers below `ignore_below` (counts like "three", list
    numbering) are not scored."""

    evidence_values = _evidence_values(
        extract_numbers(json.dumps(evidence, default=str))
    )

    claimed = []

    for raw in extract_numbers(report_text(report)):
        try:
            value = Decimal(raw)
        except InvalidOperation:
            continue
        if value == value.to_integral() and abs(value) < ignore_below:
            continue
        claimed.append(raw)

    unsupported = [
        raw for raw in claimed
        if not _supported(raw, evidence_values)
    ]

    return {
        "numbers": len(claimed),
        "unsupported": unsupported,
        "score": 1.0 if not claimed else 1 - len(unsupported) / len(claimed),
    }


def contains_any(text: str, numbers) -> bool:
    """Some number in the text states one of the expected
    numbers (at the text's precision)."""

    expected = _evidence_values(numbers)

    return any(_supported(raw, expected) for raw in extract_numbers(text))


def citations_valid(report: dict, evidence: dict) -> bool:
    """Every evidence label cited in the report exists."""

    cited = set(LABEL.findall(" ".join(report.get("citations") or [])))

    return bool(cited) and cited <= set(evidence)
