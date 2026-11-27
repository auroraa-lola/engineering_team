"""Gradio app: enter requirements, watch the crews work, review the result, send feedback.

Run with:  uv run ui   (or: uv run python -m engineering_team.ui)

Each project has its own sandbox, so you can start a second project while one is
running. Feedback rounds reuse the project's sandbox and design; nothing is wiped.
"""
from __future__ import annotations

import atexit
import html
import multiprocessing
import os
import re
import signal
import socket
import subprocess
import time

import gradio as gr

from .changes import HISTORY_DIR, list_round_diffs, read_round_diff
from .crew import QAReport
from .flow import PROGRESS_FILE, approve_project, load_state, mark_cancelled, new_project_id, run_project_in_child
from .main import requirements as SAMPLE_REQUIREMENTS
from .tools.sandbox_tools import list_files, list_projects, sandbox_path
from .usage import describe
from .usage import to_markdown as usage_markdown

POLL_SECONDS = 2
# One process per running project, so a run can be cancelled (threads can't be stopped).
_MP = multiprocessing.get_context("spawn")
_procs: dict[str, multiprocessing.Process] = {}


def _is_running(pid: str | None) -> bool:
    proc = _procs.get(pid or "")
    return bool(proc and proc.is_alive())

STATUS_TEXT = {
    "new": "Not started yet.",
    "running": "Running…",
    "needs_fix": "QA or checks still fail after the automatic fix rounds. Your feedback is needed.",
    "awaiting_review": "Passed QA and checks. Review it, then approve or send feedback.",
    "approved": "Approved.",
    "interrupted": "The last run was stopped before it finished (Cancel run or Ctrl+C). The sandbox keeps whatever was done; send feedback to continue.",
    "error": "The last run stopped with an error (see the progress log). The sandbox is untouched; you can send feedback to retry.",
}

LANGUAGES = {".py": "python", ".md": "markdown", ".json": "json", ".toml": "toml", ".yaml": "yaml"}

# Palette: #ecad0a (yellow) / #209dd7 (blue) / #753991 (purple), with Gradio's own grays,
# so it follows light and dark mode.
CSS = """
:root { --et-yellow: #ecad0a; --et-blue: #209dd7; --et-purple: #753991; }
.et-header { border-left: 6px solid var(--et-purple); padding: 4px 0 4px 14px; margin-bottom: 4px; }
.et-header h1 { margin: 0; font-size: 1.6rem; }
.et-header p { margin: 2px 0 0; color: var(--body-text-color-subdued); }
.et-steps { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.et-round { font-weight: 600; margin: 0 0 8px; color: var(--body-text-color); }
.et-step { flex: 1 1 120px; border-radius: 8px; padding: 8px 10px; font-size: 0.9rem;
           border: 1px solid var(--border-color-primary); background: var(--block-background-fill);
           color: var(--body-text-color-subdued); }
.et-step b { display: block; color: var(--body-text-color); }
.et-step.done { border-color: var(--et-blue); }
.et-step.done b::before { content: "✓ "; color: var(--et-blue); }
.et-step.active { border: 2px solid var(--et-yellow); box-shadow: 0 0 0 3px color-mix(in srgb, var(--et-yellow) 25%, transparent); }
.et-step.active b::before { content: "● "; color: var(--et-yellow); animation: et-pulse 1.2s infinite; }
.et-step.attention { border: 2px solid var(--et-purple); }
.et-step.attention b::before { content: "! "; color: var(--et-purple); }
.et-step.error { border: 2px solid #d64545; }
.et-step.error b::before { content: "✕ "; color: #d64545; }
.et-step.skipped { opacity: 0.55; }
@keyframes et-pulse { 50% { opacity: 0.3; } }
.et-diff { font-family: var(--font-mono); font-size: 0.82rem; line-height: 1.45; white-space: pre;
           overflow-x: auto; max-height: 640px; overflow-y: auto; padding: 8px;
           border: 1px solid var(--border-color-primary); border-radius: 8px; background: var(--block-background-fill); }
.et-diff .add { background: color-mix(in srgb, #2e9e5b 18%, transparent); display: block; }
.et-diff .del { background: color-mix(in srgb, #d64545 18%, transparent); display: block; }
.et-diff .hunk { color: var(--et-blue); display: block; }
.et-diff .file { color: var(--et-purple); font-weight: 700; display: block; margin-top: 10px; }
"""


