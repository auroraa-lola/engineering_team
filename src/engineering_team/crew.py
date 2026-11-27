"""Crews used by the EngineeringFlow.

- DesignCrew  (sequential):   engineering_lead + Context7 writes the design.
- BuildCrew   (hierarchical): engineering_manager delegates to the three engineers.
- QACrew      (sequential):   qa_engineer inspects the sandbox read-only and returns a QAReport.

Every crew is bound to one project sandbox, so different projects can run at once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from crewai import Agent, Crew, Process, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.project import CrewBase, agent, crew, task
from pydantic import BaseModel, Field

from .tools.sandbox_tools import make_sandbox_tools

CONTEXT7 = "https://mcp.context7.com/mcp"


# --------------------------------------------------------------------------- #
# Structured QA output
# --------------------------------------------------------------------------- #

class QAIssue(BaseModel):
    severity: Literal["blocker", "major", "minor"]
    file: str = Field(description="Sandbox file the issue is in, or 'general'")
    problem: str = Field(description="What is wrong")
    suggested_fix: str = Field(description="How the engineers should fix it")


class QAReport(BaseModel):
    passed: bool = Field(description="True only if there are no blocker or major issues")
    summary: str
    issues: list[QAIssue] = Field(default_factory=list)

    def blocking_issues(self) -> list[QAIssue]:
        return [i for i in self.issues if i.severity in ("blocker", "major")]

    def to_markdown(self) -> str:
        verdict = "NEEDS WORK" if self.blocking_issues() else "PASSED"
        lines = [f"**QA verdict: {verdict}**", "", self.summary, ""]
        if self.issues:
            lines += ["| Severity | File | Problem | Suggested fix |", "| --- | --- | --- | --- |"]
            for i in self.issues:
                cells = [i.severity, i.file, i.problem, i.suggested_fix]
                lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
        else:
            lines.append("No issues found.")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Crews
# --------------------------------------------------------------------------- #

@CrewBase
class DesignCrew:
    """The engineering lead writes (or revises) the design, using Context7."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/design_tasks.yaml"

    agents: list[BaseAgent]
    tasks: list[Task]

    @agent
    def engineering_lead(self) -> Agent:
        return Agent(config=self.agents_config["engineering_lead"], verbose=True, mcps=[CONTEXT7])

    @task
    def design_task(self) -> Task:
        return Task(config=self.tasks_config["design_task"])

    @crew
    def crew(self) -> Crew:
        return Crew(agents=self.agents, tasks=self.tasks, process=Process.sequential,
                    verbose=True, tracing=True)


@CrewBase
class BuildCrew:
    """Hierarchical build: the engineering lead (as manager) delegates to the engineers."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/build_tasks.yaml"

    agents: list[BaseAgent]
    tasks: list[Task]

    def __init__(self, sandbox_dir: Path):
        self.sandbox_dir = sandbox_dir

    def engineering_manager(self) -> Agent:
        # Deliberately not an @agent: the manager must not be in the crew's agents list,
        # and must have no tools or MCPs (CrewAI raises if it does).
        return Agent(config=self.agents_config["engineering_manager"], verbose=True,
                     allow_delegation=True)

    @agent
    def backend_engineer(self) -> Agent:
        return Agent(config=self.agents_config["backend_engineer"], verbose=True,
                     tools=make_sandbox_tools(self.sandbox_dir))

    @agent
    def frontend_engineer(self) -> Agent:
        return Agent(config=self.agents_config["frontend_engineer"], verbose=True,
                     tools=make_sandbox_tools(self.sandbox_dir), mcps=[CONTEXT7])

    @agent
    def test_engineer(self) -> Agent:
        return Agent(config=self.agents_config["test_engineer"], verbose=True,
                     tools=make_sandbox_tools(self.sandbox_dir))

    @task
    def code_task(self) -> Task:
        return Task(config=self.tasks_config["code_task"])

    @task
    def frontend_task(self) -> Task:
        return Task(config=self.tasks_config["frontend_task"])

    @task
    def test_task(self) -> Task:
        return Task(config=self.tasks_config["test_task"])

    @crew
    def crew(self) -> Crew:
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.hierarchical,
            manager_agent=self.engineering_manager(),
            verbose=True,
            tracing=True,
        )


@CrewBase
class QACrew:
    """The QA engineer inspects the sandbox (read and run only) and returns a QAReport."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/qa_tasks.yaml"

    agents: list[BaseAgent]
    tasks: list[Task]

    def __init__(self, sandbox_dir: Path):
        self.sandbox_dir = sandbox_dir

    @agent
    def qa_engineer(self) -> Agent:
        return Agent(config=self.agents_config["qa_engineer"], verbose=True,
                     tools=make_sandbox_tools(self.sandbox_dir, read_only=True))

    @task
    def qa_task(self) -> Task:
        return Task(config=self.tasks_config["qa_task"], output_pydantic=QAReport)

    @crew
    def crew(self) -> Crew:
        return Crew(agents=self.agents, tasks=self.tasks, process=Process.sequential,
                    verbose=True, tracing=True)
