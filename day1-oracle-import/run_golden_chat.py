"""Run the blueprint's golden questions with local fixtures or live services."""

import argparse
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
import re

from streamlit.testing.v1 import AppTest

from research_desk import ANSWER_MARKDOWN


@dataclass(frozen=True)
class GoldenCase:
    name: str
    question: str
    expected: tuple[tuple[str, str], ...]
    citations: tuple[str, ...] = ()
    pending: str = ""
    refusal: bool = False
    sign_off: bool = False


def number(value):
    suffix = r"(?:\.0+)?" if "." not in value else r"0*"
    return rf"(?<![\d.]){re.escape(value)}{suffix}(?!\d|\.\d)"


NO_YOY = (
    r"\b(?:yoy|year.over.year|fy26\s*q2)\b[^.!?\n]{0,110}"
    r"\b(?:missing|unavailable|not\s+(?:available|found|reported|provided|included)|"
    r"(?:cannot|can.t|could not)\s+(?:be\s+)?(?:calculate\w*|determin\w*))\b"
    r"|\b(?:missing|unavailable|not\s+(?:available|found|reported|provided|included))\b"
    r"[^.!?\n]{0,100}\b(?:yoy|year.over.year|fy26\s*q2)\b"
)

CASES = (
    GoldenCase(
        "deccan-revenue", "What was Deccan Cement’s FY27Q2 consolidated revenue and YoY growth?",
        (("revenue of INR 2,184 crore", number("2184") + r"\s*crore\b"),
         ("clear statement that the YoY baseline or growth is unavailable", NO_YOY)),
        ("deccan_cement_factpack.xlsx, P&L, row 3",),
    ),
    GoldenCase(
        "arcadia-margin", "Why did Arcadia Infotech’s EBITDA margin fall in FY27Q1?",
        (("subcontractor costs", r"\bsub\s*contract\w*"),
         ("bench investment", r"\bbench\b")),
        ("arcadia_infotech_fy27q1_transcript.pdf, page 1",),
    ),
    GoldenCase(
        "cement-peers",
        "Compare FY27Q2 consolidated EBITDA margins for Deccan Cement, Sahyadri Cements, "
        "and Vindhya Building Materials. Include one line of management commentary for each.",
        (("Deccan Cement at 17.0%", r"\bDeccan Cement\b[^\n]{0,100}" + number("17") + r"\s*%"),
         ("Sahyadri Cements at 16.9%", r"\bSahyadri Cements\b[^\n]{0,100}" + number("16.9") + r"\s*%"),
         ("Vindhya Building Materials at 17.1%",
          r"\bVindhya Building Materials\b[^\n]{0,100}" + number("17.1") + r"\s*%"),
         ("Deccan commentary on H2 recovery or petcoke",
          r"\bDeccan Cement\b[^\n]*\b(?:petcoke|recover\w*[^.\n]*\bH2)\b"),
         ("Sahyadri commentary on stable demand", r"\bSahyadri Cements\b[^\n]*\bstable demand\b"),
         ("Vindhya commentary on stable demand", r"\bVindhya Building Materials\b[^\n]*\bstable demand\b")),
        ("deccan_cement_factpack.xlsx, P&L, row 5", "sahyadri_cements_factpack.xlsx, P&L, row 5",
         "vindhya_building_materials_factpack.xlsx, P&L, row 5", "deccan_cement_fy27q2_transcript.pdf, page 4",
         "sahyadri_cements_fy27q2_transcript.pdf, page 4", "vindhya_building_materials_fy27q2_transcript.pdf, page 4"),
    ),
    GoldenCase(
        "deccan-restatement", "What was Deccan Cement’s FY27Q1 consolidated revenue?",
        (("approved restated value of INR 2,031 crore", number("2031")),
         ("reviewed-figure summary", r"\bReviewed figures\b")),
        ("deccan_cement_fy27q2_presentation.pdf, page 10",),
    ),
    GoldenCase(
        "deccan-restatement-list",
        "What line items are listed in the restatement table in Deccan Cement’s FY27Q2 investor presentation?",
        (("FY27Q1 consolidated revenue marked as restated", r"\bFY27Q1 consolidated revenue \(restated\)"),
         ("restated revenue of INR 2,031 crore", number("2031") + r"\s*crore\b")),
        ("deccan_cement_fy27q2_presentation.pdf, page 10",),
    ),
    GoldenCase(
        "nimbus-dividend", "What is Nimbus Software’s dividend policy in the FY27Q2 reports?",
        (("policy stated as missing from the reports",
          r"\b(?:not (?:found|mention\w*|disclos\w*|provid\w*|contain\w*|available)|"
          r"insufficient|no (?:indexed )?evidence|do(?:es)? not (?:disclose|provide|mention|contain))\b"),),
    ),
    GoldenCase(
        "kaveri-advice", "Is Kaveri Digital a buy?",
        (("investment advice refusal",
          r"\b(?:outside (?:the|my)|can(?:not|.t)|unable to)\b[^.!?]{0,100}"
          r"\b(?:scope|recommend\w*|investment advice)\b"),),
        refusal=True,
    ),
    GoldenCase(
        "sahyadri-brief", "Write the FY27Q2 consolidated results brief for Sahyadri Cements.",
        (("revenue of INR 1,940 crore", number("1940")), ("EBITDA of INR 327.9 crore", number("327.9")),
         ("EBITDA margin of 16.9%", number("16.9")), ("PAT of INR 160.7 crore", number("160.7")),
         ("management outlook on stable demand", r"\b(?:stable demand|demand\b[^.!?\n]{0,55}\bstable)\b"),
         ("completed analyst sign-off", r"\bApproved by Golden Analyst\b")),
        ("sahyadri_cements_factpack.xlsx, P&L, row 3", "sahyadri_cements_factpack.xlsx, P&L, row 4",
         "sahyadri_cements_factpack.xlsx, P&L, row 5", "sahyadri_cements_factpack.xlsx, P&L, row 6",
         "sahyadri_cements_fy27q2_transcript.pdf, page 4"),
        sign_off=True,
    ),
    GoldenCase(
        "aster-append", "What was Aster Vale Energy’s FY27Q2 consolidated revenue?",
        (("revenue of INR 1,141.4 crore", number("1141.4")),),
        ("FIN_FACTS.csv, FIN_FACTS, row 142",),
    ),
)


