"""LangGraph orchestration for the Research Desk chat."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from conflict_detector import ReviewRequired
from phase_logging import observe_progress
from results_brief import plain_markdown


class DeskState(TypedDict, total=False):
    clarification: str
    clarification_scope: dict
    question: str
    resolved_question: str
    request: dict | None
    answer: str
    sources: list[dict]
    outcome: str
    brief: bool
    conflict_options: dict[str, int]
    choices: dict[str, int]
    draft_text: str | None
    rewrite: bool
    retry_queries: list[str]
    needs_grade: bool


@dataclass
class DeskRun:
    """Services and work scoped to a single invocation, outside the checkpoint."""

    plan: Callable[[str], dict] | None
    open_research: Callable
    finalize: Callable
    research: Any = None
    conflicts: tuple = ()


def show_progress(label):
    writer = get_stream_writer()
    token = uuid4().hex
    writer((token, label, None, ""))

    def finish(status, detail):
        writer((token, label, status, detail))

    return finish


def research_lead(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        return runtime.context.plan(state["question"])


def clarify(state: DeskState):
    reply = interrupt({"kind": "clarification", "message": state["clarification"]})
    return {"clarification": "", "question": reply}


def prepare(state: DeskState, runtime: Runtime[DeskRun]):
    run = runtime.context
    run.research = run.open_research(state["request"], state.get("choices", {}))
    with observe_progress(show_progress):
        run.research.prepare()
    return {"outcome": "peers" if run.research.peers else "lookup"}


def finish(result, runtime):
    answer, sources = runtime.context.finalize(result, runtime.context.research.resolutions)
    return {"answer": answer, "sources": sources, "outcome": "reply",
            "brief": runtime.context.research.details.brief is not None}


def numbers(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        result = runtime.context.research.lookup_figures()
    return {"outcome": "conflict_check"} if result is None else finish(result, runtime)


def pending_conflicts(review, runtime):
    runtime.context.conflicts = review.conflicts
    return {"outcome": "conflict", "conflict_options": {
        conflict.choice_key: len(conflict.options) for conflict in review.conflicts
    }}


def conflicts(state: DeskState, runtime: Runtime[DeskRun]):
    try:
        with observe_progress(show_progress):
            runtime.context.research.check_conflicts()
    except ReviewRequired as review:
        return pending_conflicts(review, runtime)
    return {"outcome": "financial_evidence"}


def peers(state: DeskState, runtime: Runtime[DeskRun]):
    try:
        with observe_progress(show_progress):
            result = runtime.context.research.compare_peers()
    except ReviewRequired as review:
        return pending_conflicts(review, runtime)
    return finish(result, runtime)


def financial_evidence(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        result = runtime.context.research.prepare_financial_evidence()
    return {"outcome": "retrieve"} if result is None else finish(result, runtime)


def resolve(state: DeskState):
    options = state["conflict_options"]
    choices = interrupt({"kind": "conflict", "options": options})
    if not isinstance(choices, dict) or choices.keys() != options.keys() or any(
        type(index) is not int or not 0 <= index < options[key] for key, index in choices.items()
    ):
        raise ValueError("Choose one of the offered figures for every conflict.")
    return {"choices": {**state.get("choices", {}), **choices}, "conflict_options": {}}


def retrieve(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        runtime.context.research.retrieve(state.get("retry_queries", []))
    return {}


def rerank(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        needs_grade = runtime.context.research.rerank(state.get("retry_queries", []))
    return {"needs_grade": needs_grade}


def evidence_grader(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        queries = runtime.context.research.grade(bool(state.get("retry_queries")))
    return {"retry_queries": queries}


def assemble(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        result = runtime.context.research.assemble()
    return {"outcome": "write"} if result is None else finish(result, runtime)


def writer(state: DeskState, runtime: Runtime[DeskRun]):
    with observe_progress(show_progress):
        text = runtime.context.research.write_draft()
    return {"draft_text": text}


def checker(state: DeskState, runtime: Runtime[DeskRun]):
    run = runtime.context.research
    with observe_progress(show_progress):
        answer = run.check_draft(state["draft_text"])
    return {"rewrite": True} if answer is None else {**finish((answer, run.sources), runtime), "rewrite": False}


def signoff(state: DeskState):
    decision = interrupt({"kind": "signoff", "answer": state["answer"]})
    analyst = plain_markdown(decision["analyst"])
    if decision["action"] == "reject":
        return {"answer": f"**Rejected by {analyst}**\n\n{plain_markdown(decision['note'])}", "sources": []}
    return {"answer": f"**Approved by {analyst}**\n\n{decision['draft']}"}


def after_lead(state: DeskState):
    if state.get("clarification"):
        return "clarify"
    return "prepare" if state.get("request") else END


def after_reply(state: DeskState):
    return "signoff" if state.get("brief") else END


def build_research_graph():
    graph = StateGraph(DeskState, context_schema=DeskRun)
    graph.add_node("research_lead", research_lead)
    graph.add_node("clarify", clarify)
    graph.add_node("prepare", prepare)
    graph.add_node("numbers_agent", numbers)
    graph.add_node("conflict_detector", conflicts)
    graph.add_node("peers", peers)
    graph.add_node("financial_evidence", financial_evidence)
    graph.add_node("resolve", resolve)
    graph.add_node("librarian", retrieve)
    graph.add_node("reranker", rerank)
    graph.add_node("evidence_grader", evidence_grader)
    graph.add_node("assemble", assemble)
    graph.add_node("writer", writer)
    graph.add_node("fact_checker", checker)
    graph.add_node("signoff", signoff)
    graph.add_edge(START, "research_lead")
    graph.add_conditional_edges("research_lead", after_lead, ["clarify", "prepare", END])
    graph.add_edge("clarify", "research_lead")
    graph.add_conditional_edges("prepare",
                                lambda state: "peers" if state["outcome"] == "peers" else "numbers_agent",
                                ["peers", "numbers_agent"])
    graph.add_conditional_edges("numbers_agent",
                                lambda state: "conflict_detector" if state["outcome"] == "conflict_check" else END,
                                ["conflict_detector", END])
    graph.add_conditional_edges("conflict_detector",
                                lambda state: "resolve" if state["outcome"] == "conflict" else "financial_evidence",
                                ["resolve", "financial_evidence"])
    graph.add_conditional_edges("peers",
                                lambda state: "resolve" if state["outcome"] == "conflict" else END,
                                ["resolve", END])
    graph.add_conditional_edges("financial_evidence",
                                lambda state: "librarian" if state["outcome"] == "retrieve" else END,
                                ["librarian", END])
    graph.add_edge("resolve", "prepare")
    graph.add_edge("librarian", "reranker")
    graph.add_conditional_edges("reranker",
                                lambda state: "evidence_grader" if state["needs_grade"] else "assemble",
                                ["evidence_grader", "assemble"])
    graph.add_conditional_edges("evidence_grader",
                                lambda state: "librarian" if state["retry_queries"] else "assemble",
                                ["librarian", "assemble"])
    graph.add_conditional_edges("assemble",
                                lambda state: "writer" if state["outcome"] == "write" else after_reply(state),
                                ["writer", "signoff", END])
    graph.add_edge("writer", "fact_checker")
    graph.add_conditional_edges("fact_checker",
                                lambda state: "writer" if state["rewrite"] else after_reply(state),
                                ["writer", "signoff", END])
    graph.add_edge("signoff", END)
    return graph.compile(checkpointer=InMemorySaver())
