"""EngineeringFlow: orchestrates the design, build and QA crews for one project.

One kickoff = one build round:

    prepare -> route_design --needs_design--> create_design --+
                         \\--has_design---------------------+--> build
    build --> qa_review  (QA crew, LLM)        --+
          \\-> run_checks (unit tests + _validate) +--> decide --build_passed--> mark_ready
                       (run in parallel)                    \\--build_failed--> mark_needs_fix

State is persisted in SQLite (keyed by the project id), so a later kickoff with the
same id resumes the project: the design and the sandbox are kept, and only the
feedback changes. ``run_project`` loops kickoffs, feeding QA issues back to the
build crew until QA passes or the round limit is hit, then waits for human feedback.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from crewai.flow.flow import Flow, and_, listen, or_, router, start
from crewai.flow.persistence import SQLiteFlowPersistence, persist
from pydantic import BaseModel, Field

from . import patch  # noqa: F401 — applies the CrewAI MCP monkey-patch on import
from .crew import BuildCrew, DesignCrew, QACrew, QAReport
from .usage import crew_usage, describe
from .changes import diff_snapshots, save_round_diff, snapshot
from .tools.sandbox_tools import (PROJECT_ROOT, PROJECT_META, SANDBOX_ROOT, init_sandbox, make_project_id,
                                  run_checks, sandbox_path)

# Load OPENAI_API_KEY etc. from the project's .env for every entry point (crewai run, uv run ui,
# uv run feedback). Variables already set in the shell win.
load_dotenv(PROJECT_ROOT / ".env")

SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
STATE_DB = SANDBOX_ROOT / "flow_state.db"
_persistence = SQLiteFlowPersistence(str(STATE_DB))
PROGRESS_FILE = "progress.log"


class FeedbackEntry(BaseModel):
    round: int
    source: str  # "human" or "qa"
    text: str
    at: str


class EngineeringState(BaseModel):
    id: str = ""
    requirements: str = ""
    design: str = ""
    # Feedback for the round about to run; "human" feedback comes from the UI/CLI,
    # "qa" feedback is generated from the previous round's QA report and checks.
    feedback: str = ""
    feedback_source: str = ""
    redesign: bool = False
    feedback_history: list[FeedbackEntry] = Field(default_factory=list)
    round: int = 0
    checks_passed: bool = False
    checks_report: str = ""
    qa_report: dict | None = None
    # Token usage: one row per agent per crew run (see usage.py).
    usage: list[dict] = Field(default_factory=list)
    # Files the build crew changed in the latest round (empty = it changed nothing).
    files_changed: list[str] = Field(default_factory=list)
    # The feedback a round was asked to implement when its build changed no files.
    unimplemented_feedback: str = ""
    # Which automatic attempt this round is for the current request (1..max_fix_attempts).
    fix_attempt: int = 1
    max_fix_attempts: int = 1
    status: str = "new"  # new | running | needs_fix | awaiting_review | approved | error


def log_progress(project_id: str, message: str) -> None:
    """Append a timestamped line to the project's progress log (read by the UI)."""
    line = f"[{datetime.now():%H:%M:%S}] {message}\n"
    print(line, end="")
    path = sandbox_path(project_id) / PROGRESS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(line)


