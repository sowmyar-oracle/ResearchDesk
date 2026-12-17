"""Exercise the LangGraph pauses through the existing Streamlit chat."""

from unittest import TestCase
from unittest.mock import patch

from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from golden_fixtures import fixture_services
import research_desk as ui


class ResearchGraphTests(TestCase):
    def setUp(self):
        services = fixture_services()
        services.__enter__()
        self.addCleanup(services.__exit__, None, None, None)
        self.app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=30).run()

    def assert_waiting_for(self, thread, kind):
        graph = self.app.session_state["research_graph"]
        snapshot = graph.get_state({"configurable": {"thread_id": thread}})
        self.assertEqual([pause.value["kind"] for pause in snapshot.interrupts], [kind])
        return graph

    def assert_progress_paused(self, reason):
        self.assertTrue(any(f"Agent progress · Paused: {reason}" == panel.label for panel in self.app.expander))

    def test_clarification_resumes_the_same_question(self):
        self.app.chat_input[0].set_value("What was Deccan Cement's consolidated revenue?").run()
        thread = self.app.session_state["pending_research_thread"]
        graph = self.assert_waiting_for(thread, "clarification")
        self.assert_progress_paused("Waiting for clarification")
        _, _, _, _, details = self.app.session_state["messages"][-1]
        self.assertEqual([node.label for node in details.workflow.nodes], ["Research Lead", "Clarification"])
        self.app.chat_input[0].set_value("FY27Q2").run()
        self.assertFalse(self.app.error or self.app.exception)
        self.assertNotIn("pending_research_thread", self.app.session_state)
        _, _, answer, _, details = self.app.session_state["messages"][-1]
        self.assertIn("₹2,184 crore", answer)
        self.assertEqual([node.label for node in details.workflow.nodes[:2]],
                         ["Resuming clarification", "Research Lead"])
        self.assertFalse(any("Paused:" in panel.label for panel in self.app.expander))
        self.assertEqual(graph.get_state({"configurable": {"thread_id": thread}}).values, {})

    def test_company_list_replaces_pending_clarification_and_returns_all_names(self):
        companies = ["Deccan Cement", *(f"Example Company {i}" for i in range(1, 11))]
        coverage = [(name, "FY27Q2") for name in reversed(companies)]
        coverage.append(("Deccan Cement", "FY27Q1"))
        with (patch.object(ui, "library", return_value=(coverage, (0, 0, 0))),
              patch.object(ui, "classify_query") as classify,
              patch.object(ui.ResearchRun, "prepare") as prepare):
            self.app.chat_input[0].set_value("What was Deccan Cement's consolidated revenue?").run()
            thread = self.app.session_state["pending_research_thread"]
            graph = self.assert_waiting_for(thread, "clarification")

            for prompt in (
                "what are the list of companies in this application?",
                "List down all company names",
                "Which companies are available in this app?",
            ):
                with self.subTest(prompt=prompt):
                    self.app.chat_input[0].set_value(prompt).run()
                    self.assertFalse(self.app.error or self.app.exception)
                    self.assertNotIn("pending_research_thread", self.app.session_state)
                    _, _, answer, sources, details = self.app.session_state["messages"][-1]
                    self.assertEqual(answer.splitlines(), [f"- {name}" for name in sorted(companies)])
                    self.assertEqual(sources, [])
                    self.assertEqual([node.label for node in details.workflow.nodes], ["Research Lead"])

        self.assertEqual(graph.get_state({"configurable": {"thread_id": thread}}).values, {})
        classify.assert_not_called()
        prepare.assert_not_called()

    def test_conflict_can_be_cancelled_without_publishing_a_reply(self):
        self.app.chat_input[0].set_value("What was Deccan Cement's FY27Q1 consolidated revenue?").run()
        thread = self.app.session_state["pending_conflict_review"]["thread"]
        graph = self.assert_waiting_for(thread, "conflict")
        self.assert_progress_paused("Waiting for your figure choice")
        next(button for button in self.app.button if button.label == "Cancel request").click().run()
        self.assertNotIn("pending_conflict_review", self.app.session_state)
        self.assertFalse(self.app.session_state["messages"])
        self.assertEqual(graph.get_state({"configurable": {"thread_id": thread}}).values, {})

    def test_conflict_form_is_cleared_before_resuming_the_graph(self):
        self.app.chat_input[0].set_value("What was Deccan Cement's FY27Q1 consolidated revenue?").run()
        review = self.app.session_state["pending_conflict_review"]
        self.app.radio[0].set_value(review["conflicts"][0].pdf_figures[0])
        events = []
        form_slot = None
        render_form, empty, run = ui.show_conflict_review, DeltaGenerator.empty, ui.run_graph

        def capture_form(pending, slot):
            nonlocal form_slot
            form_slot = slot
            return render_form(pending, slot)

        def capture_empty(container):
            if container is form_slot:
                events.append("form cleared")
            return empty(container)

        def capture_resume(*args, **kwargs):
            events.append("graph resumed")
            return run(*args, **kwargs)

        with (patch.object(ui, "show_conflict_review", side_effect=capture_form),
              patch.object(DeltaGenerator, "empty", autospec=True, side_effect=capture_empty),
              patch.object(ui, "run_graph", side_effect=capture_resume)):
            next(button for button in self.app.button if button.label == "Continue report").click().run()
        self.assertFalse(self.app.error or self.app.exception)
        self.assertEqual(events, ["form cleared", "graph resumed"])
        self.assertNotIn("pending_conflict_review", self.app.session_state)
        self.assertIn("₹2,031 crore", self.app.session_state["messages"][-1][2])

    def test_conflict_form_returns_when_resuming_fails(self):
        self.app.chat_input[0].set_value("What was Deccan Cement's FY27Q1 consolidated revenue?").run()
        review = self.app.session_state["pending_conflict_review"]
        self.app.radio[0].set_value(review["conflicts"][0].pdf_figures[0])
        with patch.object(ui, "run_graph", side_effect=RuntimeError("Temporary research error")):
            next(button for button in self.app.button if button.label == "Continue report").click().run()
        self.assertTrue(any("Temporary research error" in error.value for error in self.app.error))
        self.assertTrue(self.app.radio)
        self.assertFalse(self.app.session_state["messages"])

        self.app.radio[0].set_value(review["conflicts"][0].pdf_figures[0])
        next(button for button in self.app.button if button.label == "Continue report").click().run()
        self.assertFalse(self.app.error or self.app.exception)
        self.assertNotIn("pending_conflict_review", self.app.session_state)

    def test_active_nodes_and_analyst_signoff_are_visible_in_the_progress_panel(self):
        active = set()
        render = ui.LiveAgentProgress.show_task

        def record_active(panel, step):
            if step.state == "running":
                active.add(step.label)
            return render(panel, step)

        with patch.object(ui.LiveAgentProgress, "show_task", autospec=True, side_effect=record_active):
            self.app.chat_input[0].set_value("Write the FY27Q2 consolidated results brief for Sahyadri Cements.").run()
        self.assertFalse(self.app.error or self.app.exception)
        self.assertTrue({"Research Lead", "Numbers Agent", "Document Librarian", "Analyst sign-off"} <= active)
        self.assert_progress_paused("Waiting for analyst sign-off")
        next(item for item in self.app.text_input if item.label == "Analyst name").set_value("Test Analyst")
        next(button for button in self.app.button if button.label == "Approve brief").click().run()
        self.assertFalse(self.app.error or self.app.exception)
        self.assertFalse(any("Paused:" in panel.label for panel in self.app.expander))
        _, _, answer, _, details = self.app.session_state["messages"][-1]
        self.assertIn("Approved by Test Analyst", answer)
        self.assertEqual([(node.label, node.state) for node in details.workflow.nodes if node.label == "Analyst sign-off"],
                         [("Analyst sign-off", "complete")])
