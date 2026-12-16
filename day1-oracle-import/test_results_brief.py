"""Regression checks for brief fact-checking and analyst decisions."""

from unittest import TestCase
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from golden_fixtures import fixture_services
from results_brief import BriefDraft, Claim, build_brief, check_claims


QUESTION = "Write the FY27Q2 consolidated results brief for Sahyadri Cements."


class ResultsBriefTests(TestCase):
    def test_citations_numbers_and_partial_support_are_checked(self):
        heading = "Management outlook"
        supported = Claim(heading, "Management expects stable demand.", ("S1",))
        wrong_source = Claim(heading, supported.text, ("S8",))
        wrong_amount = Claim(heading, "Management expects revenue of 900 crore.", ("S1",))
        unsupported = Claim(heading, "Management expects higher prices.", ("S1",))
        complete = Mock(return_value='{"1":"supported","4":"partly supported"}')
        checked = check_claims(
            BriefDraft("Brief", (("Revenue", "₹100 crore", "S2"),)),
            [supported, wrong_source, wrong_amount, unsupported],
            [{"kind": "report", "excerpt": supported.text}, {"kind": "financial_fact", "value": "100"}],
            complete,
        )
        self.assertEqual(checked.claims, (supported,))
        self.assertEqual(list(complete.call_args.args[1]["sentences"]), ["1", "4"])
        self.assertEqual(len(checked.checks), 4)

    def test_unchecked_edit_cannot_be_approved_and_rejection_records_note(self):
        with fixture_services():
            app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=20).run()
            app.chat_input[0].set_value(QUESTION).run()
            pending = app.session_state["pending_brief_review"]
            outlook = next(claim for claim in pending["details"].brief.claims
                           if claim.section == "Management outlook")
            analyst = next(item for item in app.text_input if item.label == "Analyst name")
            analyst.set_value("Test Analyst")
            edit = next(item for item in app.text_area if item.label == "Management outlook")
            edit.set_value(f"Management expects demand to double. [{outlook.citations[0]}]")
            next(button for button in app.button if button.label == "Approve brief").click().run()
            self.assertTrue(any("Check your edits" in item.value for item in app.error))
            self.assertFalse(app.session_state["messages"])

            next(button for button in app.button if button.label == "Check edits").click().run()
            reviewed = app.session_state["pending_brief_review"]["details"].brief
            self.assertFalse(any("double" in claim.text for claim in reviewed.claims))
            self.assertTrue(any("double" in claim.text and result != "Supported"
                                for claim, result in reviewed.checks))

            next(item for item in app.text_input if item.label == "Rejection note").set_value("Needs analyst review.")
            next(button for button in app.button if button.label == "Reject brief").click().run()
            self.assertNotIn("pending_brief_review", app.session_state)
            self.assertIn("Rejected by Test Analyst", app.session_state["messages"][-1][2])
            self.assertIn("Needs analyst review.", app.session_state["messages"][-1][2])

    def test_writer_revises_once_using_the_fact_check_report(self):
        complete = Mock(side_effect=[
            '{"claims":[{"section":"Management outlook","text":"Demand will double.","citations":["S1"]}]}',
            '{"1":"unsupported"}',
            '{"claims":[{"section":"Management outlook","text":"Management expects stable demand.",'
            '"citations":["S1"]}]}',
            '{"1":"supported"}',
        ])
        brief = build_brief(
            {"company": "Example", "period": "FY27Q2", "basis": "consolidated"},
            [("Revenue", "₹100 crore", "S2")],
            [{"kind": "report", "excerpt": "Management expects stable demand."},
             {"kind": "financial_fact", "value": "100"}],
            complete,
        )
        self.assertEqual(complete.call_count, 4)
        self.assertIn("Demand will double.", complete.call_args_list[2].args[1]["revision"][0]["claim"])
        self.assertNotIn("double", brief.render())
        self.assertIn("Management expects stable demand. [S1]", brief.render())
