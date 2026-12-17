"""Render the LangGraph execution path in the Research Desk chat."""

from dataclasses import dataclass, field

import streamlit as st


NODE_LABELS = {
    "research_lead": "Research Lead",
    "clarify": "Clarification",
    "prepare": "Prepare research plan",
    "numbers_agent": "Numbers Agent",
    "conflict_detector": "Conflict Detector",
    "peers": "Peer comparison",
    "financial_evidence": "Prepare financial evidence",
    "resolve": "Conflict review",
    "librarian": "Document Librarian",
    "reranker": "Reranker",
    "evidence_grader": "Evidence Grader",
    "assemble": "Assemble answer",
    "writer": "Writer",
    "fact_checker": "Fact-Checker",
    "signoff": "Analyst sign-off",
}
PAUSE_MESSAGES = {
    "clarification": ("Waiting for clarification", "Reply in chat to continue."),
    "conflict": ("Waiting for your figure choice", "Choose a figure below to continue."),
    "signoff": ("Waiting for analyst sign-off", "Review the draft and approve or reject it below."),
}


@dataclass
class AgentStep:
    label: str
    state: str = "running"
    detail: str = ""


@dataclass
class GraphStep:
    id: str
    label: str
    state: str = "running"
    detail: str = ""


@dataclass
class WorkflowProgress:
    nodes: list[GraphStep] = field(default_factory=list)
    waiting_for: str = ""
    thread_id: str = ""

    def record_task(self, task, *, resuming=False):
        task_id = task["id"]
        if "triggers" in task:
            step = next((node for node in reversed(self.nodes)
                         if node.id == task_id and node.state == "waiting"), None)
            if step is None:
                name = task["name"]
                label = NODE_LABELS.get(name, name)
                if resuming and not self.nodes and name == "clarify":
                    label = "Resuming clarification"
                step = GraphStep(task_id, label)
                self.nodes.append(step)
            else:
                step.state = "running"
            self.waiting_for = ""
            return step
        step = next((node for node in reversed(self.nodes) if node.id == task_id), None)
        if step is None:
            return
        if interrupts := task.get("interrupts"):
            step.state = "waiting"
            self.waiting_for = interrupts[0]["value"]["kind"]
        else:
            step.state = "error" if task.get("error") else "complete"
        return step

    def close_pause(self, *, cancelled=False):
        if self.nodes and self.nodes[-1].state == "waiting":
            self.nodes[-1].state = "cancelled" if cancelled else "complete"
        self.waiting_for = ""


def show_graph_step(panel, node):
    if node.state == "waiting":
        panel.markdown(f":material/pause_circle: **Paused · {node.label}**")
    elif node.state == "cancelled":
        panel.caption(f"Cancelled · {node.label}")
    else:
        label = f"**Active · {node.label}**" if node.state == "running" else node.label
        panel.status(label, type="step", state=node.state)
        if detail := getattr(node, "detail", ""):
            panel.caption(detail)


class LiveAgentProgress:
    """Update the active label and one workflow row at a time during a run."""

    def __init__(self, slot, workflow):
        self.panel = slot.container().status("Agent progress · Running", type="compact", expanded=True)
        self.panel.caption("LangGraph workflow")
        self.rows = {}
        for step in workflow.nodes:
            self.show_task(step)

    def show_active(self, label):
        self.panel.update(label=f"Agent progress · Active: {label}")

    def show_task(self, step):
        key = id(step)
        if key not in self.rows:
            self.rows[key] = self.panel.empty()
        show_graph_step(self.rows[key].container(), step)
        if step.state == "running":
            self.show_active(step.label)


def show_agent_progress(details, *, slot=None, error=False):
    phases = getattr(details, "steps", ())
    workflow = getattr(details, "workflow", None)
    nodes = workflow.nodes if workflow else ()
    waiting_for = workflow.waiting_for if workflow else ""
    if not (nodes or phases or waiting_for or error):
        return

    parent = slot.container() if slot is not None else st.container()
    if waiting_for and not error:
        label, instruction = PAUSE_MESSAGES[waiting_for]
        panel = parent.expander(f"Agent progress · Paused: {label}", expanded=True, icon=":material/pause_circle:")
        panel.caption(instruction)
    elif error:
        panel = parent.status("Agent progress · Research stopped", type="compact", state="error", expanded=True)
    else:
        panel = parent.status("Agent progress", type="compact", state="complete")

    if nodes:
        panel.caption("LangGraph workflow")
    for node in nodes:
        show_graph_step(panel, node)
    if phases:
        phase_panel = panel.expander("Agent details") if nodes else panel
        for phase in phases:
            status = phase_panel.status(phase.label, type="step", state=phase.state)
            if phase.detail:
                status.caption(phase.detail)
