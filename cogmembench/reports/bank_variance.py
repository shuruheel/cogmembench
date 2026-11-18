"""Variance components and design power of the committed bank runs (natural-v1).

Every number comes from committed raw rows, loaded and rescored through ``trial_io`` (no judge,
no model call), and from the committed RD1 replay files. ``build_bank_variance()`` must
reproduce ``results/aggregated/repetitions-variance-20261117.json`` exactly; a test checks
it. Regenerate with ``python -m cogmembench.reports.bank_variance --write``.

Arms (all on the nine bank worlds):

- ``mindgraph-source-first``: the fourth comparison run (extraction ``fourth``) and the RD1
  live run (extraction ``bank5``): two extractions of one design.
- ``mindgraph-fourth`` and ``mindgraph-bank5``: the same two runs as separate arms.
- ``mindgraph-rerun`` and ``mindgraph-third``: two builds, one extraction each.
- ``bm25-content`` and ``supermemory``: the comparison runs.
- ``stateless``, ``transcript`` and ``transcript-full``: the bank controls; their three runs
  (bank, re-run, third) read the same context, so they count as three agent trials.
- ``replay-omitted`` and ``replay-five``: RD1 replay, one saved graph per world, three agent
  trials per read.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..evaluators import trial_io
from .power import build_design_power, minimum_detectable_effect
from .world_paired import (
    Observation,
    build_paired_analysis,
    observations_from_replay_file,
    observations_from_rows,
    render_design_markdown,
    variance_components,
)

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw"
WORLDS = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
OUTPUT = ROOT / "results" / "aggregated" / "repetitions-variance-20261117"
EFFECTS = (0.05, 0.10)
EXTRACTIONS = (1, 2, 3, 5)
AGENT_TRIALS = (1, 3)
ITERATIONS = 10_000
SEED = 1729
DIGITS = 6
CONTROLS = ("stateless", "transcript", "transcript-full")
ANALYSIS_ORDER = (
    "fourth_minus_bank5",
    "mindgraph_minus_bm25",
    "supermemory_minus_bm25",
    "rerun_minus_third",
    "omitted_minus_five",
)
DESIGN_ORDER = ("system_vs_no_extraction_control", "build_vs_build", "read_change_same_graph")
SYSTEM = "automatic-passive"
# These figures were computed under natural-v1 and stay pinned there. natural-v2 became the
# default on 2026-11-18; it scores all 301 committed answers the same (docs/SCORING.md).
SCORING_VERSION = "natural-v1"


def _scenarios() -> dict[str, Any]:
    return {scenario.public.scenario_id: scenario for scenario in trial_io.load_scenarios([WORLDS])}


def _rows(pattern: str) -> list[dict[str, Any]]:
    paths = sorted(RAW.glob(pattern))
    if not paths:
        raise FileNotFoundError(f"no committed rows match {pattern}")
    return trial_io.load_trials(paths)


def _arm(
    pattern: str, *, arm: str, extraction: str, scenarios: dict[str, Any], condition: str = SYSTEM
) -> list[Observation]:
    return observations_from_rows(
        _rows(pattern),
        arm=arm,
        extraction=extraction,
        condition=condition,
        scenarios=scenarios,
        scoring_version=SCORING_VERSION,
    )


def _relabel(observations: list[Observation], *, arm: str | None = None, **changes: Any):
    return [
        Observation(
            row.family,
            row.world,
            arm or row.arm,
            changes.get("extraction", row.extraction),
            changes.get("agent_trial", row.agent_trial),
            row.value,
            row.world_hash,
        )
        for row in observations
    ]


def bank_observations() -> dict[str, list[Observation]]:
    """Observations per arm from the committed files (rescored with natural-v1)."""
    scenarios = _scenarios()
    fourth = _arm(
        "natural-bank-20261112-comparison/mindgraph-fourth-*.jsonl",
        arm="mindgraph-fourth",
        extraction="fourth",
        scenarios=scenarios,
    )
    bank5 = _arm(
        "natural-bank-20261112-rd1/live/bank5-*.jsonl",
        arm="mindgraph-bank5",
        extraction="bank5",
        scenarios=scenarios,
    )
    arms: dict[str, list[Observation]] = {
        "mindgraph-source-first": _relabel(fourth + bank5, arm="mindgraph-source-first"),
        "mindgraph-fourth": fourth,
        "mindgraph-bank5": bank5,
        "mindgraph-rerun": _arm(
            "natural-bank-20261112/rerun-*.jsonl",
            arm="mindgraph-rerun",
            extraction="rerun",
            scenarios=scenarios,
        ),
        "mindgraph-third": _arm(
            "natural-bank-20261112/third-*.jsonl",
            arm="mindgraph-third",
            extraction="third",
            scenarios=scenarios,
        ),
        "bm25-content": _arm(
            "natural-bank-20261112-comparison/bm25content-*.jsonl",
            arm="bm25-content",
            extraction="none",
            scenarios=scenarios,
        ),
        "supermemory": _arm(
            "natural-bank-20261112-comparison/supermemory-*.jsonl",
            arm="supermemory",
            extraction="supermemory",
            scenarios=scenarios,
        ),
    }
    for control in CONTROLS:
        trials = []
        for index, run in enumerate(("bank", "rerun", "third")):
            observations = _arm(
                f"natural-bank-20261112/{run}-*.jsonl",
                arm=control,
                extraction="none",
                condition=control,
                scenarios=scenarios,
            )
            trials += _relabel(observations, agent_trial=index)
        arms[control] = trials
    for replay_arm in ("omitted", "five"):
        observations = []
        for path in sorted((RAW / "natural-bank-20261112-rd1" / "replay").glob("*.json")):
            observations += observations_from_replay_file(
                path,
                arm_label=f"replay-{replay_arm}",
                replay_arm=replay_arm,
                extraction="saved-graph",
                scenarios=scenarios,
                scoring_version=SCORING_VERSION,
            )
        arms[f"replay-{replay_arm}"] = observations
    return arms


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, DIGITS)
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(item) for item in value]
    return value


PROVISIONAL = "Provisional: nine worlds that fail the headroom gate; not a campaign size."


def build_bank_variance() -> dict[str, Any]:
    arms = bank_observations()

    # Agent variance: pooled within (world, read) over the two RD1 replay arms.
    replay = _relabel(arms["replay-omitted"], arm="replay", extraction="omitted")
    replay += _relabel(arms["replay-five"], arm="replay", extraction="five")
    agent = variance_components(replay).agent
    assert agent is not None
    source_first = variance_components(arms["mindgraph-source-first"], agent_variance=agent)
    build_change = variance_components(
        _relabel(arms["mindgraph-rerun"] + arms["mindgraph-third"], arm="mindgraph-builds"),
        agent_variance=agent,
    )
    extraction = source_first.extraction
    assert extraction is not None

    common = {
        "iterations": ITERATIONS,
        "seed": SEED,
        "effects": EFFECTS,
        "extractions": EXTRACTIONS,
        "agent_trials": AGENT_TRIALS,
        "agent_variance": agent,
        "scoring_version": SCORING_VERSION,
    }
    analyses = {
        "fourth_minus_bank5": build_paired_analysis(
            arms["mindgraph-fourth"],
            arms["mindgraph-bank5"],
            contrast="both-extracted",
            treatment_extraction_variance=extraction,
            baseline_extraction_variance=extraction,
            **common,
        ),
        "mindgraph_minus_bm25": build_paired_analysis(
            arms["mindgraph-source-first"],
            arms["bm25-content"],
            baseline_extracts=False,
            **common,
        ),
        "supermemory_minus_bm25": build_paired_analysis(
            arms["supermemory"],
            arms["bm25-content"],
            treatment_extraction_variance=extraction,
            baseline_extracts=False,
            **common,
        ),
        "rerun_minus_third": build_paired_analysis(
            arms["mindgraph-rerun"],
            arms["mindgraph-third"],
            contrast="both-extracted",
            treatment_extraction_variance=extraction,
            baseline_extraction_variance=extraction,
            **common,
        ),
        "omitted_minus_five": build_paired_analysis(
            arms["replay-omitted"], arms["replay-five"], pair_on="extraction", **common
        ),
    }
    components = {
        name: variance_components(observations, agent_variance=agent).as_dict()
        for name, observations in sorted(arms.items())
    }
    summary = {
        "agent": agent,
        "extraction": extraction,
        "extraction_across_build_change": build_change.extraction,
        "world_mindgraph": source_first.world,
        "interaction_mindgraph_minus_bm25": analyses["mindgraph_minus_bm25"]["components"][
            "contrast"
        ]["interaction"],
        "interaction_rerun_minus_third": analyses["rerun_minus_third"]["components"]["contrast"][
            "interaction"
        ],
        "same_graph_difference_variance": analyses["omitted_minus_five"]["components"]["contrast"][
            "difference_variance"
        ],
    }
    designs = {
        "system_vs_no_extraction_control": build_design_power(
            {
                "interaction": summary["interaction_mindgraph_minus_bm25"],
                "extraction": extraction,
                "agent": agent,
            },
            effects=EFFECTS,
            extractions=EXTRACTIONS,
            agent_trials=AGENT_TRIALS,
            contrast="one-extracted",
            observed_worlds=9,
        ),
        "build_vs_build": build_design_power(
            {
                "interaction": summary["interaction_rerun_minus_third"],
                "extraction": extraction,
                "agent": agent,
            },
            effects=EFFECTS,
            extractions=EXTRACTIONS,
            agent_trials=AGENT_TRIALS,
            contrast="both-extracted",
            observed_worlds=9,
        ),
        "read_change_same_graph": build_design_power(
            {
                "interaction": analyses["omitted_minus_five"]["components"]["contrast"][
                    "interaction"
                ],
                "extraction": 0.0,
                "agent": agent,
            },
            effects=EFFECTS,
            extractions=(1,),
            agent_trials=AGENT_TRIALS,
            contrast="same-graph",
            observed_worlds=9,
        ),
    }
    resolves = {
        name: {
            str(n): {
                f"E={row['extractions']},A={row['agent_trials']}": minimum_detectable_effect(
                    n, row["variance"]
                )
                for row in design["rows"]
            }
            for n in (9, 20, 50, 100)
        }
        for name, design in designs.items()
    }
    document = {
        "provisional": True,
        "note": PROVISIONAL,
        "headroom_gate": "failed",
        "schema_version": 1,
        "scoring_version": SCORING_VERSION,
        "metric": "answer_accuracy",
        "worlds": 9,
        "sources": [
            "results/raw/natural-bank-20261112/{bank,rerun,third}-*.jsonl",
            "results/raw/natural-bank-20261112-comparison/*.jsonl",
            "results/raw/natural-bank-20261112-rd1/live/bank5-*.jsonl",
            "results/raw/natural-bank-20261112-rd1/replay/*.json",
        ],
        "summary": summary,
        "components": components,
        "analyses": analyses,
        "designs": designs,
        "mde_by_worlds": resolves,
    }
    return _rounded(document)


def _f(value: Any, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_markdown(document: dict[str, Any]) -> str:
    s = document["summary"]
    lines = [
        "# Repetitions: variance on the bank worlds (natural-v1)",
        "",
        PROVISIONAL,
        "",
        "Generated by `python -m cogmembench.reports.bank_variance --write` from committed raw",
        "rows, rescored with `evaluate_outcome_v2` (deterministic `answer_accuracy`, no judge, no",
        "model call). Nine worlds, three families. Planning figures: two-sided alpha 0.05, power",
        "0.8, normal approximation with Guenther's small-sample term.",
        "",
        "## Variance components",
        "",
        "| Quantity | Value | SD |",
        "|---|---:|---:|",
    ]
    rows = [
        ("Agent, same context, three trials (RD1 replay, omitted and five pooled)", s["agent"]),
        ("Extraction, re-extraction of one design (fourth vs bank5)", s["extraction"]),
        (
            "Extraction across a write-side build change (re-run vs third; upper bound)",
            s["extraction_across_build_change"],
        ),
        ("Between worlds, MindGraph (fourth + bank5)", s["world_mindgraph"]),
        ("World x system, MindGraph minus bm25-content", s["interaction_mindgraph_minus_bm25"]),
        ("World x build, re-run minus third", s["interaction_rerun_minus_third"]),
        (
            "Same-graph read change, omitted minus five (variance of differences)",
            s["same_graph_difference_variance"],
        ),
    ]
    for label, value in rows:
        sd = None if value is None else value**0.5
        lines.append(f"| {label} | {_f(value, 4)} | {_f(sd, 2)} |")
    lines += [
        "",
        "## Paired differences by world",
        "",
        "| Contrast | Worlds | Mean | 95% world bootstrap CI | Sign-flip p (exact) |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in ANALYSIS_ORDER:
        analysis = document["analyses"][name]
        ci = analysis["bootstrap"]["ci"]
        lines.append(
            f"| {analysis['treatment']} - {analysis['baseline']} | {len(analysis['per_world'])} "
            f"| {_f(analysis['mean_difference'])} | [{_f(ci[0])}, {_f(ci[1])}] "
            f"| {_f(analysis['sign_flip']['p_value'])} |"
        )
    titles = {
        "system_vs_no_extraction_control": "System vs a control with no extraction",
        "build_vs_build": "Build vs build, separate extractions",
        "read_change_same_graph": "Read-side change on the same saved graphs",
    }
    lines += ["", "## Worlds needed", ""]
    for name in DESIGN_ORDER:
        design = document["designs"][name]
        lines += [f"### {titles[name]}", "", render_design_markdown(design), ""]
    lines += [
        "## What n worlds resolve (MDE)",
        "",
        "| Contrast | E, A | n=9 | n=20 | n=50 | n=100 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for name in DESIGN_ORDER:
        by_n = document["mde_by_worlds"][name]
        for design_key in by_n["9"]:
            cells = " | ".join(_f(by_n[n][design_key], 2) for n in ("9", "20", "50", "100"))
            lines.append(f"| {titles[name]} | {design_key} | {cells} |")
    lines += [
        "",
        "## How to read this",
        "",
        "- Each variance comes from nine worlds. A 95% interval for a variance on 8 degrees of",
        "  freedom spans about 0.46x to 3.7x the estimate.",
        "- The bank worlds fail the headroom gate: many scores sit near 1.0, which shrinks",
        "  variance. Worlds with more headroom will likely need more.",
        "- fourth and bank5 also differ in build (debug vs release) and in windows requested",
        "  (12 vs 5). The extraction variance is an upper bound for a pure re-extraction.",
        "- Supermemory was extracted once per world. Its row borrows MindGraph's extraction",
        "  variance; Supermemory's own is not measured.",
        "- Agent variance is pooled from the replay reads. The control arms (three runs of the",
        "  same context) give their own agent variance under `components`.",
        "- Between systems, nine worlds resolve only differences of about 0.25. The published",
        "  nine-world gaps between systems (0.01 to 0.08) are within noise.",
        "- Read-side changes measured on saved graphs remove extraction variance. There nine",
        "  worlds resolve a few hundredths.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cogmembench.reports.bank_variance")
    parser.add_argument("--write", action="store_true", help="write the committed JSON and MD")
    args = parser.parse_args(argv)
    document = build_bank_variance()
    text = json.dumps(document, indent=1, sort_keys=True) + "\n"
    if args.write:
        OUTPUT.with_suffix(".json").write_text(text, encoding="utf-8")
        OUTPUT.with_suffix(".md").write_text(render_markdown(document), encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
