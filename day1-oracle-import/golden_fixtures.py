"""Offline data and inference fixtures for the golden Streamlit tests."""

from contextlib import contextmanager
import csv
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from fact_checker import CITATION_GROUP, split_sentences
import research_desk as ui


class FixtureCursor(sqlite3.Cursor):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def execute(self, sql, parameters=(), *, fetch_decimals=False, fetch_lobs=None, **binds):
        if sql.startswith("LOCK TABLE fin_facts"):
            return super().execute("SELECT 1")
        sql = sql.replace("DBMS_LOB.SUBSTR", "lob_substr").replace("FROM dual", "")
        return super().execute(sql, binds or parameters)

    def executemany(self, sql, parameters):
        return super().executemany(sql, (tuple(str(value) if isinstance(value, Decimal) else value for value in row)
                                        for row in parameters))


class FixtureConnection(sqlite3.Connection):
    def cursor(self):
        return super().cursor(FixtureCursor)


@contextmanager
def fixture_services():
    files = Path(__file__).parent
    db = sqlite3.connect(":memory:", factory=FixtureConnection, check_same_thread=False)
    db.create_function("lob_substr", 3, lambda text, count, start: text[start - 1:start - 1 + count])
    try:
        for table in ("FIN_FACTS", "REPORT_CHUNKS"):
            with (files / f"{table}.csv").open(newline="", encoding="utf-8") as handle:
                reader = csv.reader(handle)
                columns = next(reader)
                extra = ", chunk_id INTEGER PRIMARY KEY, embedding BLOB" if table == "REPORT_CHUNKS" else ""
                schema = ", ".join(f"{column} {'INTEGER' if column.endswith(('_ROW', '_NUM')) else 'TEXT'}"
                                   for column in columns)
                db.execute(f"CREATE TABLE {table} ({schema}{extra})")
                marks = ", ".join("?" for _ in columns)
                db.executemany(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})", reader)
        # One verified row from the supplemental dataset keeps the offline fixture self-contained.
        db.execute("INSERT INTO fin_facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            "Aster Vale Energy", "FY27Q2", "consolidated", "revenue", "1141.4",
            "INR crore", "FIN_FACTS.csv", "FIN_FACTS", 142,
        ))
        ui.library.clear()
        with (patch.object(ui, "database", return_value=db),
              patch.object(ui, "inference_client", return_value=object()),
              patch.object(ui, "complete_chat", side_effect=fixture_completion),
              patch.dict(ui.environ, {"OCI_GENAI_COMPARTMENT_OCID": "local-fixture"})):
            yield db
    finally:
        ui.library.clear()
        db.close()


def fixture_completion(_client, _compartment, _instructions, payload, *, json_mode=False, max_tokens=900):
    """Simulate routing and grading, and quote retrieved passages with their supplied IDs."""
    if "companies" in payload and "evidence" not in payload:
        return json.dumps({"action": "direct", "reason": "The fixture question has a specific target.",
                           "clarification": ""})
    if payload.get("operation") == "brief_write":
        planned = (
            ("What drove the quarter", "Volumes improved with construction activity."),
            ("Management outlook", "Management expects stable demand through the second half."),
            ("Watch-points", "Management noted execution, cost and customer concentration risks."),
        )
        claims = []
        for section, sentence in planned:
            for source_id, row in payload["evidence"].items():
                if sentence.rstrip(".").lower() in row["excerpt"].lower():
                    claims.append({"section": section, "text": sentence, "citations": [source_id]})
                    break
        return json.dumps({"claims": claims})
    if json_mode and "sentences" in payload:
        evidence = payload["evidence"]

        def supported(item):
            claim = " ".join(CITATION_GROUP.sub("", item["sentence"]).split()).rstrip(".").lower()
            return bool(claim) and any(
                claim in " ".join(evidence[source_id]["excerpt"].split()).lower()
                for source_id in item["source_ids"]
            )

        return json.dumps({
            key: "supported" if supported(item) else "unsupported"
            for key, item in payload["sentences"].items()
        })
    company = payload["company"]

    def matches(row):
        if row["kind"] == "financial_fact":
            return company != "Nimbus Software"
        text = row["excerpt"].lower()
        if company == "Arcadia Infotech":
            return "subcontractor costs and bench investment" in text
        return company == "Sahyadri Cements" and "expects stable demand" in text

    evidence = payload["evidence"]
    if json_mode:
        grades = {f"S{i}": "direct" if matches(row) else "irrelevant"
                  for i, row in enumerate(evidence, 1)}
        enough = "direct" in grades.values()
        return json.dumps({"sufficient": enough, "source_grades": grades, "search_query": "",
                           "missing_evidence": "" if enough else "The requested information was not found."})
    return "\n\n".join(
        f"{sentence} [{source_id}]"
        for source_id, row in evidence.items() if matches(row)
        for sentence in split_sentences(" ".join(row["excerpt"].split()))
    )
