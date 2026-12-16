"""Structured fact lookups and deterministic financial comparisons."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Literal

from oracledb import Cursor


@dataclass(frozen=True)
class FactSource:
    filename: str | None
    sheet: str | None = None
    row: int | None = None
    page: int | None = None

    @property
    def citation(self) -> str:
        parts = [self.filename or "FIN_FACTS"]
        if self.sheet:
            parts.append(self.sheet)
        if self.row is not None:
            parts.append(f"row {self.row}")
        if self.page is not None:
            parts.append(f"page {self.page}")
        return ", ".join(parts)


@dataclass(frozen=True)
class Fact:
    company: str
    period: str
    basis: str
    metric: str
    value: Decimal
    unit: str | None
    source: FactSource


@dataclass(frozen=True)
class MetricChange:
    comparison: Literal["QoQ", "YoY"]
    current: Fact
    previous: Fact
    value: Decimal
    unit: Literal["%", "percentage points"]


@dataclass(frozen=True)
class NumbersResult:
    facts: tuple[Fact, ...]
    changes: tuple[MetricChange, ...]
    missing_metrics: tuple[str, ...]
    comparison_facts: tuple[Fact, ...] = ()


def _read_facts(
    cursor: Cursor,
    company: str,
    basis: str,
    periods: tuple[str, ...],
    metrics: tuple[str, ...] | None,
) -> dict[tuple[str, str], Fact]:
    if metrics == ():
        return {}

    params = {"company": company, "basis": basis}
    period_params = {f"period{i}": period for i, period in enumerate(periods)}
    params.update(period_params)
    period_binds = ", ".join(f":{name}" for name in period_params)
    query = f"""
        SELECT period, metric, value, unit, source_file, source_sheet, source_row
        FROM fin_facts
        WHERE company = :company AND basis = :basis
          AND period IN ({period_binds}) AND value IS NOT NULL
    """
    if metrics is not None:
        metric_params = {f"metric{i}": metric for i, metric in enumerate(metrics)}
        params.update(metric_params)
        metric_binds = ", ".join(f":{name}" for name in metric_params)
        query += f" AND metric IN ({metric_binds})"
    cursor.execute(query, params, fetch_decimals=True)
    return {
        (period, metric): Fact(
            company, period, basis, metric, Decimal(value), unit,
            FactSource(filename, sheet, int(row) if row is not None else None),
        )
        for period, metric, value, unit, filename, sheet, row in cursor
    }


def get_metric(
    cursor: Cursor, company: str, metric: str, period: str, basis: str = "consolidated",
) -> Fact | None:
    """Look up one exact metric with its source citation."""
    period = period.strip().upper()
    metric = "_".join(metric.lower().split())
    return _read_facts(cursor, company, basis.lower(), (period,), (metric,)).get((period, metric))


def _comparison_periods(period: str) -> tuple[tuple[Literal["QoQ", "YoY"], str], ...]:
    match = re.fullmatch(r"FY(\d{2}|\d{4})Q([1-4])", period)
    if match is None:
        return ()
    year, quarter = match.groups()
    prior_year = f"{(int(year) - 1) % (10 ** len(year)):0{len(year)}d}"
    previous = f"FY{prior_year}Q4" if quarter == "1" else f"FY{year}Q{int(quarter) - 1}"
    return (("QoQ", previous), ("YoY", f"FY{prior_year}Q{quarter}"))


def run_numbers_agent(
    cursor: Cursor,
    company: str,
    period: str,
    basis: str = "consolidated",
    *,
    metrics: Sequence[str] | None = None,
    overrides: Sequence[Fact] = (),
) -> NumbersResult:
    """Return current facts and available comparisons for a resolved question.

    Pass canonical metric keys from the Research Lead, or omit metrics for all
    current facts. Approved overrides may supply a replacement value and its
    citation for the current or a comparison period.
    """
    period = period.strip().upper()
    basis = basis.lower()
    requested = None if metrics is None else tuple(dict.fromkeys(
        "_".join(metric.lower().split()) for metric in metrics
    ))
    comparisons = _comparison_periods(period)
    periods = (period, *(other_period for _, other_period in comparisons))
    by_period = _read_facts(cursor, company, basis, periods, requested)

    for override in overrides:
        if override.company == company and override.basis == basis and override.period in periods:
            if requested is None or override.metric in requested:
                by_period[override.period, override.metric] = override

    facts = tuple(fact for (fact_period, _), fact in sorted(by_period.items()) if fact_period == period)
    changes = []
    for fact in facts:
        for name, previous_period in comparisons:
            previous = by_period.get((previous_period, fact.metric))
            if previous is None or previous.unit != fact.unit:
                continue
            difference = fact.value - previous.value
            if fact.unit == "%":
                changes.append(MetricChange(name, fact, previous, round(difference, 1), "percentage points"))
            elif previous.value != 0:
                growth = round(difference / previous.value * 100, 1)
                changes.append(MetricChange(name, fact, previous, growth, "%"))

    missing = tuple(metric for metric in requested or () if (period, metric) not in by_period)
    comparison_facts = tuple(
        fact for (fact_period, _), fact in sorted(by_period.items()) if fact_period != period
    )
    return NumbersResult(facts, tuple(changes), missing, comparison_facts)
