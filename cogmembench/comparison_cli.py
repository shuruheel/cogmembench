"""CLI commands for the standard controls bundle and the comparison report.

``run-controls-v2`` runs the four control arms on one scenario file. ``compare-v2`` puts system
runs next to a controls bundle and writes the comparison tables. Only ``register`` is called
from ``cli.py``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .budget_sweep_cli import render_sweep
from .evaluators import trial_io
from .evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from .reports.amortised_cost import parse_usage_ledgers
from .reports.capture_cost import load_prices
from .reports.comparison import (
    build_comparison_report,
    load_bundle,
    load_evaluated,
    load_raw_and_score,
    render_comparison_markdown,
)
from .runners.controls import ControlsRefused, ControlsSpec, run_standard_controls
from .validation.reader_qualification import add_run_arguments, run_kwargs


def cmd_run_controls_v2(args: argparse.Namespace) -> int:
    spec = ControlsSpec(
        scenarios=Path(args.scenarios),
        model=args.model,
        bundle_id=args.bundle_id,
        seed=args.seed,
        results_root=Path(args.results_root) if args.results_root else None,
        retrieval_k=args.retrieval_k,
        retrieval_tokens=args.retrieval_tokens,
        operating_mode=args.operating_mode,
        observation_turns=args.observation_turns,
        scaffold=args.scaffold,
        model_config=args.model_config,
        provider_base_url=args.provider_base_url,
        max_inference_cost_usd=args.max_inference_cost_usd,
        include_matched_transcript=args.include_matched_transcript,
        **run_kwargs(args),
    )
    try:
        document = run_standard_controls(spec)
    except ControlsRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except RuntimeError as exc:  # ReaderQualificationError, a missing key
        raise SystemExit(str(exc)) from exc
    print(json.dumps(document, indent=2, sort_keys=True))
    if not document["dense_embedding"]["scientific_evidence"]:
        print("dense-content used the hash embedder: CI only, not evidence")
    return 1 if document["invalid_trials"] else 0


def cmd_compare_v2(args: argparse.Namespace) -> int:
    try:
        ledgers = parse_usage_ledgers(getattr(args, "usage_ledger", None))
    except ValueError as exc:
        raise SystemExit(f"compare-v2: {exc}") from exc
    if ledgers and not (getattr(args, "amortise", False) or getattr(args, "sweep", None)):
        raise SystemExit("compare-v2: --usage-ledger sets E for --amortise; give --amortise")
    if getattr(args, "sweep", None):
        mixed = [
            flag
            for flag, value in (
                ("--bundle", args.bundle),
                ("--controls", args.controls),
                ("--system", args.system),
                ("--raw-controls", args.raw_controls),
                ("--raw-system", args.raw_system),
                ("--headroom-report", args.headroom_report),
                ("--allow-missing-controls", args.allow_missing_controls),
                ("--include-system-run-controls", args.include_system_run_controls),
            )
            if value
        ]
        if mixed:
            raise SystemExit(
                f"compare-v2: --sweep reads its runs from the sweep manifest; drop {', '.join(mixed)}"
            )
        return render_sweep(args, ledgers)
    if getattr(args, "plot", None):
        raise SystemExit("compare-v2: --plot draws a budget sweep; give --sweep")
    inputs = []
    for bundle in args.bundle or []:
        inputs.extend(load_bundle(Path(bundle)))
    inputs.extend(load_evaluated([Path(path) for path in args.controls or []], "controls"))
    inputs.extend(load_evaluated([Path(path) for path in args.system or []], "system"))
    if (args.raw_controls or args.raw_system) and not args.worlds:
        raise SystemExit("compare-v2: --raw-controls and --raw-system need --worlds")
    try:
        if args.raw_controls:
            raw = [Path(path) for path in args.raw_controls]
            inputs.extend(
                load_raw_and_score(
                    raw, Path(args.worlds), "controls", scoring_version=args.scoring_version
                )
            )
        if args.raw_system:
            raw = [Path(path) for path in args.raw_system]
            inputs.extend(
                load_raw_and_score(
                    raw, Path(args.worlds), "system", scoring_version=args.scoring_version
                )
            )
    except ValueError as exc:  # ComparisonError, or trial_io.HashMismatch
        raise SystemExit(f"compare-v2: {exc}") from exc
    if not inputs:
        raise SystemExit("compare-v2 needs --bundle, --controls, --system or raw rows")
    if args.headroom_report and not args.worlds:
        raise SystemExit("compare-v2: --headroom-report is checked on the worlds; give --worlds")
    try:
        scenarios = trial_io.load_scenarios([Path(args.worlds)]) if args.worlds else None
        headroom = (
            json.loads(Path(args.headroom_report).read_text(encoding="utf-8"))
            if args.headroom_report
            else None
        )
        report = build_comparison_report(
            inputs,
            metric=args.metric,
            prices=load_prices(Path(args.prices) if args.prices else None),
            require_controls=not args.allow_missing_controls,
            include_system_run_controls=args.include_system_run_controls,
            allow_mismatched_conditions=args.allow_mismatched_conditions,
            scenarios=scenarios,
            headroom_report=headroom,
            amortise=getattr(args, "amortise", False),
            usage_ledgers=ledgers,
        )
    except ValueError as exc:  # ComparisonError, or trial_io.HashMismatch
        raise SystemExit(f"compare-v2: {exc}") from exc
    markdown = render_comparison_markdown(report)
    if args.output_json:
        path = Path(args.output_json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.output_markdown:
        path = Path(args.output_markdown)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markdown)
    print(markdown, end="")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    controls = sub.add_parser(
        "run-controls-v2",
        help="run stateless, bm25-content, dense-content and transcript-full on the same worlds",
    )
    controls.add_argument("--scenarios", required=True)
    controls.add_argument("--model", default="deterministic-v1")
    controls.add_argument("--bundle-id")
    controls.add_argument("--seed", type=int, default=42)
    controls.add_argument("--results-root")
    controls.add_argument("--retrieval-k", type=int, default=8)
    controls.add_argument("--retrieval-tokens", type=int, default=1200)
    controls.add_argument(
        "--operating-mode", choices=["matched-budget", "natural"], default="natural"
    )
    controls.add_argument(
        "--observation-turns", choices=["respond", "silent"], default="silent"
    )
    controls.add_argument("--scaffold", default="canonical-v1")
    controls.add_argument("--model-config", default="models.yaml")
    controls.add_argument("--provider-base-url")
    controls.add_argument(
        "--max-inference-cost-usd",
        type=float,
        help="total cap for the bundle (not per run): the estimated embedding spend is "
        "reserved and the rest split between the two runner runs in proportion to their "
        "estimates. With a paid model it must be at least the printed estimate (its priced "
        "part when some price is unknown)",
    )
    controls.add_argument(
        "--include-matched-transcript",
        action="store_true",
        help="also run the transcript cut to the read budget (not a standard control)",
    )
    add_run_arguments(controls)
    controls.set_defaults(func=cmd_run_controls_v2)

    compare = sub.add_parser(
        "compare-v2", help="compare system runs with the standard controls on the same worlds"
    )
    compare.add_argument("--bundle", action="append", help="a .controls.json bundle manifest")
    compare.add_argument("--controls", action="append", help="evaluated rows of control runs")
    compare.add_argument("--system", action="append", help="evaluated rows of system runs")
    compare.add_argument(
        "--raw-controls",
        action="append",
        help="raw trial rows (file or directory) of control runs, scored here under --scoring-version",
    )
    compare.add_argument(
        "--raw-system",
        action="append",
        help="raw trial rows (file or directory) of system runs, scored here under --scoring-version",
    )
    compare.add_argument(
        "--worlds",
        help="scenario .jsonl or directory the rows ran on. Needed for raw rows; with it the "
        "report also has strata (family/tier/recipe) and the headroom gate measured on these "
        "control rows",
    )
    compare.add_argument(
        "--headroom-report",
        help="`cogmembench headroom` report, checked on --worlds through the release check "
        "instead of measuring the gate here; a proxy is refused",
    )
    compare.add_argument(
        "--scoring-version",
        choices=SCORING_VERSIONS,
        default=SCORING_VERSION,
        help="rules for scoring raw rows (docs/SCORING.md); evaluated rows keep their own",
    )
    compare.add_argument(
        "--prices", help="capture price file (default configs/capture_prices.json)"
    )
    compare.add_argument("--metric", default="answer_accuracy")
    compare.add_argument(
        "--allow-missing-controls",
        action="store_true",
        help="print 'not run' for a missing control instead of refusing",
    )
    compare.add_argument(
        "--include-system-run-controls",
        action="store_true",
        help="also take control arms from the system runs",
    )
    compare.add_argument(
        "--allow-mismatched-conditions",
        action="store_true",
        help="compare arms run with different models, modes, turns, scaffolds or read budgets, "
        "with a warning, instead of refusing",
    )
    compare.add_argument("--output-json")
    compare.add_argument("--output-markdown")
    compare.add_argument(
        "--sweep",
        help="a .sweep.json budget sweep manifest: print accuracy by read budget instead "
        "(--worlds defaults to the sweep's scenario file)",
    )
    compare.add_argument("--plot", help="with --sweep: write the accuracy curve as SVG here")
    compare.add_argument(
        "--amortise",
        action="store_true",
        help="add cost per correct answer, amortised over the reads one ingestion serves, "
        "and the break-even reads against the full transcript (the sweep report always has it)",
    )
    compare.add_argument(
        "--usage-ledger",
        action="append",
        metavar="ARM=PATH",
        help="a server usage log whose provider_cost_usd sum, over the arm's trials, is the "
        "arm's E (one ingestion of the history) instead of the capture price file",
    )
    compare.set_defaults(func=cmd_compare_v2)
