"""Compare scoped, structured PDF table figures with exact fact-pack lookups."""

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from hashlib import sha256
import re

from numbers_agent import Fact, FactSource, NumbersResult, _comparison_periods
from phase_logging import phase

TOLERANCE = Decimal("0.005")
BASIS_HEADING = re.compile(
    r"^(?:unaudited\s+|audited\s+)?(consolidated|standalone)"
    r"(?:\s+(?:financial results|results|financial highlights|financials|performance|"
    r"profit (?:and|&) loss|p&l|income statement|basis))?(?:\s*[:–-])?$", re.I,
)
PERIOD = re.compile(r"\b(?:FY\s*(\d{4}|\d{2})\s*[- ]?\s*Q([1-4])|Q([1-4])\s*[- ]?\s*FY\s*(\d{4}|\d{2}))\b", re.I)
UNIT = re.compile(
    r"(?:₹|\bINR|\bRs\.?)\s*(?:in\s+)?(?:crores?\b|cr\b|millions?\b|mn\b|lakhs?\b|bn\b|billions?\b)?"
    r"|\b(?:crores?|cr|lakhs?|million tonnes|mn tonnes|tonnes|employees|people|count|percent)\b|%", re.I,
)
NUMBER = re.compile(
    r"[+\-−]?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d+)?"
)
TEXT_RESTATEMENT = re.compile(
    r"\bcomparative\s+table\s*\(\s*(?P<basis>consolidated|standalone)\s*,\s*(?P<unit>[^)]+)\)"
    rf"\s*(?P<period>{PERIOD.pattern})\s+(?P<metric>[\w /&-]+?)\s*\(restated\)\s*:\s*"
    rf"(?P<amount>{NUMBER.pattern})(?=\s|\.(?!\d)|;|$)", re.I,
)
ALIASES = {
    "revenue": ("total revenue", "revenue from operations", "net sales", "sales"),
    "pat": ("profit after tax", "net profit"),
    "headcount": ("employee count",),
    "capacity_utilisation": ("capacity utilization",),
    "realisation_per_tonne": ("realization per tonne",),
    "cement_volume": ("cement sales volume", "cement sales volumes", "cement volume million tonnes"),
}
SCALES = {"cr": "crore", "mn": "million", "bn": "billion", "rs": "inr"}


@dataclass(frozen=True)
class Conflict:
    fact_pack: Fact
    pdf_figures: tuple[Fact, ...]

    @property
    def choice_key(self):
        # Reject choices for a different set of figures if the source data changes.
        return sha256(repr(self).encode()).hexdigest()

    @property
    def options(self):
        return ("fact_pack", "flag_both", *self.pdf_figures)


class ReviewRequired(Exception):
    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__("Choose which figures to use.")


def unit_key(unit):
    normalized = re.sub(r"[^\w%₹]+", " ", (unit or "").casefold()).strip()
    words = [SCALES.get(word, word) for word in normalized.split()]
    words = [{"₹": "inr", "crores": "crore", "millions": "million", "lakhs": "lakh",
              "billions": "billion", "percent": "%", "employees": "count",
              "people": "count"}.get(word, word) for word in words]
    if words in (["crore"], ["lakh"]):
        words.insert(0, "inr")
    return " ".join(words)


def detected_unit(text):
    if re.search(r"(?:₹|\bINR|\bRs\.?)\s*/\s*(?:tonne|ton)\b", text, re.I):
        return "inr per tonne"
    units = {unit_key(match[0]) for match in UNIT.finditer(text)}
    if "inr" in units and any(unit.startswith("inr ") for unit in units):
        units.discard("inr")
    return next(iter(units)) if len(units) == 1 else ""


def heading_basis(text):
    heading = re.sub(r"\([^)]*\)\s*$", "", text).strip()
    match = BASIS_HEADING.fullmatch(heading)
    return match[1].lower() if match else ""


def figure_value(cell):
    unit = detected_unit(cell)
    # Preserve the original numeric punctuation while discarding recognized units.
    amount = UNIT.sub("", cell).strip()
    negative = amount.startswith("(") and amount.endswith(")")
    amount = amount[1:-1].strip() if negative else amount
    if not NUMBER.fullmatch(amount):
        return None, unit
    value = Decimal(amount.replace(",", "").replace("−", "-"))
    return (-abs(value) if negative else value), unit


def metric_key(text):
    text = re.sub(r"\([^)]*\)", "", text)
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def cell_period(cell, document_period):
    if matches := list(PERIOD.finditer(cell)):
        if len(matches) != 1:
            return None
        year, quarter, other_quarter, other_year = matches[0].groups()
        year = year or other_year
        quarter = quarter or other_quarter
        year = year[-2:] if len(document_period) == 6 else year
        return f"FY{year}Q{quarter}"
    label = metric_key(cell)
    if label in {"current quarter", "this quarter"}:
        return document_period
    names = {"previous quarter": "QoQ", "prior quarter": "QoQ", "same quarter last year": "YoY"}
    return dict(_comparison_periods(document_period)).get(names.get(label))


