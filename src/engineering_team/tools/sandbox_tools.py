"""Sandbox helpers and CrewAI tools.

Each project gets its own sandbox directory at ``<repo>/sandbox/<project_id>/``,
initialised once as a standalone uv project with gradio. Sandboxes are never
wiped by feedback runs; only ``reset_sandbox`` deletes one, explicitly.

Tools are built per sandbox with ``make_sandbox_tools`` so that several crews
(or several projects) can run at the same time without sharing a directory.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from crewai.tools import tool

PROJECT_ROOT = Path(__file__).parents[3]
SANDBOX_ROOT = PROJECT_ROOT / "sandbox"
DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
RUN_TIMEOUT_SECONDS = 300
PROJECT_META = "project.json"

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


# --------------------------------------------------------------------------- #
# Sandbox lifecycle
# --------------------------------------------------------------------------- #

def sandbox_path(project_id: str) -> Path:
    """Return the sandbox directory for a project id (not created here)."""
    if not _SAFE_ID.match(project_id):
        raise ValueError(f"Invalid project id: {project_id!r}")
    return SANDBOX_ROOT / project_id


def make_project_id(name: str) -> str:
    """Turn a project name (or a requirements title) into a unique, readable folder name.

    "Account management!" -> "account_management"; adds _2, _3, ... if that folder exists.
    """
    words = re.findall(r"[a-z0-9]+", name.lower())
    base = "_".join(words)[:40].strip("_") or "project"
    candidate, n = base, 2
    while (SANDBOX_ROOT / candidate).exists():
        candidate, n = f"{base}_{n}", n + 1
    return candidate


def is_initialized(sandbox_dir: Path) -> bool:
    return (sandbox_dir / "pyproject.toml").is_file()


def init_sandbox(sandbox_dir: Path, title: str = "") -> None:
    """Create the sandbox as a uv project with gradio, only if it doesn't exist yet."""
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    if not is_initialized(sandbox_dir):
        # --no-workspace keeps the sandbox independent of this repo's pyproject.
        subprocess.run(
            ["uv", "init", "--bare", "--no-workspace", "--python", "3.13"],
            cwd=sandbox_dir, check=True,
        )
        subprocess.run(["uv", "add", "gradio"], cwd=sandbox_dir, check=True)
    meta_path = sandbox_dir / PROJECT_META
    if not meta_path.exists():
        meta_path.write_text(json.dumps({
            "id": sandbox_dir.name,
            "title": title[:80],
            "created": datetime.now().isoformat(timespec="seconds"),
        }, indent=2))


def reset_sandbox(sandbox_dir: Path, title: str = "") -> None:
    """Wipe one project's sandbox and re-initialise it. Never called on feedback runs."""
    if sandbox_dir.exists():
        shutil.rmtree(sandbox_dir)
    init_sandbox(sandbox_dir, title=title)


def list_projects() -> list[dict]:
    """Projects that have a sandbox, newest first."""
    projects = []
    if SANDBOX_ROOT.is_dir():
        for meta in SANDBOX_ROOT.glob(f"*/{PROJECT_META}"):
            try:
                projects.append(json.loads(meta.read_text()))
            except (OSError, json.JSONDecodeError):
                continue
    return sorted(projects, key=lambda p: p.get("created", ""), reverse=True)


def list_files(sandbox_dir: Path) -> list[str]:
    """Visible files in the sandbox (skips .venv, caches, lock files and metadata)."""
    if not sandbox_dir.is_dir():
        return []
    skip = {PROJECT_META, "uv.lock", ".python-version", "progress.log"}
    return sorted(
        p.name for p in sandbox_dir.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.name not in skip
    )


def _safe_file(sandbox_dir: Path, filename: str) -> Path | None:
    """All files live flat in the sandbox; reject paths that escape it."""
    if not filename or "/" in filename or "\\" in filename or filename in {".", ".."}:
        return None
    return sandbox_dir / filename


