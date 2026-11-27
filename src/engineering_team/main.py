#!/usr/bin/env python
"""Command-line entry points.

    crewai run  /  uv run run_crew              new project with the sample requirements
    uv run feedback <project_id> "<feedback>"   another round on an existing project (sandbox kept)
                    [--redesign]                 also let the engineering lead revise the design
    uv run ui                                    Gradio app for requirements and feedback
    uv run rename_project <project_id> "<name>"  give a project's sandbox folder a readable name
"""
import sys
import warnings

from engineering_team.crew import DesignCrew
from engineering_team.flow import run_project

warnings.filterwarnings("ignore", category=SyntaxWarning, module="pysbd")

requirements = """
A simple account management system for a trading simulation platform.
The system should allow users to create an account, deposit funds, and withdraw funds.
The system should allow users to record that they have bought or sold shares, providing a quantity.
The system should calculate the total value of the user's portfolio, and the profit or loss from the initial deposit.
The system should be able to report the holdings of the user at any point in time.
The system should be able to report the profit or loss of the user at any point in time.
The system should be able to list the transactions that the user has made over time.
The system should prevent the user from withdrawing funds that would leave them with a negative balance, or
 from buying more shares than they can afford, or selling shares that they don't have.
 The system has access to a function get_share_price(symbol) which returns the current price of a share, and includes a test implementation that returns fixed prices for AAPL, TSLA, GOOGL.
"""


def _report(state) -> None:
    print(f"\nProject {state.id}: {state.status} after round {state.round}")
    print(f"Sandbox: sandbox/{state.id}/")
    if state.status in ("awaiting_review", "needs_fix"):
        print(f'Give feedback with: uv run feedback {state.id} "<your feedback>"')


def run():
    """Start a new project from the sample requirements (a fresh sandbox of its own)."""
    try:
        _report(run_project(requirements=requirements))
    except Exception as e:
        raise Exception(f"An error occurred while running the crew: {e}")


def feedback():
    """Run another round on an existing project with human feedback, keeping its sandbox."""
    args = [a for a in sys.argv[1:] if a != "--redesign"]
    if len(args) < 2:
        raise SystemExit('Usage: feedback <project_id> "<feedback>" [--redesign]')
    project_id, text = args[0], " ".join(args[1:])
    _report(run_project(project_id=project_id, feedback=text, redesign="--redesign" in sys.argv))


def rename_project():
    """Rename a project's sandbox folder and saved state: rename_project <project_id> "<new name>"."""
    from engineering_team.flow import rename_project as _rename
    if len(sys.argv) < 3:
        raise SystemExit('Usage: rename_project <project_id> "<new name>"')
    print(f"Renamed to: {_rename(sys.argv[1], ' '.join(sys.argv[2:]))}")


def ui():
    """Launch the Gradio app."""
    from engineering_team.ui import launch
    launch()


def _design_inputs() -> dict:
    return {"requirements": requirements, "current_design": "None", "feedback": "None"}


def train():
    """Train the design crew for a given number of iterations."""
    try:
        DesignCrew().crew().train(n_iterations=int(sys.argv[1]), filename=sys.argv[2], inputs=_design_inputs())
    except Exception as e:
        raise Exception(f"An error occurred while training the crew: {e}")


def replay():
    """Replay the design crew execution from a specific task."""
    try:
        DesignCrew().crew().replay(task_id=sys.argv[1])
    except Exception as e:
        raise Exception(f"An error occurred while replaying the crew: {e}")


def test():
    """Test the design crew execution and return the results."""
    try:
        DesignCrew().crew().test(n_iterations=int(sys.argv[1]), eval_llm=sys.argv[2], inputs=_design_inputs())
    except Exception as e:
        raise Exception(f"An error occurred while testing the crew: {e}")


def run_with_trigger():
    """Start a new project from a trigger payload: {"requirements": "..."}."""
    import json

    if len(sys.argv) < 2:
        raise Exception("No trigger payload provided. Please provide JSON payload as argument.")
    try:
        trigger_payload = json.loads(sys.argv[1])
    except json.JSONDecodeError:
        raise Exception("Invalid JSON payload provided as argument")
    reqs = trigger_payload.get("requirements") if isinstance(trigger_payload, dict) else None
    try:
        return run_project(requirements=reqs or requirements)
    except Exception as e:
        raise Exception(f"An error occurred while running the crew with trigger: {e}")
