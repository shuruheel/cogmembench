"""``analyze-paired-worlds``: paired-by-world analysis of two arms from the command line.

Arms come from run files (``--arm``), campaigns (``--campaign``) or RD1 replay JSON
(``--replay``). Rows are loaded, matched to worlds and rescored through ``trial_io`` under
``--scoring-version`` (default: the frozen version); judged metrics are not supported here.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path
from typing import Any

from ..config import ROOT
from ..evaluators import trial_io
from ..evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS
from .world_paired import (
    DEFAULT_METRIC,
    Observation,
    build_paired_analysis,
    observations_from_replay_file,
    observations_from_rows,
    render_paired_markdown,
)

# Adapters whose write path runs a model, so repeated runs give different stores.
EXTRACTING = frozenset(
    {
        "mindgraph-natural",
        "supermemory-natural",
        "mindgraph-v2",
        "mindgraph-native-v2",
        "mem0-oss",
        "zep-cloud",
        "cognee",
    }
)
# Adapters that store what they are given without a model in the write path.
NON_EXTRACTING = frozenset(
    {"none", "reference", "flat", "bm25-content", "summary", "vector", "hybrid"}
)


def add_paired_worlds_parser(sub: Any) -> argparse.ArgumentParser:
    parser = sub.add_parser(
        "analyze-paired-worlds", help="world-paired difference, variance components and design"
    )
    parser.add_argument(
        "--arm",
        action="append",
        default=[],
        metavar="LABEL=GLOB[@CONDITION]",
        help="run files; each file whose rows lack extraction_index is one extraction",
    )
    parser.add_argument(
        "--campaign",
        action="append",
        default=[],
        metavar="DIR[@CONDITION]",
        help="a run-campaign directory; the label is its arm (arm@condition when several)",
    )
    parser.add_argument("--replay", action="append", default=[], metavar="LABEL=PATH_GLOB@ARM")
    parser.add_argument("--treatment", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--pair-on", choices=("world", "extraction"), default="world")
    parser.add_argument("--metric", default=DEFAULT_METRIC)
    parser.add_argument("--scoring-version", choices=SCORING_VERSIONS, default=SCORING_VERSION)
    parser.add_argument("--scenarios", help="worlds to rescore raw rows (dir or JSONL)")
    parser.add_argument("--bootstrap-iterations", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--power", type=float, default=0.8)
    parser.add_argument("--effects", default="0.05,0.10")
    parser.add_argument("--design-extractions", default="1,2,3,5")
    parser.add_argument("--design-agent-trials", default="1,3")
    parser.add_argument(
        "--contrast",
        choices=("auto", "one-extracted", "both-extracted", "same-graph"),
        default="auto",
    )
    parser.add_argument(
        "--baseline-extracts",
        choices=("auto", "yes", "no"),
        default="auto",
        help="whether the baseline's write path runs a model (auto: from condition and adapter)",
    )
    parser.add_argument("--extraction-variance", type=float, help="borrowed extraction variance")
    parser.add_argument("--agent-variance", type=float, help="borrowed agent variance")
    parser.add_argument("--cost-per-world", type=float)
    parser.add_argument("--cost-per-extraction", type=float)
    parser.add_argument("--output", help="JSON path")
    parser.add_argument("--markdown", help="Markdown path")
    parser.set_defaults(func=cmd_analyze_paired_worlds)
    return parser


def _floats(value: str) -> tuple[float, ...]:
    return tuple(float(item) for item in value.split(",") if item.strip())


def int_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(item) for item in value.split(",") if item.strip())


def _resolve(path: str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else ROOT / candidate


def _paths(pattern: str) -> list[Path]:
    paths = sorted(Path(p) for p in glob.glob(str(_resolve(pattern))))
    if not paths:
        raise ValueError(f"no files match {pattern}")
    return paths


def _rows(path: Path) -> list[dict[str, Any]]:
    return trial_io.load_trials([path])


def _scenarios(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    scenarios: dict[str, Any] = {}
    for scenario in trial_io.load_scenarios([_resolve(value)]):
        scenario_id = scenario.public.scenario_id
        if scenario_id in scenarios:
            raise ValueError(
                f"--scenarios holds two worlds with id {scenario_id!r}; give one world set"
            )
        scenarios[scenario_id] = scenario
    return scenarios


def _extracts(conditions: set[str], adapters: set[str]) -> bool | None:
    """False when no row's condition stores anything or no adapter runs a model; True when
    an adapter does; None when it cannot be told."""
    if conditions and not any(
        COGNITIVE_V2_CONDITIONS[c].persistent for c in conditions if c in COGNITIVE_V2_CONDITIONS
    ):
        return False
    if adapters and adapters <= NON_EXTRACTING:
        return False
    if adapters & EXTRACTING:
        return True
    return None


class _Arms:
    def __init__(
        self, metric: str, scenarios: dict[str, Any] | None, scoring_version: str = SCORING_VERSION
    ) -> None:
        self.metric = metric
        self.scoring_version = scoring_version
        self.scenarios = scenarios
        self.observations: dict[str, list[Observation]] = {}
        self.extracts: dict[str, bool | None] = {}
        self.missing: list[dict[str, Any]] = []

    def add(self, label: str, observations: list[Observation], extracts: bool | None) -> None:
        self.observations.setdefault(label, []).extend(observations)
        self.extracts[label] = extracts

    def add_runs(self, spec: str) -> None:
        label, sep, rest = spec.partition("=")
        if not sep:
            raise ValueError(f"--arm needs LABEL=GLOB[@CONDITION], got {spec!r}")
        pattern, _, condition = rest.partition("@")
        observations: list[Observation] = []
        conditions: set[str] = set()
        adapters: set[str] = set()
        for path in _paths(pattern):
            rows = _rows(path)
            chosen = [r for r in rows if not condition or r.get("condition") == condition]
            conditions |= {str(r.get("condition")) for r in chosen}
            adapters |= {str(r["backend"]) for r in chosen if r.get("backend")}
            observations += observations_from_rows(
                rows,
                arm=label,
                metric=self.metric,
                scoring_version=self.scoring_version,
                extraction=path.stem,
                condition=condition or None,
                scenarios=self.scenarios,
                missing=self.missing,
            )
        self.add(label, observations, _extracts(conditions, adapters))

    def add_campaign(self, spec: str) -> None:
        directory, _, condition = spec.partition("@")
        root = _resolve(directory)
        campaign = json.loads((root / "campaign.json").read_text())["spec"]
        conditions = [condition] if condition else list(campaign["conditions"])
        rows = trial_io.load_trials(sorted((root / "evaluated").glob("*.jsonl")))
        for name in conditions:
            label = campaign["arm"] if len(conditions) == 1 else f"{campaign['arm']}@{name}"
            observations = observations_from_rows(
                rows,
                arm=label,
                metric=self.metric,
                scoring_version=self.scoring_version,
                condition=name,
                scenarios=self.scenarios,
                missing=self.missing,
            )
            self.add(label, observations, _extracts({name}, {campaign["adapter"]}))

    def add_replay(self, spec: str) -> None:
        label, sep, rest = spec.partition("=")
        pattern, at, replay_arm = rest.rpartition("@")
        if not sep or not at:
            raise ValueError(f"--replay needs LABEL=PATH_GLOB@ARM, got {spec!r}")
        observations: list[Observation] = []
        for path in _paths(pattern):
            observations += observations_from_replay_file(
                path,
                arm_label=label,
                replay_arm=replay_arm,
                metric=self.metric,
                scoring_version=self.scoring_version,
                extraction=path.stem,
                scenarios=self.scenarios,
            )
        self.add(label, observations, True)


def cmd_analyze_paired_worlds(args: argparse.Namespace) -> int:
    try:
        arms = _Arms(args.metric, _scenarios(args.scenarios), args.scoring_version)
        for spec in args.arm:
            arms.add_runs(spec)
        for spec in args.campaign:
            arms.add_campaign(spec)
        for spec in args.replay:
            arms.add_replay(spec)
        for label in (args.treatment, args.baseline):
            if not arms.observations.get(label):
                raise ValueError(
                    f"no observations for arm {label!r}; have {sorted(arms.observations)}"
                )
        baseline_extracts = {"yes": True, "no": False}.get(
            args.baseline_extracts, arms.extracts.get(args.baseline)
        )
        costs = None
        if args.cost_per_world is not None or args.cost_per_extraction is not None:
            costs = {
                "per_world_usd": args.cost_per_world or 0.0,
                "per_extraction_usd": args.cost_per_extraction or 0.0,
            }
        analysis = build_paired_analysis(
            arms.observations[args.treatment],
            arms.observations[args.baseline],
            pair_on=args.pair_on,
            iterations=args.bootstrap_iterations,
            seed=args.seed,
            alpha=args.alpha,
            power=args.power,
            effects=_floats(args.effects),
            extractions=int_tuple(args.design_extractions),
            agent_trials=int_tuple(args.design_agent_trials),
            costs=costs,
            contrast=args.contrast,
            treatment_extraction_variance=args.extraction_variance,
            baseline_extraction_variance=(args.extraction_variance if baseline_extracts else None),
            agent_variance=args.agent_variance,
            metric=args.metric,
            missing=arms.missing,
            baseline_extracts=baseline_extracts,
            scoring_version=args.scoring_version,
        )
    except (ValueError, FileNotFoundError, KeyError) as error:
        print(f"analyze-paired-worlds: {error}", file=sys.stderr)
        return 2
    text = json.dumps(analysis, indent=2, sort_keys=True)
    if args.output:
        output = _resolve(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n")
    if args.markdown:
        markdown = _resolve(args.markdown)
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(render_paired_markdown(analysis))
    print(text)
    return 0
