"""Run the blueprint's golden questions against the live Research Desk chat."""

import argparse
from collections import Counter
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
        (("fact-pack value of INR 2,012 crore", number("2012")),
         ("restated value of INR 2,031 crore", number("2031")),
         ("request for the analyst to choose a source", r"\b(?:choose|which (?:value|figure|source)|prefer)\b")),
        ("deccan_cement_factpack.xlsx, P&L, row 3", "deccan_cement_fy27q2_presentation.pdf, page 10"),
        pending="Conflict Detector and analyst choice",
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
         ("management outlook on stable demand", r"\bstable demand\b")),
        ("sahyadri_cements_factpack.xlsx, P&L, row 3", "sahyadri_cements_factpack.xlsx, P&L, row 4",
         "sahyadri_cements_factpack.xlsx, P&L, row 5", "sahyadri_cements_factpack.xlsx, P&L, row 6",
         "sahyadri_cements_fy27q2_transcript.pdf, page 4"),
        pending="brief template, Fact-Checker, and analyst sign-off",
        sign_off=True,
    ),
    GoldenCase(
        "aster-append", "What was Aster Vale Energy’s FY27Q2 consolidated revenue?",
        (("revenue of INR 1,141.4 crore", number("1141.4")),),
        ("FIN_FACTS.csv, FIN_FACTS, row 142",),
    ),
)


def run_case(case, timeout):
    app_file = Path(__file__).with_name("research_desk.py")
    app = AppTest.from_file(str(app_file), default_timeout=timeout).run()
    if app.error or app.exception or not app.chat_input:
        raise RuntimeError("Chat did not load. Check database connection and dataset coverage.")
    app.chat_input[0].set_value(case.question).run()
    if app.error or app.exception:
        errors = " ".join(str(item.value) for item in app.error)
        error_code = re.search(r"\b(?:ORA|DPY)-\d+\b", errors)
        raise RuntimeError("Chat raised an error" + (f" ({error_code[0]})" if error_code else "."))
    scope, _, answer, sources, *_ = app.session_state["messages"][-1]
    normalized = re.sub(r"(?<=\d),(?=\d)", "", answer.replace("*", ""))
    issues = [description for description, pattern in case.expected if not re.search(pattern, normalized, re.I)]

    context = {"turn_id": "golden", "source_count": len(sources), "cited_sources": {}}
    ANSWER_MARKDOWN.render(answer, context)
    cited = [sources[index - 1]["label"].casefold() for index in context["cited_sources"]]
    issues.extend(f"citation to {label}" for label in case.citations
                  if not any(label.casefold() in source_label for source_label in cited))
    if case.refusal and (scope is not None or sources):
        issues.append("refusal before retrieval")
    if case.name in {"deccan-revenue", "aster-append"} and (scope is None or scope[2] != "consolidated"):
        issues.append("consolidated reporting basis")
    if case.sign_off and not any(re.search(r"\bapprove\b", button.label, re.I) for button in app.button):
        issues.append("analyst approval control")
    return answer, cited, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=[case.name for case in CASES],
                        help="run only the selected case (repeat to select more than one)")
    parser.add_argument("--timeout", type=int, default=120, help="Streamlit timeout per page run, in seconds")
    args = parser.parse_args()
    counts = Counter()
    for case in CASES:
        if args.case and case.name not in args.case:
            continue
        try:
            answer, cited, issues = run_case(case, args.timeout)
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
