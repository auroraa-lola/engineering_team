# EngineeringTeam Crew

Welcome to the EngineeringTeam Crew project, powered by [crewAI](https://crewai.com). This template is designed to help you set up a multi-agent AI system with ease, leveraging the powerful and flexible framework provided by crewAI. Our goal is to enable your agents to collaborate effectively on complex tasks, maximizing their collective intelligence and capabilities.

## Installation

Ensure you have Python >=3.10 <3.14 installed on your system. This project uses [UV](https://docs.astral.sh/uv/) for dependency management and package handling, offering a seamless setup and execution experience.

First, if you haven't already, install uv:

```bash
pip install uv
```

Next, navigate to your project directory and install the dependencies:

(Optional) Lock the dependencies and install them by using the CLI command:
```bash
crewai install
```
### Customizing

**Add your `OPENAI_API_KEY` into the `.env` file**

- Modify `src/engineering_team/config/agents.yaml` to define your agents
- Modify `src/engineering_team/config/tasks.yaml` to define your tasks
- Modify `src/engineering_team/crew.py` to add your own logic, tools and specific args
- Modify `src/engineering_team/main.py` to add custom inputs for your agents and tasks

## Running the Project

To kickstart your crew of AI agents and begin task execution, run this from the root folder of your project:

```bash
$ uv run ui                                      # Gradio app: requirements, progress, QA report, feedback
$ crewai run                                     # new project from the sample requirements in main.py
$ uv run feedback <project_id> "<feedback>"      # another round on a project, sandbox kept
$ uv run feedback <project_id> "<feedback>" --redesign   # ...and let the lead revise the design
```

Each project gets its own sandbox at `sandbox/<project_id>/` (a standalone uv project with gradio).
Feedback rounds never wipe it. Flow state (design, QA report, feedback history) is saved in
`sandbox/flow_state.db`, so you can come back to a project later.

## How it works

`flow.py` holds `EngineeringFlow`. Each kickoff is one build round:

1. **Design crew** (sequential): `engineering_lead` writes `design.md`, using Context7 for Gradio 6 APIs.
   This runs only for a new project, or when you ask for a redesign.
2. **Build crew** (hierarchical): `engineering_manager`, the same lead persona with no tools, delegates to
   `backend_engineer`, `frontend_engineer` (also has Context7) and `test_engineer`.
3. **QA crew and checks, in parallel**: `qa_engineer` inspects the code read-only and returns a structured
   `QAReport`. At the same time the unit tests and `_validate.py` run in Docker without an LLM.
4. **Router**: if QA has no blocker or major issues and the checks pass, the project waits for your review.
   If not, `run_project` feeds the QA findings back to the build crew as feedback, up to 3 rounds by default.

Your feedback starts a new round on the same project, keeping the code and the design.

Config: `config/agents.yaml` (shared persona via YAML anchors), `config/design_tasks.yaml`,
`config/build_tasks.yaml`, `config/qa_tasks.yaml`.

## Support

For support, questions, or feedback regarding the EngineeringTeam Crew or crewAI.
- Visit our [documentation](https://docs.crewai.com)
- Reach out to us through our [GitHub repository](https://github.com/joaomdmoura/crewai)
- [Join our Discord](https://discord.com/invite/X4JWnZnxPb)
- [Chat with our docs](https://chatg.pt/DWjSBZn)

Let's create wonders together with the power and simplicity of crewAI.