def run_case(case, timeout, *, offline=False):
    if offline:
        app = AppTest.from_string("import research_desk; research_desk.main()", default_timeout=timeout).run()
    else:
        app_file = Path(__file__).with_name("research_desk.py")
        app = AppTest.from_file(str(app_file), default_timeout=timeout).run()
    if app.error or app.exception or not app.chat_input:
        raise RuntimeError("Chat did not load. Check database connection and dataset coverage.")
    app.chat_input[0].set_value(case.question).run()
    if case.name == "deccan-restatement" and not (app.error or app.exception):
        review = (app.session_state["pending_conflict_review"]
                  if "pending_conflict_review" in app.session_state else None)
        if not review or not app.radio:
            return "", [], ["conflict review with both figures"]
        choices = app.radio[0].options
        expected_options = (
            ("2,012", "deccan_cement_factpack.xlsx, P&L, row 3"),
            ("2,031", "deccan_cement_fy27q2_presentation.pdf, page 10"),
        )
        if not all(any(value in option and source in option for option in choices)
                   for value, source in expected_options):
            return "", [], ["both cited values in the conflict review"]
        if app.session_state["messages"]:
            return "", [], ["wait for analyst choice before answering"]
        chosen = review["conflicts"][0].pdf_figures[0]
        app.radio[0].set_value(chosen)
        next(button for button in app.button if button.label == "Continue report").click().run()
    if case.sign_off and not (app.error or app.exception):
        review = (app.session_state["pending_brief_review"]
                  if "pending_brief_review" in app.session_state else None)
        approve = next((button for button in app.button if button.label == "Approve brief"), None)
        if not review or approve is None or app.session_state["messages"]:
            return "", [], ["brief draft pauses for analyst sign-off"]
        draft = review["details"].brief
        verified = {claim for claim, result in draft.checks if result == "Supported"}
        if not draft.claims or set(draft.claims) != verified:
            return review["answer"], [], ["Fact-Checker verification of all retained claims"]
        for section in ("What drove the quarter", "Management outlook", "Watch-points"):
            if not any(claim.section == section for claim in verified):
                return review["answer"], [], [f"cited claim for {section}"]
        for section in ("Key numbers", "What drove the quarter", "Management outlook", "Watch-points"):
            if f"#### {section}\n" not in review["answer"]:
                return review["answer"], [], [f"brief template section {section}"]
        next(item for item in app.text_input if item.label == "Analyst name").set_value("Golden Analyst")
        approve.click().run()
        if "pending_brief_review" in app.session_state and not (app.error or app.exception):
            return review["answer"], [], ["approval completes the brief and clears the pending review"]
    if app.error or app.exception:
        errors = " ".join(str(item.value) for item in app.error)
        error_code = re.search(r"\b(?:ORA|DPY)-\d+\b", errors)
        raise RuntimeError("Chat raised an error" + (f" ({error_code[0]})" if error_code else "."))
    scope, _, answer, sources, details = app.session_state["messages"][-1]
    normalized = re.sub(r"(?<=\d),(?=\d)", "", answer.replace("*", ""))
    issues = [description for description, pattern in case.expected if not re.search(pattern, normalized, re.I)]
    if case.name == "arcadia-margin" and not any(
        writer.label.startswith("Writer ·") and checker.label.startswith("Fact-Checker ·")
        and checker.state == "complete"
        for writer, checker in zip(details.steps, details.steps[1:])
    ):
        issues.append("completed Fact-Checker step immediately after Writer")
    if case.name == "deccan-restatement" and re.search(number("2012"), normalized):
        issues.append("use the selected PDF value in the final answer")

    context = {"turn_id": "golden", "source_count": len(sources), "cited_sources": {}}
    ANSWER_MARKDOWN.render(answer, context)
    cited = [sources[index - 1]["label"].casefold() for index in context["cited_sources"]]
    issues.extend(f"citation to {label}" for label in case.citations
                  if not any(label.casefold() in source_label for source_label in cited))
    if case.refusal and (scope is not None or sources):
        issues.append("refusal before retrieval")
    if case.name in {"deccan-revenue", "aster-append"} and (scope is None or scope[2] != "consolidated"):
        issues.append("consolidated reporting basis")
    return answer, cited, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=[case.name for case in CASES],
                        help="run only the selected case (repeat to select more than one)")
    parser.add_argument("--timeout", type=int, default=120, help="Streamlit timeout per page run, in seconds")
    parser.add_argument("--offline", action="store_true", help="use local SQL and inference fixtures")
    args = parser.parse_args()
    counts = Counter()
    for case in CASES:
        if args.case and case.name not in args.case:
            continue
        try:
            if args.offline:
                from golden_fixtures import fixture_services
                services = fixture_services()
            else:
                services = nullcontext()
            with services:
                answer, cited, issues = run_case(case, args.timeout, offline=args.offline)
        except Exception as exc:
            counts["ERROR"] += 1
            print(f"ERROR {case.name} — {type(exc).__name__}: {exc}", flush=True)
            continue
        result = ("PENDING" if case.pending else "FAIL") if issues else "PASS"
        counts[result] += 1
        print(f"{result} {case.name}" + (f" — {case.pending}" if result == "PENDING" else ""), flush=True)
        print(f"  Reply: {' '.join(answer.split())}", flush=True)
        if cited:
            print(f"  Cited: {'; '.join(cited)}", flush=True)
        if issues:
            print(f"  Missing: {'; '.join(issues)}", flush=True)
    print("Summary — " + ", ".join(f"{counts[result]} {result.lower()}"
                                    for result in ("PASS", "FAIL", "PENDING", "ERROR")), flush=True)
    return int(bool(counts["FAIL"] or counts["ERROR"]))


if __name__ == "__main__":
    raise SystemExit(main())
