"""Capture latency and memory cost of a trial, and their pooling per arm.

Latency comes from ``usage.metadata.capture_timing``, which the asynchronous natural adapters
write (see ``substrate.capture_timing``). An adapter that ingests synchronously is ``immediate``;
an arm with no memory is ``n/a``; an asynchronous row without timing (older rows) is
``not recorded``.

Memory cost follows one rule per adapter in ``configs/capture_prices.json``. A price that is not
known gives ``unknown``, never 0. A per-world figure is a number only when every trial of the arm
has one; one unknown trial makes the arm ``unknown``, and one lower bound makes it ``>= $x``.
Agent cost is the trial's ``metrics.estimated_inference_cost_usd``; absent means ``unknown``.
Per-world means weigh worlds equally: the mean over worlds of each world's mean over trials.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any

from ..config import ROOT
from ..substrate.capture_timing import nearest_rank

PRICES_PATH = ROOT / "configs" / "capture_prices.json"
COST_KINDS = (
    "none",
    "local",
    "embedding_telemetry",
    "per_1k_submitted_tokens",
    "per_model_tokens",
    "unknown",
)
# The worst status of an arm's trials decides the arm's status, in this order.
_STATUS_ORDER = ("unknown", "non_scientific", "lower_bound", "known", "local", "none")


def load_prices(path: Path | None = None) -> dict[str, Any]:
    document = json.loads(Path(path or PRICES_PATH).read_text())
    if document.get("schema_version") != 1:
        raise ValueError(f"unsupported capture price schema: {document.get('schema_version')}")
    for name, rule in document.get("adapters", {}).items():
        if rule.get("kind") not in COST_KINDS:
            raise ValueError(f"{name}: unknown cost rule {rule.get('kind')!r}")
    return document


@dataclass(frozen=True)
class CostCell:
    usd: float | None
    status: str  # "none" | "local" | "known" | "lower_bound" | "unknown" | "non_scientific"
    source: str


@dataclass(frozen=True)
class CaptureCell:
    memory: bool
    synchronous: bool | None
    recorded: bool
    ready_seconds: list[float] = field(default_factory=list)
    ready_upper_bounds: list[float] = field(default_factory=list)
    server_seconds: list[float] = field(default_factory=list)
    read_wait_seconds: float | None = None


def _metadata(row: dict[str, Any]) -> dict[str, Any]:
    return ((row.get("usage") or {}).get("metadata")) or {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _world(row: dict[str, Any]) -> str:
    return str(row.get("scenario_public_hash") or row.get("scenario_id"))


def _add_usage(*parts: dict[str, Any]) -> dict[str, Any]:
    total: dict[str, dict[str, float]] = {}
    for part in parts:
        for model, usage in part.items():
            into = total.setdefault(str(model), {})
            for key, value in (usage or {}).items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    into[key] = into.get(key, 0) + value
    return total


def trial_memory_cost(row: dict[str, Any], prices: dict[str, Any]) -> CostCell:
    """What this trial's memory cost, by the adapter's rule; unknown is never 0."""
    backend = str(row.get("backend") or "none")
    rule = prices.get("adapters", {}).get(backend)
    if rule is None:
        return CostCell(None, "unknown", f"{backend}: no price rule")
    kind = rule["kind"]
    if kind == "none":
        return CostCell(None, "none", "no memory")
    if kind == "local":
        return CostCell(0.0, "local", f"{backend}: runs locally")
    if kind == "unknown":
        return CostCell(None, "unknown", f"{backend}: {rule.get('note', 'price unknown')}")
    metadata = _metadata(row)
    if kind == "embedding_telemetry":
        embedding = metadata.get("embedding") or {}
        if embedding.get("scientific_evidence") is False or metadata.get(
            "scientific_evidence"
        ) is False:
            return CostCell(None, "non_scientific", f"{backend}: hash embedder, not evidence")
        usd = _number(embedding.get("estimated_embedding_cost_usd"))
        if usd is None:
            return CostCell(None, "unknown", f"{backend}: embedding cost not recorded")
        return CostCell(usd, "known", f"{backend}: embedding telemetry")
    if kind == "per_1k_submitted_tokens":
        tokens = _number(metadata.get("submitted_content_tokens"))
        shared = row.get("shared_ingestion")
        if isinstance(shared, dict):
            snap_tokens = _number(shared.get("snapshot_submitted_content_tokens"))
            if snap_tokens is not None:
                tokens = (tokens or 0.0) + snap_tokens
        if tokens is None:
            return CostCell(None, "unknown", f"{backend}: submitted tokens not recorded")
        usd = tokens / 1000 * float(rule["usd"])
        source = f"{backend}: ${rule['usd']} per 1k submitted tokens"
        if rule.get("source"):
            source += f" ({rule['source']}, read {rule.get('read_on', 'undated')})"
        if rule.get("lower_bound"):
            return CostCell(usd, "lower_bound", source + "; lower bound")
        return CostCell(usd, "known", source)
    # per_model_tokens
    by_model = metadata.get("extraction_by_model")
    shared = row.get("shared_ingestion")
    if isinstance(shared, dict) and isinstance(shared.get("snapshot_extraction_by_model"), dict):
        # Shared ingestion: the group snapshot's extraction, counted once per history, plus
        # this trial's own sessions.
        by_model = _add_usage(by_model if isinstance(by_model, dict) else {},
                              shared["snapshot_extraction_by_model"])  # fmt: skip
    models = rule.get("models") or {}
    if not isinstance(by_model, dict) or not by_model:
        return CostCell(None, "unknown", f"{backend}: extraction usage not recorded")
    usd = 0.0
    for model, usage in by_model.items():
        price = models.get(model)
        if not price:
            return CostCell(None, "unknown", f"{backend}: no price for {model}")
        prompt = _number((usage or {}).get("prompt_tokens"))
        completion = _number((usage or {}).get("completion_tokens"))
        if prompt is None or completion is None:
            return CostCell(None, "unknown", f"{backend}: token counts missing for {model}")
        usd += prompt / 1e6 * float(price["prompt_per_million"])
        usd += completion / 1e6 * float(price["completion_per_million"])
    return CostCell(usd, "known", f"{backend}: extraction tokens at configured model prices")


def trial_capture(row: dict[str, Any]) -> CaptureCell:
    """The capture timing a trial recorded, or why there is none."""
    if str(row.get("backend") or "none") == "none":
        return CaptureCell(memory=False, synchronous=None, recorded=False)
    capabilities = row.get("capabilities") or {}
    asynchronous = capabilities.get("asynchronous_ingestion")
    synchronous = None if asynchronous is None else not asynchronous
    timing = _metadata(row).get("capture_timing")
    if not isinstance(timing, dict):
        return CaptureCell(memory=True, synchronous=synchronous, recorded=False)
    return CaptureCell(
        memory=True,
        synchronous=synchronous,
        recorded=True,
        ready_seconds=[float(value) for value in timing.get("measured_values") or []],
        ready_upper_bounds=[float(value) for value in timing.get("censored_values") or []],
        server_seconds=[float(value) for value in timing.get("server_values") or []],
        read_wait_seconds=_number(timing.get("read_wait_seconds")),
    )


def _per_world_mean(pairs: Iterable[tuple[str, float]]) -> float | None:
    by_world: dict[str, list[float]] = defaultdict(list)
    for world, value in pairs:
        by_world[world].append(value)
    if not by_world:
        return None
    return fmean(fmean(values) for values in by_world.values())


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(value, digits)


def arm_capture(
    rows: list[dict[str, Any]],
    world_of: Callable[[dict[str, Any]], str] = _world,
    *,
    empty_status: str = "not run",
) -> dict[str, Any]:
    """Pooled capture latency of an arm's valid trials.

    ``empty_status`` names an arm with no valid trial: ``not run``, or ``absent`` when the
    adapter lacks the capability.
    """
    if not rows:
        return {"status": empty_status}
    cells = [(world_of(row), trial_capture(row)) for row in rows]
    if not any(cell.memory for _, cell in cells):
        return {"status": "n/a", "synchronous": None}
    memory = [(world, cell) for world, cell in cells if cell.memory]
    if all(cell.synchronous is True for _, cell in memory):
        return {"status": "immediate", "synchronous": True}
    recorded = [(world, cell) for world, cell in memory if cell.recorded]
    ready = [value for _, cell in recorded for value in cell.ready_seconds]
    upper = [value for _, cell in recorded for value in cell.ready_upper_bounds]
    server = [value for _, cell in recorded for value in cell.server_seconds]
    waits = [
        (world, cell.read_wait_seconds)
        for world, cell in recorded
        if cell.read_wait_seconds is not None
    ]
    if not recorded:
        status = "not recorded"
    elif len(recorded) < len(memory):
        status = "partial"
    else:
        status = "ok"
    return {
        "status": status,
        "synchronous": False if any(cell.synchronous is False for _, cell in memory) else None,
        "trials_recorded": len(recorded),
        "trials_not_recorded": len(memory) - len(recorded),
        "measured": len(ready),
        "censored": len(upper),
        "ready_p50_s": _round(nearest_rank(ready, 0.5)),
        "ready_p90_s": _round(nearest_rank(ready, 0.9)),
        "ready_max_s": _round(max(ready)) if ready else None,
        # Every censored value is an upper bound on its own ready time, so the nearest-rank
        # median over measured values and bounds together bounds the true median from above.
        "ready_p50_upper_bound_s": _round(nearest_rank(ready + upper, 0.5)),
        "server_p50_s": _round(nearest_rank(server, 0.5)),
        "server_p90_s": _round(nearest_rank(server, 0.9)),
        "server_observations": len(server),
        "read_wait_s_per_world": _round(_per_world_mean(waits)),
    }


def arm_cost(
    rows: list[dict[str, Any]],
    prices: dict[str, Any],
    world_of: Callable[[dict[str, Any]], str] = _world,
    *,
    empty_status: str = "not run",
) -> dict[str, Any]:
    """Agent and memory cost per world of an arm's valid trials; unknown stays unknown."""
    if not rows:
        return {
            "agent_usd_per_world": None,
            "agent_cost_status": empty_status,
            "memory_usd_per_world": None,
            "memory_cost_status": empty_status,
            "source": "",
        }
    agent = [
        (world_of(row), _number((row.get("metrics") or {}).get("estimated_inference_cost_usd")))
        for row in rows
    ]
    agent_known = all(value is not None for _, value in agent)
    agent_usd = (
        _per_world_mean((world, value) for world, value in agent if value is not None)
        if agent_known
        else None
    )
    cells = [(world_of(row), trial_memory_cost(row, prices)) for row in rows]
    statuses = {cell.status for _, cell in cells}
    status = next(name for name in _STATUS_ORDER if name in statuses)
    memory_usd: float | None = None
    if status in {"known", "local", "lower_bound"}:
        memory_usd = _per_world_mean(
            (world, cell.usd) for world, cell in cells if cell.usd is not None
        )
    sources = sorted({cell.source for _, cell in cells if cell.status == status})
    return {
        "agent_usd_per_world": _round(agent_usd, 6),
        "agent_cost_status": "known" if agent_known else "unknown",
        "memory_usd_per_world": _round(memory_usd, 6),
        "memory_cost_status": status,
        "source": "; ".join(sources),
    }


def format_usd(usd: float | None, status: str) -> str:
    """A cost cell for a table: a number only when it is known."""
    if status == "none":
        return "n/a"
    if status == "local":
        return "local"
    if status == "non_scientific":
        return "not evidence"
    if status in {"not run", "absent"}:
        return status
    if usd is None or status == "unknown":
        return "unknown"
    text = f"${usd:.4f}"
    return f">= {text}" if status == "lower_bound" else text