@persist(_persistence)
class EngineeringFlow(Flow[EngineeringState]):

    # -- helpers ----------------------------------------------------------- #
    @property
    def sandbox(self) -> Path:
        return sandbox_path(self.state.id)

    def _log(self, message: str) -> None:
        log_progress(self.state.id, message)

    def _feedback_or_none(self) -> str:
        return self.state.feedback.strip() or "None"

    def _run_crew(self, name: str, crew, inputs: dict):
        """Kick off a crew and record its token usage, even if it fails part way."""
        try:
            return crew.kickoff(inputs=inputs)
        finally:
            rows = crew_usage(crew, name, self.state.round)
            self.state.usage.extend(rows)
            self._log(f"{name} crew usage: {describe(rows)}")

    def _requirements_with_changes(self) -> str:
        """Original requirements plus every change the user has asked for in feedback.

        Human feedback becomes part of the requirements for all later rounds, so QA
        never flags a requested change as "unrequested" and auto-fix rounds keep it.
        """
        changes = [h.text for h in self.state.feedback_history if h.source == "human"]
        if not changes:
            return self.state.requirements
        return (self.state.requirements.rstrip()
                + "\n\nAdditional requirements requested by the user in feedback (these are part of the "
                  "requirements, even where the design does not mention them yet):\n"
                + "\n".join(f"- {c}" for c in changes))

    # -- steps -------------------------------------------------------------- #
    @start()
    def prepare(self):
        if not self.state.requirements.strip():
            raise ValueError("No requirements given for a new project.")
        title = self.state.requirements.strip().splitlines()[0]
        init_sandbox(self.sandbox, title=title)  # creates it once; never wipes
        self.state.round += 1
        self.state.status = "running"
        if self.state.feedback.strip():
            self.state.feedback_history.append(FeedbackEntry(
                round=self.state.round, source=self.state.feedback_source or "human",
                text=self.state.feedback.strip(), at=datetime.now().isoformat(timespec="seconds"),
            ))
        self._log(f"Round {self.state.round} started (attempt {self.state.fix_attempt} of {self.state.max_fix_attempts})"
                  + (f" with {self.state.feedback_source or 'human'} feedback" if self.state.feedback.strip() else ""))

    @router(prepare)
    def route_design(self):
        if not self.state.design or self.state.redesign:
            return "needs_design"
        return "has_design"

    @listen("needs_design")
    def create_design(self):
        self._log("Design crew: engineering lead is " + ("revising" if self.state.design else "writing") + " the design")
        result = self._run_crew("Design", DesignCrew().crew(), {
            "requirements": self._requirements_with_changes(),
            "current_design": self.state.design or "None",
            "feedback": self._feedback_or_none(),
        })
        self.state.design = result.raw
        self.state.redesign = False
        (self.sandbox / "design.md").write_text(self.state.design)
        self._log("Design written to design.md")

    @listen(or_("has_design", create_design))
    def build(self):
        self._log("Build crew (hierarchical): engineering lead is delegating to the engineers")
        before = snapshot(self.sandbox)
        try:
            result = self._run_crew("Build", BuildCrew(self.sandbox).crew(), {
                "requirements": self._requirements_with_changes(),
                "design": self.state.design,
                "feedback": self._feedback_or_none(),
            })
        finally:
            # Record what changed even if the crew failed part way.
            changed, diff_text = diff_snapshots(before, snapshot(self.sandbox))
            save_round_diff(self.sandbox, self.state.round, diff_text)
            self.state.files_changed = changed
        if result.tasks_output:
            (self.sandbox / "test_summary.md").write_text(result.tasks_output[-1].raw)
        if changed:
            self.state.unimplemented_feedback = ""
            self._log(f"Build crew finished; changed {len(changed)} file(s): {', '.join(changed)}")
        else:
            self.state.unimplemented_feedback = self.state.feedback.strip()
            self._log("Build crew finished but changed no files; this round will fail and retry")

    # The next two listeners run in parallel, and decide() waits for both.
    @listen(build)
    def qa_review(self):
        self._log("QA crew: qa_engineer is inspecting the build")
        result = self._run_crew("QA", QACrew(self.sandbox).crew(), {
            "requirements": self._requirements_with_changes(),
            "design": self.state.design,
            "feedback": self._feedback_or_none(),
        })
        report = result.pydantic if isinstance(result.pydantic, QAReport) else QAReport(
            passed=False, summary=f"QA output could not be parsed:\n\n{result.raw}")
        self.state.qa_report = report.model_dump()
        (self.sandbox / "qa_report.md").write_text(report.to_markdown())
        self._log(f"QA review done: {'needs work' if report.blocking_issues() else 'passed'}, "
                  f"{len(report.blocking_issues())} blocking issue(s)")

    @listen(build)
    def run_checks(self):
        self._log("Checks: running unit tests and _validate.py")
        ok, report = run_checks(self.sandbox)
        self.state.checks_passed, self.state.checks_report = ok, report
        self._log(f"Checks {'passed' if ok else 'failed'}")

    @router(and_(qa_review, run_checks))
    def decide(self):
        report = QAReport(**self.state.qa_report) if self.state.qa_report else None
        # Decide on severities, not on QA's own passed flag: the model sometimes says
        # "needs work" for minor issues only, which must not trigger a fix round.
        qa_ok = bool(report and not report.blocking_issues())
        # A build that changed nothing never passes: the manager answered without delegating.
        built = bool(self.state.files_changed)
        return "build_passed" if (qa_ok and self.state.checks_passed and built) else "build_failed"

    @listen("build_passed")
    def mark_ready(self):
        self.state.status = "awaiting_review"
        self.state.feedback, self.state.feedback_source = "", ""
        self._log("Round passed QA and checks; ready for your review")
        self._log_round_usage()

    @listen("build_failed")
    def mark_needs_fix(self):
        self.state.status = "needs_fix"
        self.state.feedback, self.state.feedback_source = "", ""
        self._log("Round did not pass QA or checks")
        self._log_round_usage()

    def _log_round_usage(self) -> None:
        this_round = [u for u in self.state.usage if u.get("round") == self.state.round]
        self._log(f"Round {self.state.round} usage: {describe(this_round)}. "
                  f"Project total: {describe(self.state.usage)}")


# --------------------------------------------------------------------------- #
# Orchestration by code: QA loop and human feedback
# --------------------------------------------------------------------------- #

def qa_feedback(state: EngineeringState) -> str:
    """Turn the last round's QA report and check results into feedback for the build crew."""
    parts = []
    if not state.files_changed:
        parts.append(
            "The last build round changed NO files in the sandbox, so nothing was implemented. "
            "Engineering Lead: you must delegate this work to the engineers, and they must use the "
            "Write Sandbox File tool to change the code."
            + (f" The change to implement:\n{state.unimplemented_feedback}" if state.unimplemented_feedback else ""))
    if state.qa_report:
        report = QAReport(**state.qa_report)
        issues = report.blocking_issues() or report.issues
        if issues:
            parts.append("QA issues to fix:\n" + "\n".join(
                f"- [{i.severity}] {i.file}: {i.problem} Suggested fix: {i.suggested_fix}" for i in issues))
    if not state.checks_passed:
        parts.append("Automated checks failed (unit tests and/or _validate.py):\n" + state.checks_report[-4000:])
    return "\n\n".join(parts) or "QA did not pass; review the code against the requirements."