def run_python(sandbox_dir: Path, filename: str, timeout: int = RUN_TIMEOUT_SECONDS) -> tuple[int | None, str, str]:
    """Run a sandbox file with `uv run` in an ephemeral Docker container.

    Returns (exit_code, stdout, stderr); exit_code is None on timeout.
    """
    try:
        result = subprocess.run(
            [
                "docker", "run", "--rm",
                "-v", f"{sandbox_dir}:/workspace",
                "-w", "/workspace",
                DOCKER_IMAGE,
                "uv", "run", filename,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return None, stdout, stderr


def format_run(filename: str, code: int | None, stdout: str, stderr: str) -> str:
    if code is None:
        head = f"{filename}: timed out after {RUN_TIMEOUT_SECONDS} seconds."
    else:
        head = f"{filename}: exit code {code}"
    return (
        f"{head}\n\n"
        f"--- stdout ---\n{stdout or '(empty)'}\n\n"
        f"--- stderr ---\n{stderr or '(empty)'}"
    )


# --------------------------------------------------------------------------- #
# CrewAI tools, bound to one sandbox directory
# --------------------------------------------------------------------------- #

def _never_cache(*_args, **_kwargs) -> bool:
    return False


def make_sandbox_tools(sandbox_dir: Path, read_only: bool = False) -> list:
    """Build the sandbox tools for one sandbox directory.

    read_only=True leaves out the write tool (used by the QA engineer, who
    reports problems but never edits code).
    """

    @tool("List Sandbox Files")
    def list_sandbox_files() -> str:
        """
        List the filenames currently in the sandbox directory.

        Returns:
            A newline-separated list of filenames, or a message if the
            sandbox is empty.
        """
        names = list_files(sandbox_dir)
        return "\n".join(names) if names else "The sandbox is empty."

    @tool("Read Sandbox File")
    def read_sandbox_file(filename: str) -> str:
        """
        Read and return the text contents of a file in the sandbox directory.

        Args:
            filename: The name of the file to read (e.g. "solution.py").
        Returns:
            The file's contents, or a message if the file does not exist.
        """
        path = _safe_file(sandbox_dir, filename)
        if path is None or not path.is_file():
            return f"No such file in the sandbox: {filename}"
        return path.read_text()

    @tool("Write Sandbox File")
    def write_sandbox_file(filename: str, content: str) -> str:
        """
        Write text to a file in the sandbox directory, replacing any existing
        file with the same name. All files live in one flat directory.

        Args:
            filename: The name of the file to write (e.g. "solution.py").
            content: The text content to write.
        Returns:
            A confirmation message.
        """
        path = _safe_file(sandbox_dir, filename)
        if path is None:
            return f"Invalid filename (no directories allowed): {filename}"
        path.write_text(content)
        return f"Wrote {len(content)} characters to {filename}."

    @tool("Run Sandbox Python File")
    def run_sandbox_python(filename: str) -> str:
        """
        Execute a Python file from the sandbox directory inside an ephemeral
        Docker container, with the sandbox mounted as the working directory,
        using `uv run` to run the code in the uv project.

        Returns the exit code, stdout, and stderr, clearly labeled. Note that
        Python's unittest module prints test results — including failures and
        tracebacks — to stderr by default, not stdout, so stderr is just as
        important as stdout for understanding what happened.

        Args:
            filename: The name of the Python file to run (e.g. "solution.py").
        Returns:
            A labeled block containing the exit code, stdout, and stderr.
        """
        if _safe_file(sandbox_dir, filename) is None:
            return f"Invalid filename: {filename}"
        return format_run(filename, *run_python(sandbox_dir, filename))

    tools = [list_sandbox_files, read_sandbox_file, run_sandbox_python]
    if not read_only:
        tools.insert(2, write_sandbox_file)

    # Sandbox state changes between calls (files appear/change/run), so caching tool
    # results would feed agents stale data. Opt out of CrewAI's default tool caching.
    for t in tools:
        t.cache_function = _never_cache
    return tools


# --------------------------------------------------------------------------- #
# Deterministic checks (no LLM) used by the flow alongside the QA review
# --------------------------------------------------------------------------- #

def find_test_files(sandbox_dir: Path) -> list[str]:
    return [f for f in list_files(sandbox_dir)
            if f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py"))]


def run_checks(sandbox_dir: Path) -> tuple[bool, str]:
    """Run the unit tests and the Gradio validation script. Returns (all_passed, report)."""
    targets = find_test_files(sandbox_dir)
    if (sandbox_dir / "_validate.py").is_file():
        targets.append("_validate.py")
    if not targets:
        return False, "No test files or _validate.py found in the sandbox."
    ok = True
    parts = []
    for filename in targets:
        code, out, err = run_python(sandbox_dir, filename)
        ok = ok and code == 0
        parts.append(format_run(filename, code, out, err))
    return ok, "\n\n".join(parts)
