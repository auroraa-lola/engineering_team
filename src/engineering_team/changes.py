"""Per-round change tracking for a project sandbox.

Before the build crew runs we snapshot the sandbox's text files; afterwards we
write a unified diff to ``sandbox/<id>/.history/round_<n>.diff``. The flow uses the
list of changed files to catch a build that changed nothing, and the UI shows the
diffs in its Changes tab.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from .tools.sandbox_tools import list_files

HISTORY_DIR = ".history"
# Reports the flow itself writes each round; they are not the team's work.
_IGNORE = {"qa_report.md", "test_summary.md"}
_TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".toml", ".csv", ".yaml", ".yml", ".css", ".html"}


def snapshot(sandbox_dir: Path) -> dict[str, str]:
    files = {}
    for name in list_files(sandbox_dir):
        if name in _IGNORE or Path(name).suffix not in _TEXT_SUFFIXES:
            continue
        try:
            files[name] = (sandbox_dir / name).read_text()
        except (OSError, UnicodeDecodeError):
            continue
    return files


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> tuple[list[str], str]:
    """Return (changed file names, unified diff text)."""
    changed, chunks = [], []
    for name in sorted(set(before) | set(after)):
        old, new = before.get(name), after.get(name)
        if old == new:
            continue
        changed.append(name)
        chunks.append("".join(difflib.unified_diff(
            (old or "").splitlines(keepends=True), (new or "").splitlines(keepends=True),
            fromfile=f"a/{name}" if old is not None else "/dev/null",
            tofile=f"b/{name}" if new is not None else "/dev/null",
        )))
    return changed, "\n".join(c if c.endswith("\n") else c + "\n" for c in chunks)


def save_round_diff(sandbox_dir: Path, round_no: int, diff_text: str) -> None:
    history = sandbox_dir / HISTORY_DIR
    history.mkdir(exist_ok=True)
    (history / f"round_{round_no}.diff").write_text(diff_text)


def list_round_diffs(sandbox_dir: Path) -> list[int]:
    history = sandbox_dir / HISTORY_DIR
    if not history.is_dir():
        return []
    rounds = []
    for p in history.glob("round_*.diff"):
        m = re.fullmatch(r"round_(\d+)\.diff", p.name)
        if m:
            rounds.append(int(m.group(1)))
    return sorted(rounds, reverse=True)


def read_round_diff(sandbox_dir: Path, round_no: int) -> str:
    path = sandbox_dir / HISTORY_DIR / f"round_{round_no}.diff"
    return path.read_text() if path.is_file() else ""
