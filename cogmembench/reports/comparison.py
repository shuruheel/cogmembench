"""Comparison report: system arms next to the four standard controls, on the same worlds.

Every table includes ``stateless``, ``bm25-content``, ``dense-content`` and ``transcript-full``.
A report without all four is refused unless the caller allows it; a missing arm then shows as
``not run`` with a warning. A family mean is the mean over worlds of each world's mean over its
trials, so worlds weigh equally when repetitions differ. The ``all`` column is the mean over all
worlds, not the mean of the family means.

An arm whose embedder says it is not evidence (the hash embedder used for deterministic-v1 runs)
is labelled ``[hash embedder, not evidence]`` and named in the warnings.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Any

from ..runners.controls import BUNDLE_KIND, CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM

REPORT_KIND = "cogmembench-comparison"
REPORT_SCHEMA_VERSION = 1
NON_PERSISTENT = ("stateless", "transcript", "transcript-full")
CONTROL_SET = (*CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM)
NOT_EVIDENCE = " [hash embedder, not evidence]"
FAMILY_TITLES = {
    "bitemporal_belief_revision": "Bitemporal",
    "recursive_investigation": "Recursive",
    "decision_lineage": "Decision lineage",
}


class ComparisonError(ValueError):
    """The inputs cannot make a fair comparison table."""


@dataclass(frozen=True)
class ComparisonInput:
    rows: list[dict[str, Any]]
    source: str
    role: str  # "controls" or "system"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def load_evaluated(paths: list[Path], role: str) -> list[ComparisonInput]:
    if role not in {"controls", "system"}:
        raise ValueError(f"unknown role: {role}")
    return [ComparisonInput(_read_jsonl(Path(path)), str(path), role) for path in paths]


def load_bundle(bundle_manifest: Path, results_root: Path | None = None) -> list[ComparisonInput]:
    """The evaluated rows of both runs in a standard-controls bundle, with role ``controls``."""
    bundle_manifest = Path(bundle_manifest)
    document = json.loads(bundle_manifest.read_text())
    if document.get("kind") != BUNDLE_KIND:
        raise ComparisonError(f"{bundle_manifest} is not a standard-controls bundle")
    root = Path(results_root) if results_root is not None else bundle_manifest.parent.parent
    return load_evaluated(
        [root / "evaluated" / f"{run_id}.jsonl" for run_id in document["runs"].values()],
        "controls",
    )


def comparison_arm(row: dict[str, Any]) -> str:
    condition = row.get("condition")
    if condition in NON_PERSISTENT:
        return str(condition)
    backend = str(row.get("backend"))
    if condition == "automatic-passive":
        return backend
    return f"{backend}/{condition}"


def _world(row: dict[str, Any]) -> str:
    return str(row.get("scenario_public_hash") or row.get("scenario_id"))


def _embedding(row: dict[str, Any]) -> dict[str, Any]:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    embedding = metadata.get("embedding")
    if isinstance(embedding, dict):
        return embedding
    return {}


def _not_evidence(row: dict[str, Any]) -> bool:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    return (
        metadata.get("scientific_evidence") is False
        or _embedding(row).get("scientific_evidence") is False
    )


def _label(arm: str, embedding_model: str | None) -> str:
    if arm == "stateless":
        return "Stateless"
    if arm == "bm25-content":
        return "Keyword search over session text (bm25-content)"
    if arm == "dense-content":
        return f"Dense search over session text (dense-content, {embedding_model or 'unknown'})"
    if arm == "transcript-full":
        return "Full transcript"
    if arm == MATCHED_TRANSCRIPT_ARM:
        return "Transcript cut to the read budget"
    return arm


def _arm_order(arms: set[str]) -> list[str]:
    controls = [arm for arm in CONTROL_SET if arm in arms]
    return controls + sorted(arms - set(CONTROL_SET))


def build_comparison_report(
    inputs: list[ComparisonInput],
    *,
    metric: str = "answer_accuracy",
    require_controls: bool = True,
    include_system_run_controls: bool = False,
) -> dict[str, Any]:
    """Arm means by family on the worlds every arm shares; refuses an unfair table."""
    rows_by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in inputs:
        for row in item.rows:
            arm = comparison_arm(row)
            if item.role == "controls" and arm not in CONTROL_SET:
                continue
            if item.role == "system" and arm in CONTROL_SET and not include_system_run_controls:
                continue
            rows_by_arm[arm].append(row)

    versions = {
        row["evaluation"].get("scoring_version")
        for rows in rows_by_arm.values()
        for row in rows
        if row.get("valid") and row.get("evaluation", {}).get("scoring_version")
    }
    if len(versions) > 1:
        raise ComparisonError(f"rows mix scoring versions: {sorted(versions)}")

    family_of: dict[str, str] = {}
    worlds_by_arm: dict[str, set[str]] = {}
    for arm, rows in rows_by_arm.items():
        worlds_by_arm[arm] = set()
        for row in rows:
            family_of[_world(row)] = str(row.get("family"))
            worlds_by_arm[arm].add(_world(row))
    systems = [arm for arm in rows_by_arm if arm not in CONTROL_SET]
    required = (
        set().union(*(worlds_by_arm[arm] for arm in systems))
        if systems
        else set(family_of)
    )

    warnings: list[str] = []
    missing: list[dict[str, Any]] = []
    for arm in CONTROL_ARMS:
        uncovered = sorted(required - worlds_by_arm.get(arm, set()))
        if uncovered:
            missing.append({"arm": arm, "worlds": uncovered})
    if missing and require_controls:
        detail = "; ".join(f"{item['arm']} on {len(item['worlds'])} world(s)" for item in missing)
        raise ComparisonError(f"standard controls missing: {detail}")
    for item in missing:
        warnings.append(f"{item['arm']} not run on {len(item['worlds'])} world(s)")

    family_of = {world: family for world, family in family_of.items() if world in required}
    present = set(family_of.values())
    families = [name for name in FAMILY_TITLES if name in present]
    families += sorted(present - set(FAMILY_TITLES))
    arms_present = set(rows_by_arm) | set(CONTROL_ARMS)
    arm_docs: list[dict[str, Any]] = []
    by_family: dict[str, dict[str, Any]] = {}
    invalid_trials: dict[str, int] = {}
    dense_model: str | None = None
    for arm in _arm_order(arms_present):
        rows = [row for row in rows_by_arm.get(arm, []) if _world(row) in required]
        valid = [row for row in rows if row.get("valid")]
        invalid_trials[arm] = sum(
            not row.get("valid") and not row.get("capability_absent") for row in rows
        )
        models = sorted(
            {
                str(_embedding(row)["embedding_model"])
                for row in valid
                if _embedding(row).get("embedding_model")
            }
        )
        embedding_model = ", ".join(models) or None
        if arm == "dense-content":
            dense_model = embedding_model
        scientific = not any(_not_evidence(row) for row in valid)
        notes = [] if scientific else ["hash embedder: CI only, not evidence"]
        if not scientific:
            warnings.append(f"{arm} uses the hash embedder: CI only, not evidence")
        arm_docs.append(
            {
                "arm": arm,
                "kind": "control" if arm in CONTROL_SET else "system",
                "label": _label(arm, embedding_model) + ("" if scientific else NOT_EVIDENCE),
                "scientific": scientific,
                "notes": notes,
            }
        )
        by_family[arm] = _family_cells(rows, valid, metric, families, family_of)

    return {
        "kind": REPORT_KIND,
        "schema_version": REPORT_SCHEMA_VERSION,
        "scoring_version": next(iter(versions), None),
        "metric": metric,
        "worlds": len(required),
        "families": families,
        "inputs": [
            {"source": item.source, "role": item.role, "rows": len(item.rows)} for item in inputs
        ],
        "controls": {
            "complete": not missing,
            "missing": missing,
            "scientific": all(doc["scientific"] for doc in arm_docs if doc["kind"] == "control"),
            "dense_embedding_model": dense_model,
        },
        "arms": arm_docs,
        "by_family": by_family,
        "invalid_trials": invalid_trials,
        "warnings": warnings,
    }


def _family_cells(
    rows: list[dict[str, Any]],
    valid: list[dict[str, Any]],
    metric: str,
    families: list[str],
    family_of: dict[str, str],
) -> dict[str, Any]:
    per_world: dict[str, list[float]] = defaultdict(list)
    trials: dict[str, int] = defaultdict(int)
    for row in valid:
        value = row.get("evaluation", {}).get("metrics", {}).get(metric)
        if value is None:
            continue
        per_world[_world(row)].append(float(value))
        trials[_world(row)] += 1
    absent = {_world(row) for row in rows if row.get("capability_absent")}
    world_means = {world: fmean(values) for world, values in per_world.items()}

    def cell(worlds: list[str]) -> dict[str, Any]:
        scored = [world for world in worlds if world in world_means]
        if scored:
            return {
                "mean": fmean(world_means[world] for world in scored),
                "worlds": len(scored),
                "trials": sum(trials[world] for world in scored),
                "status": "ok",
            }
        status = "absent" if any(world in absent for world in worlds) else "not run"
        return {"mean": None, "worlds": 0, "trials": 0, "status": status}

    cells = {
        family: cell([world for world, name in family_of.items() if name == family])
        for family in families
    }
    cells["all"] = cell(list(family_of))
    return cells


def _fmt(cell: dict[str, Any]) -> str:
    return f"{cell['mean']:.2f}" if cell["status"] == "ok" else cell["status"]


def render_comparison_markdown(report: dict[str, Any]) -> str:
    families = report["families"]
    controls = report["controls"]
    lines = [
        "# Comparison",
        "",
        f"- Worlds: {report['worlds']}",
        f"- Metric: {report['metric']}",
        f"- Scoring version: {report['scoring_version'] or 'unknown'}",
        "- Standard controls: "
        + ("complete" if controls["complete"] else "incomplete")
        + ("" if controls["scientific"] else "; not evidence (hash embedder)"),
    ]
    lines += [f"- Warning: {warning}" for warning in report["warnings"]]
    header = ["Arm", *(FAMILY_TITLES.get(family, family) for family in families), "All", "Worlds"]
    lines += ["", "## By family", "", "| " + " | ".join(header) + " |"]
    lines.append("|" + "|".join("---" for _ in header) + "|")
    for arm in report["arms"]:
        cells = report["by_family"][arm["arm"]]
        values = [_fmt(cells[family]) for family in families]
        lines.append(
            "| "
            + " | ".join([arm["label"], *values, _fmt(cells["all"]), str(cells["all"]["worlds"])])
            + " |"
        )
    return "\n".join(lines) + "\n"
