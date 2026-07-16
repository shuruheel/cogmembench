from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from .agents import CONDITIONS, CORE_CONDITIONS
from .config import ROOT, load_config
from .evaluators import evaluate_trial, evaluate_trial_v2
from .reports import (
    aggregate_results,
    compare_repetitions,
    load_evaluated_runs,
    render_development_v2_report,
    render_repetition_report,
    render_report,
)
from .reports.plots import write_task_success_svg
from .runners import BenchmarkRunner
from .scenarios.generators import generate_development_v2, generate_suite
from .scenarios.schema import load_jsonl, save_jsonl
from .trajectory import export_trajectories


def _latest(run_id: str) -> str:
    if run_id == "latest":
        path = ROOT / "results" / "LATEST"
        if not path.exists():
            raise SystemExit("no latest run")
        return path.read_text().strip()
    return run_id


def _scenario_path(scale: str, seed: int) -> Path:
    folder = "held_out" if scale == "publication" else "fixtures"
    return ROOT / "scenarios" / folder / f"{scale}-{seed}.jsonl"


def cmd_inspect(_: argparse.Namespace) -> int:
    audit = ROOT.parent / "docs" / "cogmembench" / "REPOSITORY_AUDIT.md"
    print(json.dumps({"package_root": str(ROOT), "audit": str(audit), "audit_exists": audit.exists(), "conditions": CONDITIONS, "backend_labels": ["reference", "mindgraph-local", "mindgraph-cloud"]}, indent=2))
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    scales = load_config("scales.yaml")
    if args.scale not in scales:
        raise SystemExit(f"unknown scale {args.scale}")
    config = scales[args.scale]
    generator_seeds = (
        [int(item) for item in args.generator_seeds.split(",") if item.strip()]
        if getattr(args, "generator_seeds", None)
        else list(config["seeds"])
    )
    if getattr(args, "generator_version", None) == "development-v2":
        if args.scale != "development":
            raise SystemExit("development-v2 generator requires --scale development")
        scenarios = generate_development_v2(
            args.seed,
            int(config["max_agent_steps"]),
            int(getattr(args, "v2_variants", None) or 10),
        )
    else:
        scenarios = generate_suite(
            args.scale,
            args.seed,
            int(config["variants_per_family"]),
            generator_seeds,
            int(config["max_agent_steps"]),
        )
    path = Path(args.output) if args.output else _scenario_path(args.scale, args.seed)
    save_jsonl(path, scenarios)
    print(json.dumps({"path": str(path), "scenarios": len(scenarios), "families": 4, "seed": args.seed}, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    path = Path(args.scenarios) if args.scenarios else _scenario_path(args.scale, args.seed)
    if not path.exists():
        cmd_generate(argparse.Namespace(scale=args.scale, seed=args.seed, output=str(path)))
    conditions = [item.strip() for item in args.conditions.split(",") if item.strip()]
    runner = BenchmarkRunner(scale=args.scale, model=args.model, conditions=conditions, backend=args.backend, base_seed=args.seed, provider_base_url=args.provider_base_url, resume=args.resume, run_id=args.run_id, protocol_lock=args.protocol_lock)
    manifest = runner.run(path)
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


def _load_run(
    run_id: str, *, prefer_evaluated: bool = True
) -> tuple[list[dict], dict]:
    run_id = _latest(run_id)
    raw = ROOT / "results" / "raw" / f"{run_id}.jsonl"
    manifest = ROOT / "results" / "raw" / f"{run_id}.manifest.json"
    evaluated = ROOT / "results" / "evaluated" / f"{run_id}.jsonl"
    source = evaluated if prefer_evaluated and evaluated.exists() else raw
    loaded = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    by_trial: dict[str, dict] = {}
    without_trial: list[dict] = []
    for row in loaded:
        if row.get("trial_id"):
            by_trial[row["trial_id"]] = row
        else:
            without_trial.append(row)
    rows = without_trial + list(by_trial.values())
    return rows, json.loads(manifest.read_text())


def cmd_evaluate(args: argparse.Namespace) -> int:
    # Evaluation must always rebuild from the append-only raw log. A resumed run
    # can append successful retries after an evaluated artifact was generated;
    # reading that stale artifact would preserve the superseded failure rows.
    rows, manifest = _load_run(args.run_id, prefer_evaluated=False)
    scenarios = {
        scenario.public.scenario_id: scenario
        for scenario in load_jsonl(Path(manifest["scenario_file"]))
    }
    trace_path = ROOT / "results" / "traces" / f"{manifest['run_id']}.jsonl"
    trace_segments: dict[tuple[str, str], list[list[SimpleNamespace]]] = {}
    current_segment: list[SimpleNamespace] | None = None
    current_key: tuple[str, str] | None = None
    if trace_path.exists():
        for line in trace_path.read_text().splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            event = SimpleNamespace(**data)
            if event.event_type == "model_call" and event.scenario_id:
                key = (event.scenario_id, event.condition)
                if key != current_key:
                    current_key = key
                    current_segment = []
                    trace_segments.setdefault(key, []).append(current_segment)
            if current_segment is not None:
                current_segment.append(event)
    for row in rows:
        if not row.get("valid") or row["scenario_id"] not in scenarios:
            continue
        segments = trace_segments.get((row["scenario_id"], row["condition"]), [[]])
        evaluator = (
            evaluate_trial_v2
            if manifest.get("protocol_lock", {}).get("evaluator_version")
            == "development-v2"
            else evaluate_trial
        )
        row["evaluation"] = evaluator(
            row,
            scenarios[row["scenario_id"]],
            segments[-1],
        )
    evaluated_path = ROOT / "results" / "evaluated" / f"{manifest['run_id']}.jsonl"
    evaluated_path.parent.mkdir(parents=True, exist_ok=True)
    evaluated_path.write_text(
        "".join(json.dumps(row, sort_keys=True, default=str) + "\n" for row in rows)
    )
    invalid = [row for row in rows if not row.get("valid") or not row.get("evaluation")]
    print(json.dumps({"run_id": manifest["run_id"], "trials": len(rows), "evaluated": len(rows) - len(invalid), "invalid": len(invalid), "artifact": str(evaluated_path)}, indent=2))
    return 1 if invalid else 0


def cmd_report(args: argparse.Namespace) -> int:
    rows, manifest = _load_run(args.run_id)
    rows = [row for row in rows if row.get("valid") and row.get("evaluation", {}).get("metrics")]
    weights = load_config("metrics.yaml")["composite"]
    aggregate = aggregate_results(rows, weights)
    out_json = ROOT / "results" / "aggregated" / f"{manifest['run_id']}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(aggregate, indent=2, sort_keys=True, allow_nan=False))
    report_path = ROOT.parent / "docs" / "cogmembench" / "RESULTS.md"
    report_path.write_text(
        render_development_v2_report(aggregate, manifest)
        if manifest.get("protocol_lock", {}).get("evaluator_version") == "development-v2"
        else render_report(aggregate, manifest)
    )
    plot = write_task_success_svg(aggregate, ROOT / "results" / "plots" / f"{manifest['run_id']}-task-success.svg")
    print(json.dumps({"aggregate": str(out_json), "report": str(report_path), "plot": str(plot)}, indent=2))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    run_ids = [item.strip() for item in args.run_ids.split(",") if item.strip()]
    runs = load_evaluated_runs(ROOT, run_ids)
    comparison = compare_repetitions(runs, load_config("metrics.yaml")["composite"])
    out_json = ROOT / "results" / "aggregated" / f"{args.output_id}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(comparison, indent=2, sort_keys=True, allow_nan=False))
    report_path = ROOT.parent / "docs" / "cogmembench" / "RESULTS.md"
    report_path.write_text(render_repetition_report(comparison))
    print(json.dumps({"aggregate": str(out_json), "report": str(report_path)}, indent=2))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    scenarios = load_jsonl(Path(args.scenarios) if args.scenarios else _scenario_path(args.scale, args.seed))
    chosen = [scenario for scenario in scenarios if scenario.public.scenario_id == args.scenario]
    if not chosen:
        raise SystemExit(f"scenario not found: {args.scenario}")
    temp = ROOT / "results" / "raw" / f"replay-{args.scenario}.jsonl"
    save_jsonl(temp, chosen)
    runner = BenchmarkRunner(scale=args.scale, model=args.model, conditions=[args.condition], backend=args.backend, base_seed=args.seed, run_id=f"replay-{args.scenario}-{args.condition}")
    print(json.dumps(runner.run(temp), indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    path = export_trajectories(_latest(args.run_id), ROOT)
    print(path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cogmembench")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect")
    inspect.set_defaults(func=cmd_inspect)
    generate = sub.add_parser("generate")
    generate.add_argument("--scale", default="smoke")
    generate.add_argument("--seed", type=int, default=42)
    generate.add_argument("--output")
    generate.add_argument(
        "--generator-seeds",
        help="comma-separated scenario generator seeds; defaults to the scale configuration",
    )
    generate.add_argument(
        "--generator-version",
        choices=["development-v2"],
    )
    generate.add_argument("--v2-variants", type=int)
    generate.set_defaults(func=cmd_generate)
    run = sub.add_parser("run")
    run.add_argument("--scale", default="smoke")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--model", default="deterministic-v1")
    run.add_argument("--conditions", default=",".join(CORE_CONDITIONS))
    run.add_argument("--backend", choices=["reference", "mindgraph-local", "mindgraph-cloud"], default="reference")
    run.add_argument("--provider-base-url")
    run.add_argument("--scenarios")
    run.add_argument("--resume", action="store_true")
    run.add_argument("--run-id")
    run.add_argument("--protocol-lock")
    run.set_defaults(func=cmd_run)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--run-id", required=True)
    evaluate.set_defaults(func=cmd_evaluate)
    report = sub.add_parser("report")
    report.add_argument("--run-id", required=True)
    report.set_defaults(func=cmd_report)
    compare = sub.add_parser("compare")
    compare.add_argument("--run-ids", required=True)
    compare.add_argument("--output-id", required=True)
    compare.set_defaults(func=cmd_compare)
    replay = sub.add_parser("replay")
    replay.add_argument("--scenario", required=True)
    replay.add_argument("--condition", choices=CONDITIONS, required=True)
    replay.add_argument("--scale", default="smoke")
    replay.add_argument("--seed", type=int, default=42)
    replay.add_argument("--model", default="deterministic-v1")
    replay.add_argument("--backend", default="reference")
    replay.add_argument("--scenarios")
    replay.set_defaults(func=cmd_replay)
    export = sub.add_parser("export-trajectories")
    export.add_argument("--run-id", required=True)
    export.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