def _theme() -> gr.themes.Base:
    return gr.themes.Soft(primary_hue="sky", secondary_hue="purple", neutral_hue="gray").set(
        button_primary_background_fill="#209dd7",
        button_primary_background_fill_hover="#1a86b8",
        button_primary_background_fill_dark="#209dd7",
        button_primary_background_fill_hover_dark="#1a86b8",
        button_primary_text_color="#ffffff",
        button_primary_text_color_dark="#ffffff",
        slider_color="#753991",
        slider_color_dark="#753991",
        checkbox_background_color_selected="#753991",
        checkbox_background_color_selected_dark="#753991",
    )


# --------------------------------------------------------------------------- #
# Project helpers
# --------------------------------------------------------------------------- #

def _project_choices() -> list[tuple[str, str]]:
    choices = []
    for p in list_projects():
        label = (p.get("title") or "Untitled").strip()[:60]
        choices.append((f"{label} · {p.get('created', '')[:16].replace('T', ' ')}", p["id"]))
    return choices


def _read(pid: str, name: str) -> str:
    path = sandbox_path(pid) / name
    return path.read_text() if path.is_file() else ""


def _current_round_log(pid: str) -> list[str]:
    lines = _read(pid, PROGRESS_FILE).splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if re.search(r"\] Round \d+ started", lines[i]):
            return lines[i:]
    return lines


def _effective_status(state, running: bool) -> str:
    """A saved "running" status with no live run means the run was killed (e.g. Ctrl+C)."""
    if running:
        return "running"
    if state is None:
        return "new"
    return "interrupted" if state.status == "running" else state.status


def _steps_html(pid: str | None, state, running: bool) -> str:
    """Live round and step indicator: Design → Build → QA & checks → Your review."""
    if not pid or state is None:
        return "<div class='et-round'>No project selected</div>"
    log = "\n".join(_current_round_log(pid))
    seen = {
        "design": "Design crew:" in log,
        "build": "Build crew (hierarchical)" in log,
        "qa": "QA crew:" in log or "Checks:" in log,
    }
    errored = "Error:" in log
    order = ["design", "build", "qa", "review"]
    labels = {"design": "Design", "build": "Build", "qa": "QA & checks", "review": "Your review"}
    notes = {"design": "engineering lead", "build": "manager + engineers",
             "qa": "qa_engineer + tests", "review": "approve or give feedback"}
    status = _effective_status(state, running)

    reached = [s for s in order[:3] if seen[s]]
    current = reached[-1] if reached else "design"
    classes = {}
    for step in order:
        if step == "design" and not seen["design"] and seen["build"]:
            classes[step] = "skipped"
            notes["design"] = "kept from earlier"
        elif status == "running":
            idx, cur = order.index(step), order.index(current)
            classes[step] = "done" if idx < cur else ("active" if idx == cur else "")
        elif status in ("error", "interrupted"):
            classes[step] = "error" if step == current else ("done" if order.index(step) < order.index(current) else "")
        else:
            classes[step] = "done"
    if status == "awaiting_review":
        classes["review"], notes["review"] = "attention", "waiting for you"
    elif status == "needs_fix":
        classes["review"], notes["review"] = "attention", "fix rounds used up; your feedback is needed"
    elif status == "approved":
        notes["review"] = "approved"
    elif status in ("running", "error", "interrupted"):
        classes["review"] = ""

    head = f"Round {state.round}"
    if state.max_fix_attempts > 1 or state.fix_attempt > 1:
        head += f" · attempt {state.fix_attempt} of {state.max_fix_attempts}"
    head += " · " + {"running": "running", "awaiting_review": "ready for review", "needs_fix": "needs your feedback",
                     "approved": "approved", "error": "stopped with an error",
                     "interrupted": "stopped before finishing"}.get(status, status)
    boxes = "".join(
        f"<div class='et-step {classes[s]}'><b>{labels[s]}</b>{html.escape(notes[s])}</div>" for s in order)
    return f"<div class='et-round'>{html.escape(head)}</div><div class='et-steps'>{boxes}</div>"


