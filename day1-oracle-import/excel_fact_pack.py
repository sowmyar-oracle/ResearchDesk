"""Read Research Desk Excel fact packs and insert validated facts into Oracle."""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from numbers_agent import Fact, FactSource


UPLOAD_LIMIT_MB = 10
MAX_UNCOMPRESSED_BYTES = 40 * 1024 * 1024
MAX_SHEET_ROWS = 10_000
MAX_SHEET_COLUMNS = 128
FACT_SHEETS = {"p&l", "segments", "kpis"}
PERIOD = re.compile(r"FY(\d{4}|\d{2})Q([1-4])", re.I)
METRIC = re.compile(r"[a-z][a-z0-9_]{0,39}")
PERCENT_FORMAT = re.compile(r'"[^"]*"|\\.|%')


@dataclass(frozen=True)
class FactPack:
    company: str
    facts: tuple[Fact, ...]


@dataclass(frozen=True)
class ImportResult:
    company: str
    inserted: int
    existing: int


def text_value(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def quarterly_period(value):
    match = PERIOD.fullmatch(text_value(value))
    return f"FY{match[1][-2:]}Q{match[2]}" if match else ""


def sheet_rows(sheet, filename):
    # Read actual cells even when a writer omits or misstates the worksheet dimensions.
    sheet.reset_dimensions()
    cells = sheet.iter_rows()
    title = next(cells, ())
    title_text = text_value(title[0].value) if title else ""
    company, separator, description = title_text.partition("|")
    company = company.strip()
    if not separator or not description.strip() or not company or len(company.encode()) > 60:
        raise ValueError(f"{sheet.title}, row 1: use a title starting with the company name followed by |.")

    headers = [text_value(cell.value) for cell in next(cells, ())]
    while headers and not headers[-1]:
        headers.pop()
    periods = tuple(quarterly_period(header) for header in headers[3:])
    if ([header.lower() for header in headers[:3]] != ["metric", "basis", "unit"]
            or not periods or not all(periods) or len(set(periods)) != len(periods)
            or len(headers) > MAX_SHEET_COLUMNS):
        raise ValueError(f"{sheet.title}, row 2: use Metric, Basis, Unit and unique fiscal quarter columns (e.g. FY27Q2).")

    for row_number, row in enumerate(cells, 3):
        location = f"{sheet.title}, row {row_number}"
        if row_number > MAX_SHEET_ROWS or len(row) > MAX_SHEET_COLUMNS:
            raise ValueError(f"{sheet.title} exceeds the fact-pack worksheet size limit.")
        if not any(cell.value is not None for cell in row):
            continue
        if any(cell.data_type in {"f", "e"} for cell in row if cell.value is not None):
            raise ValueError(f"{location}: use saved numeric values and remove formulas or Excel errors.")
        if any(cell.value is not None for cell in row[len(headers):]):
            raise ValueError(f"{location}: values appear outside the quarter columns.")
        fields = [text_value(cell.value) for cell in row[:3]]
        if len(fields) < 3:
            raise ValueError(f"{location}: enter the metric, reporting basis, and unit.")
        metric, basis, unit = fields[0].lower(), fields[1].casefold(), fields[2]
        if not METRIC.fullmatch(metric) or basis not in {"consolidated", "standalone"} or not unit or len(unit.encode()) > 30:
            raise ValueError(f"{location}: enter a metric such as ebitda_margin, a reporting basis, and a unit.")
        for period, cell in zip(periods, row[3:]):
            value = cell.value
            if value is None:
                continue
            if type(value) not in {int, float, Decimal}:
                raise ValueError(f"{location}, {period}: enter a numeric cell.")
            amount = Decimal(str(value))
            if not amount.is_finite():
                raise ValueError(f"{location}, {period}: enter a finite number.")
            if "%" in PERCENT_FORMAT.findall(cell.number_format or ""):
                if unit != "%":
                    raise ValueError(f"{location}, {period}: Excel percentage cells must use the % unit.")
                amount *= 100
            yield Fact(company, period, basis, metric, amount, unit, FactSource(filename, sheet.title, row_number))


def read_fact_pack(content, source_name):
    filename = PurePosixPath(source_name.replace("\\", "/")).name
    if not filename.lower().endswith(".xlsx") or len(filename.encode()) > 120:
        raise ValueError("Choose an .xlsx workbook with a filename that fits in 120 bytes.")
    if len(content) > UPLOAD_LIMIT_MB * 1024 * 1024:
        raise ValueError(f"Choose a workbook no larger than {UPLOAD_LIMIT_MB} MB.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("The workbook is too large when expanded.")
        book = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise ValueError("The file could not be opened as an Excel workbook.") from exc
    try:
        facts = {}
        company = ""
        for sheet in book.worksheets:
            if sheet.title.casefold() not in FACT_SHEETS:
                continue
            for fact in sheet_rows(sheet, filename):
                if company and company.casefold() != fact.company.casefold():
                    raise ValueError("Every fact sheet in a workbook must belong to the same company.")
                company = company or fact.company
                key = (fact.period, fact.basis, fact.metric)
                if key in facts:
                    raise ValueError(f"{fact.source.citation}: duplicate fact for {' / '.join(key)}.")
                facts[key] = fact
        if not facts:
            raise ValueError("No facts found. Use the Research Desk P&L, Segments, or KPIs worksheet layout.")
        return FactPack(company, tuple(facts.values()))
    finally:
        book.close()


def insert_fact_pack(cursor, pack):
    """Validate existing keys before inserting. The caller owns the transaction."""
    cursor.execute("LOCK TABLE fin_facts IN SHARE ROW EXCLUSIVE MODE WAIT 5")
    cursor.execute("""
        SELECT company FROM (
            SELECT company FROM fin_facts UNION SELECT company FROM report_chunks
        ) WHERE LOWER(company) = LOWER(:company)
    """, company=pack.company)
    company_names = [company for (company,) in cursor]
    if len(company_names) > 1:
        raise ValueError("The indexed library has multiple spellings for this company. Use a consistent company name.")
    company = company_names[0] if company_names else pack.company

    cursor.execute("""
        SELECT period, basis, metric, value, unit FROM fin_facts WHERE company = :company
    """, company=company, fetch_decimals=True)
    current = {(period, basis, metric): (Decimal(value) if value is not None else None, unit)
               for period, basis, metric, value, unit in cursor}
    inserts = []
    for fact in pack.facts:
        key = (fact.period, fact.basis, fact.metric)
        if key in current:
            if current[key] != (fact.value, fact.unit):
                raise ValueError(f"{fact.source.citation}: the library already has a different value or unit for "
                                 f"{company} / {' / '.join(key)}. No facts were imported.")
            continue
        inserts.append((company, *key, fact.value, fact.unit, fact.source.filename, fact.source.sheet, fact.source.row))
    if inserts:
        cursor.executemany("""
            INSERT INTO fin_facts (company, period, basis, metric, value, unit, source_file, source_sheet, source_row)
            VALUES (:1, :2, :3, :4, :5, :6, :7, :8, :9)
        """, inserts)
    return ImportResult(company, len(inserts), len(pack.facts) - len(inserts))
