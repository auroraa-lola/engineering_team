"""Token usage and optional cost estimates for each crew run.

CrewAI keeps a running token count on every agent's LLM. After a crew runs we read
those counts per agent (including the hierarchical manager), so each line knows its
model. Costs are only estimated when you fill in config/prices.yaml.
"""
from __future__ import annotations

from pathlib import Path

import yaml

PRICES_FILE = Path(__file__).parent / "config" / "prices.yaml"


def _model_name(llm) -> str:
    return str(getattr(llm, "model", None) or getattr(llm, "model_name", None) or llm or "unknown")


def _agent_usage(agent) -> dict:
    """Token counters for one agent, whichever LLM backend it uses."""
    llm = getattr(agent, "llm", None)
    summary = None
    if llm is not None and hasattr(llm, "get_token_usage_summary"):
        summary = llm.get_token_usage_summary()
    elif hasattr(agent, "_token_process"):
        summary = agent._token_process.get_summary()
    data = summary.model_dump() if summary is not None and hasattr(summary, "model_dump") else {}
    return {
        "agent": str(getattr(agent, "role", "agent")).strip(),
        "model": _model_name(llm),
        "prompt_tokens": int(data.get("prompt_tokens", 0) or 0),
        "cached_prompt_tokens": int(data.get("cached_prompt_tokens", 0) or 0),
        "completion_tokens": int(data.get("completion_tokens", 0) or 0),
        "requests": int(data.get("successful_requests", 0) or 0),
    }


def load_prices() -> dict:
    try:
        data = yaml.safe_load(PRICES_FILE.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def _price_for(model: str, prices: dict) -> dict | None:
    # Match "openai/gpt-5.5", "gpt-5.5" or the last path segment of either.
    candidates = [model, model.split("/")[-1]]
    for key, value in prices.items():
        if key in candidates or key.split("/")[-1] in candidates:
            if value.get("input") is not None and value.get("output") is not None:
                return value
    return None


def estimate_cost(row: dict, prices: dict) -> float | None:
    price = _price_for(row["model"], prices)
    if not price:
        return None
    cached = row["cached_prompt_tokens"]
    uncached = max(row["prompt_tokens"] - cached, 0)
    cached_rate = price.get("cached_input")
    if cached_rate is None:
        cached_rate = price["input"]
    return (uncached * float(price["input"]) + cached * float(cached_rate)
            + row["completion_tokens"] * float(price["output"])) / 1_000_000


def crew_usage(crew, crew_name: str, round_no: int) -> list[dict]:
    """One row per agent that made LLM calls in this crew run."""
    agents = list(getattr(crew, "agents", []) or [])
    manager = getattr(crew, "manager_agent", None)
    if manager is not None and manager not in agents:
        agents.append(manager)
    prices = load_prices()
    rows = []
    for agent in agents:
        row = _agent_usage(agent)
        if row["requests"] == 0 and row["prompt_tokens"] == 0:
            continue
        row.update(round=round_no, crew=crew_name, cost=estimate_cost(row, prices))
        rows.append(row)
    return rows


def total(rows: list[dict]) -> dict:
    tokens = sum(r["prompt_tokens"] + r["completion_tokens"] for r in rows)
    costs = [r.get("cost") for r in rows]
    known = [c for c in costs if c is not None]
    return {
        "tokens": tokens,
        "requests": sum(r["requests"] for r in rows),
        "cost": sum(known) if known else None,
        "cost_complete": bool(rows) and len(known) == len(costs),
    }


def describe(rows: list[dict]) -> str:
    t = total(rows)
    text = f"{t['tokens']:,} tokens in {t['requests']} requests"
    if t["cost"] is not None:
        text += f", about ${t['cost']:.2f}" + ("" if t["cost_complete"] else " (some models have no price set)")
    return text


def to_markdown(rows: list[dict]) -> str:
    if not rows:
        return "_No usage recorded yet._"
    t = total(rows)
    head = f"**Project total:** {describe(rows)}"
    if t["cost"] is None:
        head += "  \nAdd prices to `config/prices.yaml` to see cost estimates."
    lines = [head, "",
             "| Round | Crew | Agent | Model | Prompt (cached) | Completion | Requests | Cost |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in sorted(rows, key=lambda r: r["round"], reverse=True):
        cost = f"${r['cost']:.3f}" if r.get("cost") is not None else "–"
        lines.append(f"| {r['round']} | {r['crew']} | {r['agent']} | {r['model']} | "
                     f"{r['prompt_tokens']:,} ({r['cached_prompt_tokens']:,}) | {r['completion_tokens']:,} | "
                     f"{r['requests']} | {cost} |")
    return "\n".join(lines)