def table_figures(content, document_period, page_context, facts):
    rows = [[cell.strip() for cell in row.split("|")] for row in content.splitlines() if row.strip()]
    if not rows:
        return
    basis_labels = {basis for row in rows for cell in row if (basis := heading_basis(cell))}
    context_lines = page_context.splitlines()
    if not basis_labels:
        basis_labels = {basis for line in context_lines if (basis := heading_basis(line))}
    if len(basis_labels) != 1:
        return
    basis = next(iter(basis_labels))
    if basis != facts[0].basis:
        return
    aliases = defaultdict(list)
    for fact in facts:
        for name in (metric_key(fact.metric), *ALIASES.get(fact.metric, ())):
            aliases[name].append(fact)
    headers = {}
    column_units = {}
    context_units = {unit for line in context_lines if heading_basis(line) and (unit := detected_unit(line))}
    table_unit = next(iter(context_units)) if len(context_units) == 1 else ""
    for row in rows:
        if len(row) == 1 or not any(row[1:]):
            table_unit = detected_unit(row[0]) or table_unit
            continue
        periods = {index: cell_period(cell, document_period) for index, cell in enumerate(row[1:], 1)
                   if not re.search(r"\b(?:growth|change|yoy|qoq|ytd)\b", cell, re.I)}
        if any(periods.values()):
            headers = {index: period for index, period in periods.items()
                       if period and list(periods.values()).count(period) == 1}
            column_units = {index: detected_unit(row[index]) for index in headers}
            table_unit = detected_unit(row[0]) or table_unit
            continue
        matching = aliases.get(metric_key(row[0]), ())
        if not matching:
            continue
        for index, target_period in headers.items():
            if not target_period or index >= len(row):
                continue
            value, cell_unit = figure_value(row[index])
            if value is None:
                continue
            unit = detected_unit(row[0]) or column_units[index] or table_unit
            if not (cell_unit == "inr" and unit.startswith("inr ")):
                unit = cell_unit or unit
            for fact in matching:
                if fact.period == target_period and unit and unit == unit_key(fact.unit):
                    yield fact, value


def find_conflicts(cursor, facts):
    if not facts:
        return ()
    cursor.execute("""
        SELECT t.period, t.doc_type, t.source_file, t.page_num, t.chunk_type, t.chunk_text
        FROM report_chunks t
        WHERE t.company = :company AND t.period >= :earliest_period
          AND (t.chunk_type = 'table' OR (t.chunk_type = 'text' AND (
            LOWER(DBMS_LOB.SUBSTR(t.chunk_text, 3000, 1)) LIKE '%(restated)%' OR EXISTS (
              SELECT 1 FROM report_chunks p
              WHERE p.company = t.company AND p.period = t.period
                AND p.doc_type = t.doc_type AND p.source_file = t.source_file
                AND p.page_num = t.page_num AND p.chunk_type = 'table'
          ))))
        ORDER BY t.period, t.source_file, t.page_num, t.chunk_id
    """, company=facts[0].company, earliest_period=min(fact.period for fact in facts), fetch_lobs=False)
    pages = defaultdict(lambda: {"table": [], "text": []})
    for period, doc_type, filename, page, kind, content in cursor:
        if content is not None:
            pages[period, doc_type, filename, page][kind].append(content.read() if hasattr(content, "read") else content)

    disagreeing = defaultdict(dict)
    for (period, _, filename, page), chunks in pages.items():
        page_context = "\n".join(chunks["text"]) if len(chunks["table"]) == 1 else ""
        figures = []
        for table in chunks["table"]:
            figures.extend(table_figures(table, period, page_context, facts))
        for text in chunks["text"]:
            for match in TEXT_RESTATEMENT.finditer(text):
                for fact in facts:
                    if (
                        fact.period == cell_period(match["period"], period)
                        and fact.basis == match["basis"].lower()
                        and metric_key(match["metric"]) in (metric_key(fact.metric), *ALIASES.get(fact.metric, ()))
                        and unit_key(fact.unit) == detected_unit(match["unit"])
                    ):
                        figures.append((fact, figure_value(match["amount"])[0]))
        for fact, value in figures:
            difference = abs(value - fact.value)
            if difference > abs(fact.value) * TOLERANCE:
                candidate = replace(fact, value=value, source=FactSource(filename, page=page))
                disagreeing[fact][candidate] = None
    return tuple(Conflict(fact, tuple(options)) for fact, options in disagreeing.items())


def reviewed_figures(cursor, facts, choices):
    with phase("Conflict Detector", chat_label="Conflict Detector · Checking PDF tables") as describe:
        conflicts = find_conflicts(cursor, tuple(dict.fromkeys(facts)))
        selected = {conflict: choices.get(conflict.choice_key) for conflict in conflicts}
        pending = tuple(conflict for conflict, index in selected.items()
                        if not isinstance(index, int) or not 0 <= index < len(conflict.options))
        describe(f"Found {len(conflicts)} conflicting fact-pack figures.")
    if pending:
        raise ReviewRequired(pending)
    return {conflict: conflict.options[index] for conflict, index in selected.items()}


def exclude_unresolved_comparisons(numbers, resolutions):
    flagged = {conflict.fact_pack for conflict, choice in resolutions.items() if choice == "flag_both"}
    return NumbersResult(
        tuple(fact for fact in numbers.facts if fact not in flagged),
        tuple(change for change in numbers.changes if change.current not in flagged and change.previous not in flagged),
        numbers.missing_metrics,
        tuple(fact for fact in numbers.comparison_facts if fact not in flagged),
    )
