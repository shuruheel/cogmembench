"""CLI for the budget sweep: ``run-budget-sweep`` and the ``compare-v2 --sweep`` view.

Only ``register`` is called from ``cli.py``; ``compare-v2 --sweep`` calls ``render_sweep``.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

from .evaluators import trial_io
from .reports.budget_sweep import build_budget_sweep_report, render_budget_sweep_markdown
from .reports.capture_cost import load_prices
from .reports.plots import write_budget_curve_svg
from .runners.budget_sweep import (
    DEFAULT_BUDGETS,
    K_POLICIES,
    SweepRefused,
    SweepSpec,
    SweepSystem,
    run_budget_sweep,
)
from .runners.campaign_cost import CampaignRefused
from .runners.controls import ControlsRefused
from .telemetry.tokens import COUNTERS, DEFAULT_COUNTER
from .validation.reader_qualification import add_run_arguments, run_kwargs


def _budgets(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in text.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"budgets must be integers: {text!r}") from exc


def _server_env(pairs: list[str]) -> dict[str, str]:
    env = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"--server-env needs KEY=VALUE, got {pair!r}")
        env[key] = value
    return env


def cmd_run_budget_sweep(args: argparse.Namespace) -> int:
    try:
        spec = SweepSpec(
            scenarios=Path(args.scenarios),
            sweep_id=args.sweep_id,
            model=args.model,
            budgets=args.budgets,
            k_policy=args.k_policy,
            retrieval_k=args.retrieval_k,
            systems=tuple(SweepSystem.parse(text) for text in args.system or []),
            max_sweep_usd=args.max_sweep_usd,
            acknowledge_estimate=args.acknowledge_estimate,
            allow_reingestion=args.allow_reingestion,
            allow_plain_worlds=args.allow_plain_worlds,
            context_window_tokens=args.context_window_tokens,
            usage_log=Path(args.usage_log) if args.usage_log else None,
            seed=args.seed,
            results_root=Path(args.results_root) if args.results_root else None,
            operating_mode=args.operating_mode,
            observation_turns=args.observation_turns,
            scaffold=args.scaffold,
            model_config=args.model_config,
            provider_base_url=args.provider_base_url,
            prompt_overhead_tokens=args.prompt_overhead_tokens,
            answer_tokens=args.answer_tokens,
            agent_trials=args.agent_trials,
            budget_counter=args.budget_counter,
            shared_ingestion=args.shared_ingestion,
            server_command=tuple(shlex.split(args.server_command or "")),
            server_env=_server_env(args.server_env),
            artifacts_dir=Path(args.artifacts_dir) if args.artifacts_dir else None,
            **run_kwargs(args),
        )
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"run-budget-sweep: {exc}") from exc
    try:
        document = run_budget_sweep(spec)
    except (SweepRefused, CampaignRefused, ControlsRefused) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except RuntimeError as exc:  # ReaderQualificationError, a missing key
        raise SystemExit(str(exc)) from exc
    print(json.dumps({key: document[key] for key in (
        "sweep_id", "budgets", "k_by_budget", "bundles", "spent_usd", "complete",
        "stopped_before", "invalid_trials",
    )}, indent=2, sort_keys=True))  # fmt: skip
    if not document["complete"]:
        return 1
    return 1 if document["invalid_trials"] else 0


def render_sweep(args: argparse.Namespace, usage_ledgers: dict | None = None) -> int:
    """``compare-v2 --sweep``: the sweep's tables instead of one comparison."""
    try:
        worlds = trial_io.load_scenarios([Path(args.worlds)]) if args.worlds else None
        report = build_budget_sweep_report(
            Path(args.sweep),
            worlds,
            metric=args.metric,
            prices=load_prices(Path(args.prices) if args.prices else None),
            allow_mismatched_conditions=args.allow_mismatched_conditions,
            usage_ledgers=usage_ledgers,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise SystemExit(f"compare-v2: {exc}") from exc
    markdown = render_budget_sweep_markdown(report)
    if args.output_json:
        path = Path(args.output_json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.output_markdown:
        path = Path(args.output_markdown)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markdown)
    if args.plot:
        write_budget_curve_svg(report, Path(args.plot))
    print(markdown, end="")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    sweep = sub.add_parser(
        "run-budget-sweep",
        help="run the controls (and named systems) at several read budgets on the same worlds",
    )
    sweep.add_argument("--scenarios", required=True)
    sweep.add_argument("--model", default="deterministic-v1")
    sweep.add_argument("--sweep-id", required=True)
    sweep.add_argument(
        "--budgets",
        type=_budgets,
        default=DEFAULT_BUDGETS,
        help="read budgets in tokens, comma separated (default 300,600,1200,2400)",
    )
    sweep.add_argument(
        "--k-policy",
        choices=K_POLICIES,
        default="fill",
        help="fill: k = retrieval-k x budget / 300 (8, 16, 32, 64); fixed: k = retrieval-k",
    )
    sweep.add_argument("--retrieval-k", type=int, default=8, help="k at 300 tokens")
    sweep.add_argument(
        "--system",
        action="append",
        help="a named system NAME=ADAPTER[:SETTINGS_JSON], e.g. "
        'mindgraph-c0=mindgraph-natural:{"chunk_limit":0}; needs --allow-reingestion',
    )
    sweep.add_argument(
        "--max-sweep-usd",
        type=float,
        help="total cap for the sweep, split between runner runs by their estimates",
    )
    sweep.add_argument(
        "--acknowledge-estimate", type=float, help="the printed estimate, to start a paid sweep"
    )
    sweep.add_argument(
        "--allow-reingestion",
        action="store_true",
        help="run named systems although they ingest the history once per world and budget",
    )
    sweep.add_argument(
        "--allow-plain-worlds",
        action="store_true",
        help="run worlds that are not efficiency worlds; no ratio or window check covers them",
    )
    sweep.add_argument(
        "--context-window-tokens",
        type=int,
        help="the model's context window, when configs/models.yaml does not give one; a paid "
        "sweep needs one",
    )
    sweep.add_argument(
        "--usage-log",
        help="the MindGraph server's MINDGRAPH_LLM_USAGE_LOG; extraction spend per run is read "
        "from it (else the estimate is charged)",
    )
    sweep.add_argument(
        "--shared-ingestion",
        action="store_true",
        help="extract each history group's shared history once, save it as a graph, and run "
        "every member and budget on copies of it (mindgraph-natural systems only)",
    )
    sweep.add_argument(
        "--server-command",
        help="with --shared-ingestion: the command that starts a MindGraph server; the sweep "
        "starts one per snapshot and per member",
    )
    sweep.add_argument(
        "--server-env", action="append", default=[], metavar="KEY=VALUE",
        help="extra environment for the servers the sweep starts; repeatable",
    )  # fmt: skip
    sweep.add_argument(
        "--artifacts-dir",
        help="where snapshots are kept (default $COGMEMBENCH_ARTIFACTS_DIR or "
        "~/.local/share/cogmembench); never inside the repository or a temporary directory",
    )
    sweep.add_argument("--seed", type=int, default=42)
    sweep.add_argument("--results-root")
    sweep.add_argument(
        "--operating-mode", choices=["matched-budget", "natural"], default="natural"
    )
    sweep.add_argument("--observation-turns", choices=["respond", "silent"], default="silent")
    sweep.add_argument("--scaffold", default="canonical-v1")
    sweep.add_argument("--model-config", default="models.yaml")
    sweep.add_argument("--provider-base-url")
    sweep.add_argument(
        "--prompt-overhead-tokens",
        type=int,
        default=500,
        help="prompt tokens per call besides the read context, for the estimate",
    )
    sweep.add_argument(
        "--answer-tokens", type=int, default=150, help="answer tokens per call, for the estimate"
    )
    sweep.add_argument(
        "--budget-counter",
        choices=sorted(COUNTERS),
        default=DEFAULT_COUNTER,
        help="how read budgets are counted, every arm alike: words (one token per word or "
        "punctuation mark, the counter of every result up to 2026-12-08) or o200k (tiktoken's "
        "o200k_base; needs the o200k extra). World sizes and the ratio rule stay in words",
    )
    sweep.add_argument(
        "--agent-trials",
        type=int,
        default=1,
        help="agent answers per read, every arm alike; the extra answers reuse the read and "
        "are never stored. Reports score a world by the mean over its trials. One trial "
        "cannot resolve a group difference under about 0.1 (results of 2026-12-08)",
    )
    add_run_arguments(sweep)
    sweep.set_defaults(func=cmd_run_budget_sweep)