def _diff_html(diff_text: str) -> str:
    if not diff_text.strip():
        return "<div class='et-diff'>No changes recorded for this round.</div>"
    out = []
    for line in diff_text.splitlines():
        esc = html.escape(line) or " "
        if line.startswith("+++") or line.startswith("---"):
            if line.startswith("+++"):
                out.append(f"<span class='file'>{esc[4:]}</span>")
        elif line.startswith("@@"):
            out.append(f"<span class='hunk'>{esc}</span>")
        elif line.startswith("+"):
            out.append(f"<span class='add'>{esc}</span>")
        elif line.startswith("-"):
            out.append(f"<span class='del'>{esc}</span>")
        else:
            out.append(esc + "\n")
    return "<div class='et-diff'>" + "".join(s if s.endswith("\n") or s.startswith("<span") else s + "\n" for s in out) + "</div>"


def _round_choices(pid: str) -> list[tuple[str, int]]:
    return [(f"Round {r}", r) for r in list_round_diffs(sandbox_path(pid))]


def _snapshot(pid: str | None):
    """Values for: project, steps, status, progress, design, QA, checks, file picker, usage, round picker, diff."""
    if not pid:
        return (gr.Dropdown(choices=_project_choices(), value=None), _steps_html(None, None, False),
                "Start a new project, or pick one.", "", "", "", "",
                gr.Dropdown(choices=[], value=None), "", gr.Dropdown(choices=[], value=None), _diff_html(""))
    state = load_state(pid)
    running = _is_running(pid)
    status = _effective_status(state, running)
    lines = [f"**Status:** {STATUS_TEXT.get(status, status)}"]
    if state:
        this_round = [u for u in state.usage if u.get("round") == state.round]
        lines.append(f"**Usage:** this round {describe(this_round)} · project {describe(state.usage)}")
        if state.files_changed:
            lines.append(f"**Changed last round:** {', '.join(state.files_changed)}")
        lines.append(f"**Sandbox:** `sandbox/{pid}/`")
    rounds = _round_choices(pid)
    latest = rounds[0][1] if rounds else None
    return (
        gr.Dropdown(choices=_project_choices(), value=pid, allow_custom_value=True),
        _steps_html(pid, state, running),
        "  \n".join(lines),
        _read(pid, PROGRESS_FILE),
        (state.design if state else "") or "_No design yet._",
        (QAReport(**state.qa_report).to_markdown() if state and state.qa_report else "") or "_No QA report yet._",
        (state.checks_report if state else "") or "No checks run yet.",
        gr.Dropdown(choices=list_files(sandbox_path(pid)), value=None),
        usage_markdown(state.usage) if state else "",
        gr.Dropdown(choices=rounds, value=latest),
        _diff_html(read_round_diff(sandbox_path(pid), latest) if latest else ""),
    )


# --------------------------------------------------------------------------- #
# Running the crews in the background
# --------------------------------------------------------------------------- #

def _run_in_background(**kwargs):
    """Start run_project in its own process; return (project_id, process)."""
    pid = kwargs.get("project_id") or new_project_id(kwargs.get("requirements"), kwargs.get("project_name", ""))
    kwargs["project_id"] = pid
    proc = _MP.Process(target=run_project_in_child, args=(kwargs,), daemon=True)
    proc.start()
    _procs[pid] = proc
    return pid, proc


def _follow(pid: str, proc):
    while proc.is_alive():
        yield _snapshot(pid)
        time.sleep(POLL_SECONDS)
    yield _snapshot(pid)


def _kill(proc) -> None:
    """Stop a run's process and everything it started (its own process group)."""
    if not proc.is_alive():
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (AttributeError, ProcessLookupError, PermissionError):
        proc.terminate()
    proc.join(5)
    if proc.is_alive():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, ProcessLookupError, PermissionError):
            proc.kill()
        proc.join(2)


def cancel_run(pid: str):
    if not pid:
        raise gr.Error("Pick a project first.")
    proc = _procs.get(pid)
    if not proc or not proc.is_alive():
        raise gr.Error("This project has no run in progress.")
    _kill(proc)
    mark_cancelled(pid)
    return _snapshot(pid)


