"""Verify Excel fact import and the source citations used in chat."""

from decimal import Decimal
from io import BytesIO
from unittest import TestCase

from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from excel_fact_pack import read_fact_pack
from golden_fixtures import fixture_services


def workbook_bytes(company, rows, *, format_percent=False):
    book = Workbook()
    sheet = book.active
    sheet.title = "P&L"
    sheet.append([f"{company} | P&L | Test fact pack"])
    sheet.append(["Metric", "Basis", "Unit", "FY27Q1", "FY27Q2"])
    for row in rows:
        sheet.append(row)
    if format_percent:
        sheet["E3"].number_format = "0.0%"
    with BytesIO() as stream:
        book.save(stream)
        return stream.getvalue()


class ExcelFactPackTests(TestCase):
    def test_percentages_and_blank_quarters_preserve_excel_provenance(self):
        content = workbook_bytes("Test Holdings", [
            ["ebitda_margin", "Consolidated", "%", None, 0.214],
        ], format_percent=True)
        pack = read_fact_pack(content, "test_fact_pack.xlsx")
        fact, = pack.facts
        self.assertEqual((fact.company, fact.basis, fact.period), ("Test Holdings", "consolidated", "FY27Q2"))
        self.assertEqual(fact.value, Decimal("21.4"))
        self.assertEqual(fact.source.citation, "test_fact_pack.xlsx, P&L, row 3")

    def test_formula_cell_requires_saved_values(self):
        content = workbook_bytes("Test Holdings", [["revenue", "consolidated", "INR crore", 150, "=D3*2"]])
        with self.assertRaisesRegex(ValueError, "formulas"):
            read_fact_pack(content, "formula.xlsx")

    def test_upload_adds_citable_facts_and_skips_a_repeat(self):
        content = workbook_bytes("Test Holdings", [["revenue", "consolidated", "INR crore", None, 765.4]])
        with fixture_services() as db:
            app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=30).run()
            for expected in ("Imported 1 fact for Test Holdings", "Skipped 1 already in the library"):
                upload = next(widget for widget in app.file_uploader if widget.label == "Excel fact pack")
                upload.set_value(("test_fact_pack.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                next(button for button in app.button if button.label == "Import fact pack").click().run()
                self.assertFalse(app.exception or app.error)
                self.assertTrue(any(expected in message.value for message in app.success))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM fin_facts WHERE company='Test Holdings'").fetchone(), (1,))
            app.chat_input[0].set_value("What was Test Holdings’s FY27Q2 consolidated revenue?").run()
            self.assertFalse(app.exception or app.error)
            _, _, answer, sources, _ = app.session_state["messages"][-1]
            self.assertIn("₹765.4 crore", answer)
            self.assertEqual(sources[0]["label"], "test_fact_pack.xlsx, P&L, row 3")

    def test_conflicting_workbook_does_not_insert_other_rows(self):
        content = workbook_bytes("deccan cement", [
            ["new_test_metric", "consolidated", "INR crore", None, 90],
            ["revenue", "consolidated", "INR crore", None, 9999],
        ])
        with fixture_services() as db:
            app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=30).run()
            upload = next(widget for widget in app.file_uploader if widget.label == "Excel fact pack")
            upload.set_value(("conflict.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
            next(button for button in app.button if button.label == "Import fact pack").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any("different value or unit" in message.value for message in app.error))
            self.assertIsNone(db.execute("SELECT value FROM fin_facts WHERE metric='new_test_metric'").fetchone())
            value, = db.execute("""
                SELECT value FROM fin_facts
                WHERE company='Deccan Cement' AND period='FY27Q2' AND basis='consolidated' AND metric='revenue'
            """).fetchone()
            self.assertEqual(Decimal(value), Decimal("2184"))