def rename_project(old_id: str, new_name: str) -> str:
    """Rename a project: its sandbox folder, its saved flow state and its metadata.

    Don't run this while the project is running or its generated app is open.
    Returns the new project id.
    """
    import json
    import sqlite3

    old_dir = sandbox_path(old_id)
    if not old_dir.is_dir():
        raise ValueError(f"No sandbox for project {old_id!r}")
    new_id = make_project_id(new_name)
    new_dir = sandbox_path(new_id)
    old_dir.rename(new_dir)
    with sqlite3.connect(STATE_DB) as conn:
        rows = conn.execute("SELECT id, state_json FROM flow_states WHERE flow_uuid = ?", (old_id,)).fetchall()
        for row_id, state_json in rows:
            data = json.loads(state_json)
            data["id"] = new_id
            conn.execute("UPDATE flow_states SET flow_uuid = ?, state_json = ? WHERE id = ?",
                         (new_id, json.dumps(data), row_id))
    meta_path = new_dir / PROJECT_META
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text())
        meta["id"] = new_id
        meta_path.write_text(json.dumps(meta, indent=2))
    log_progress(new_id, f"Project renamed from {old_id} to {new_id}")
    return new_id


def load_state(project_id: str) -> EngineeringState | None:
    data = _persistence.load_state(project_id)
    return EngineeringState(**data) if data else None


def approve_project(project_id: str) -> EngineeringState | None:
    state = load_state(project_id)
    if state:
        state.status = "approved"
        _persistence.save_state(project_id, "approve_project", state)
        log_progress(project_id, "Approved by you")
    return state


def new_project_id(requirements: str | None, project_name: str = "") -> str:
    """Readable folder name: the name you give, else the first line of the requirements."""
    reqs = (requirements or "").strip()
    title = project_name.strip() or (reqs.splitlines()[0] if reqs else "")
    return make_project_id(title) if title else str(uuid.uuid4())


def run_project_in_child(kwargs: dict) -> None:
    """Entry point for running a project in its own process (used by the UI).

    The process starts its own process group, so cancelling can stop it together with
    anything it started (uv, docker CLI calls).
    """
    import os
    if hasattr(os, "setsid"):
        os.setsid()
    run_project(**kwargs)


def mark_cancelled(project_id: str) -> None:
    """Record that you cancelled the run; the sandbox keeps whatever was done."""
    state = load_state(project_id)
    if state:
        state.status = "interrupted"
        _persistence.save_state(project_id, "cancelled", state)
    log_progress(project_id, "Run cancelled by you")


def run_project(
    requirements: str | None = None,
    project_id: str | None = None,
    project_name: str = "",
    feedback: str = "",
    redesign: bool = False,
    max_qa_rounds: int = 3,
    on_start: Callable[[str], None] | None = None,
) -> EngineeringState:
    """Run a new project, or a feedback round on an existing one.

    A new project needs requirements. An existing project keeps its design and its
    sandbox files; ``feedback`` is passed to the build crew (and to the design crew
    when ``redesign`` is true). After each round that fails QA or the checks, the
    QA findings become the next round's feedback, up to ``max_qa_rounds`` rounds.
    """
    project_id = project_id or new_project_id(requirements, project_name)
    if on_start:
        on_start(project_id)
    max_qa_rounds = max(1, max_qa_rounds)
    inputs: dict = {"id": project_id, "feedback": feedback, "redesign": redesign,
                    "feedback_source": "human" if feedback else "",
                    "fix_attempt": 1, "max_fix_attempts": max_qa_rounds}
    if requirements:
        inputs["requirements"] = requirements

    state: EngineeringState | None = None
    for attempt in range(1, max_qa_rounds + 1):
        flow = EngineeringFlow()
        try:
            flow.kickoff(inputs=inputs)
        except Exception as e:  # keep the project usable; the sandbox is untouched
            log_progress(project_id, f"Error: {e}")
            # flow.state still holds the usage recorded before the failure.
            state = flow.state if flow.state.id == project_id else (load_state(project_id) or EngineeringState(id=project_id))
            state.status = "error"
            _persistence.save_state(project_id, "error", state)
            return state
        state = flow.state
        if state.status != "needs_fix":
            break
        if attempt == max_qa_rounds:
            log_progress(project_id, f"Stopped after {max_qa_rounds} QA round(s); your feedback is needed")
            break
        inputs = {"id": project_id, "feedback": qa_feedback(state), "feedback_source": "qa", "redesign": False,
                  "fix_attempt": attempt + 1, "max_fix_attempts": max_qa_rounds}
    return state