@atexit.register
def _stop_all_runs() -> None:
    for proc in list(_procs.values()):
        _kill(proc)


# --------------------------------------------------------------------------- #
# Launching the generated app
# --------------------------------------------------------------------------- #

_apps: dict[str, tuple[subprocess.Popen, int]] = {}


def _free_port(start: int = 7861) -> int:
    for port in range(start, start + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise gr.Error("No free port found between 7861 and 7960.")


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _app_status(pid: str | None) -> str:
    stamp = time.strftime("%H:%M:%S")
    if not pid or pid not in _apps:
        return f"The generated app is not running. ({stamp})"
    proc, port = _apps[pid]
    url = f"http://127.0.0.1:{port}"
    log_tail = "\n".join(_read(pid, f"{HISTORY_DIR}/app_run.log").splitlines()[-15:])
    if proc.poll() is not None:
        return f"**The generated app stopped** (exit code {proc.returncode}) at {stamp}. Last log lines:\n\n```\n{log_tail}\n```"
    if _port_open(port):
        return f"**Generated app is running:** [{url}]({url}) — open it in a new browser tab. ({stamp})"
    return (f"**Starting the generated app** on {url}… (uv may be installing gradio). "
            f"Click Launch again in a few seconds to refresh. ({stamp})\n\n```\n{log_tail}\n```")


def launch_app(pid: str):
    if not pid:
        raise gr.Error("Pick a project first.")
    if not (sandbox_path(pid) / "app.py").is_file():
        raise gr.Error("This project has no app.py yet.")
    yield f"Launching the generated app… ({time.strftime('%H:%M:%S')})"
    if pid in _apps and _apps[pid][0].poll() is None:
        yield _app_status(pid)  # already running (or starting): just refresh the status
        return
    port = _free_port()
    sandbox = sandbox_path(pid)
    (sandbox / HISTORY_DIR).mkdir(exist_ok=True)
    log = open(sandbox / HISTORY_DIR / "app_run.log", "w")
    env = dict(os.environ, GRADIO_SERVER_PORT=str(port), GRADIO_SERVER_NAME="127.0.0.1",
               PYTHONUNBUFFERED="1",
               # Separate env from the Docker runs' .venv, so neither rebuilds the other's.
               UV_PROJECT_ENVIRONMENT=".venv-host")
    env.pop("VIRTUAL_ENV", None)  # this UI's own venv must not leak into the app's
    proc = subprocess.Popen(["uv", "run", "app.py"], cwd=sandbox, env=env, stdout=log, stderr=subprocess.STDOUT)
    _apps[pid] = (proc, port)
    # Show progress until the app answers on its port, stops, or 90 seconds pass.
    for _ in range(90):
        yield _app_status(pid)
        if proc.poll() is not None or _port_open(port):
            break
        time.sleep(1)
    yield _app_status(pid)


def stop_app(pid: str):
    if pid in _apps:
        proc, _ = _apps.pop(pid)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return _app_status(pid)


@atexit.register
def _stop_all_apps() -> None:
    for pid in list(_apps):
        stop_app(pid)


# --------------------------------------------------------------------------- #
# Event handlers
# --------------------------------------------------------------------------- #

def start_project(reqs: str, name: str, rounds: int):
    if not reqs or not reqs.strip():
        raise gr.Error("Please enter the requirements first.")
    pid, proc = _run_in_background(requirements=reqs, project_name=name or "", max_qa_rounds=int(rounds))
    yield from _follow(pid, proc)


def send_feedback(pid: str, text: str, redesign: bool, rounds: int):
    if not pid:
        raise gr.Error("Pick a project first.")
    if not text or not text.strip():
        raise gr.Error("Please write some feedback first.")
    if _is_running(pid):
        raise gr.Error("This project is still running; wait for it to finish or cancel it.")
    _, proc = _run_in_background(project_id=pid, feedback=text, redesign=redesign, max_qa_rounds=int(rounds))
    yield from _follow(pid, proc)


def approve(pid: str):
    if not pid:
        raise gr.Error("Pick a project first.")
    if _is_running(pid):
        raise gr.Error("This project is still running.")
    approve_project(pid)
    return _snapshot(pid)


def show_file(pid: str, name: str):
    if not pid or not name:
        return gr.Code(value="", language=None)
    suffix = name[name.rfind("."):] if "." in name else ""
    return gr.Code(value=_read(pid, name), language=LANGUAGES.get(suffix))


def show_diff(pid: str, round_no):
    if not pid or not round_no:
        return _diff_html("")
    return _diff_html(read_round_diff(sandbox_path(pid), int(round_no)))


def pick_project(pid: str):
    return (*_snapshot(pid), _app_status(pid))


# --------------------------------------------------------------------------- #
# Layout
# --------------------------------------------------------------------------- #

def build_app() -> gr.Blocks:
    with gr.Blocks(title="Engineering Team") as app:
        gr.HTML("<div class='et-header'><h1>Engineering Team</h1>"
                "<p>The engineering lead designs and manages, the engineers build, QA inspects, "
                "and you give the final word.</p></div>")
        with gr.Row():
            with gr.Column(scale=2):
                reqs = gr.Textbox(label="Requirements", lines=12, value=SAMPLE_REQUIREMENTS.strip())
                project_name = gr.Textbox(label="Project name (optional)", placeholder="e.g. account management",
                                          info="Used as the sandbox folder name; defaults to the first line of the requirements.")
                rounds = gr.Slider(1, 5, value=3, step=1, label="Automatic QA fix rounds per request")
                start_btn = gr.Button("Start new project", variant="primary")
            with gr.Column(scale=3):
                project = gr.Dropdown(label="Project", choices=_project_choices(), value=None)
                steps = gr.HTML(_steps_html(None, None, False))
                status = gr.Markdown("Start a new project, or pick one.")
                progress = gr.Textbox(label="Progress", lines=10, max_lines=20, interactive=False, autoscroll=True)

        with gr.Group():
            with gr.Row():
                launch_btn = gr.Button("Launch generated app", variant="secondary")
                stop_btn = gr.Button("Stop app", variant="secondary")
            app_status = gr.Markdown("The generated app is not running.")

        with gr.Tabs():
            with gr.Tab("Changes"):
                round_pick = gr.Dropdown(label="Round", choices=[], value=None)
                diff_view = gr.HTML(_diff_html(""))
            with gr.Tab("Design"):
                design = gr.Markdown()
            with gr.Tab("QA report"):
                qa = gr.Markdown()
            with gr.Tab("Checks"):
                checks = gr.Textbox(lines=16, max_lines=40, interactive=False, show_label=False)
            with gr.Tab("Usage"):
                usage = gr.Markdown()
            with gr.Tab("Files"):
                file_pick = gr.Dropdown(label="File", choices=[], value=None)
                file_view = gr.Code(language="python", interactive=False, lines=20)

        with gr.Group():
            feedback_text = gr.Textbox(label="Your feedback", lines=4,
                                       placeholder="What should change? The team keeps the existing code and design.")
            redesign = gr.Checkbox(label="Let the engineering lead revise the design too", value=False)
            with gr.Row():
                feedback_btn = gr.Button("Send feedback", variant="primary")
                approve_btn = gr.Button("Approve")
                cancel_btn = gr.Button("Cancel run", variant="stop")

        outputs = [project, steps, status, progress, design, qa, checks, file_pick, usage, round_pick, diff_view]
        start_btn.click(start_project, [reqs, project_name, rounds], outputs)
        feedback_btn.click(send_feedback, [project, feedback_text, redesign, rounds], outputs)
        approve_btn.click(approve, [project], outputs)
        cancel_btn.click(cancel_run, [project], outputs)
        project.input(pick_project, [project], outputs + [app_status])
        file_pick.change(show_file, [project, file_pick], [file_view])
        round_pick.input(show_diff, [project, round_pick], [diff_view])
        launch_btn.click(launch_app, [project], [app_status])
        stop_btn.click(stop_app, [project], [app_status])
    return app


def launch() -> None:
    build_app().queue(default_concurrency_limit=4).launch(theme=_theme(), css=CSS)


if __name__ == "__main__":
    launch()
