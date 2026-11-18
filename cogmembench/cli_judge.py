"""Judge commands and run options: judged scoring under a dollar cap.

``cli.py`` holds only the registration and dispatch lines. A run without the judge options
writes exactly what it wrote before. With ``--judge-budget-usd`` the run's evaluated rows are
judged after the run: recorded verdicts are reused, pending pairs are judged until the cap,
and every trial is marked complete or incomplete. A judged number never falls back to the
deterministic one.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from .config import ROOT
from .evaluators.judge_budget import (
    JUDGE_CONFIG,
    build_judge_provider,
    judge_config_sha256,
    judge_rows,
    load_judge_config,
)
from .evaluators.judge_ledger import load_scenarios, load_trials
from .evaluators.judged import JUDGE_MODEL, PROMPT_VERSION
from .providers.base import ModelProvider
from .reports import build_steering_report, render_steering_markdown


def add_run_options(parser: argparse.ArgumentParser) -> None:
    """Options of ``run-cognitive-v2``."""
    parser.add_argument(
        "--judge-budget-usd",
        type=float,
        help="judge the run's answers after it finishes, spending at most this much; "
        "0 records what is pending and its estimate without any call",
    )
    parser.add_argument(
        "--judge-verdicts",
        action="append",
        default=[],
        help="recorded verdict file or directory to reuse (repeatable)",
    )


def _check_budget(budget: float | None) -> None:
    if budget is not None and budget < 0:
        raise SystemExit("a judge budget cannot be negative")


def _needs_key(budget: float | None) -> None:
    if budget and not os.environ.get("OPENROUTER_API_KEY", "").strip():
        raise SystemExit(
            "judging with a budget above 0 needs OPENROUTER_API_KEY; use 0 to estimate only"
        )


def preflight_run(args: argparse.Namespace) -> None:
    """Fail before the run, not after it, when the judge step could not run."""
    budget = getattr(args, "judge_budget_usd", None)
    if budget is None:
        return
    _check_budget(budget)
    load_judge_config()
    _needs_key(budget)


def _write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
    os.replace(tmp, path)


def _write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def _judge(
    rows: list[dict[str, Any]],
    scenario_paths: list[Path],
    *,
    budget: float,
    verdict_paths: list[Path],
    cache_path: Path | None,
    provider: ModelProvider | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    config = load_judge_config()
    if provider is None and budget > 0:
        provider = build_judge_provider(config)
    judged, ledger = judge_rows(
        rows,
        load_scenarios(scenario_paths),
        verdict_paths=verdict_paths,
        cap_usd=budget,
        provider=provider,
        cache_path=cache_path,
        config=config,
    )
    return judged, ledger.as_dict()


def _summary(ledger: dict[str, Any], ledger_path: Path, cache_path: Path) -> dict[str, Any]:
    """``manifest["judge"]``: what the judge step cost and left unjudged."""
    return {
        "model": JUDGE_MODEL,
        "prompt_version": PROMPT_VERSION,
        "config_sha256": judge_config_sha256(),
        "cap_usd": ledger["cap_usd"],
        "estimate": {
            key: ledger["estimate"][key] for key in ("pending_pairs", "point_usd", "upper_usd")
        },
        "spent_usd": ledger["spent_usd"],
        "calls": ledger["calls"],
        "cached": ledger["cached"],
        "stopped": ledger["stopped"],
        "trials_complete": ledger["trials_complete"],
        "trials_incomplete": ledger["trials_incomplete"],
        "unjudged_pairs": ledger["unjudged_pairs"],
        "ledger": str(ledger_path),
        "verdicts": str(cache_path) if cache_path.exists() else None,
    }


def _judge_run(
    manifest: dict[str, Any],
    *,
    budget: float,
    verdict_paths: list[Path],
    cache_path: Path | None = None,
    ledger_path: Path | None = None,
    provider: ModelProvider | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Judge a finished run in place: evaluated rows, steering report and manifest."""
    artifacts = manifest["artifacts"]
    evaluated = Path(artifacts["evaluated"])
    results_root = evaluated.parent.parent
    run_id = str(manifest["run_id"])
    judged_dir = results_root / "judged"
    cache_path = cache_path or judged_dir / f"verdicts-{run_id}.jsonl"
    ledger_path = ledger_path or judged_dir / f"{run_id}-ledger.json"
    rows = [json.loads(line) for line in evaluated.read_text().splitlines() if line.strip()]
    rows, ledger = _judge(
        rows,
        [Path(manifest["scenario_file"])],
        budget=budget,
        verdict_paths=verdict_paths,
        cache_path=cache_path,
        provider=provider,
    )
    _write_jsonl_atomic(evaluated, rows)
    _write_json(ledger_path, {"run_id": run_id, **ledger})
    steering = build_steering_report(rows)
    Path(artifacts["steering_json"]).write_text(
        json.dumps(steering, indent=2, sort_keys=True) + "\n"
    )
    Path(artifacts["steering_markdown"]).write_text(render_steering_markdown(steering))
    manifest = {**manifest, "judge": _summary(ledger, ledger_path, cache_path)}
    _write_json(results_root / "raw" / f"{run_id}.manifest.json", manifest)
    return manifest, ledger


def judge_after_run(
    args: argparse.Namespace,
    manifest: dict[str, Any],
    *,
    provider: ModelProvider | None = None,
) -> dict[str, Any]:
    """Judge a run that just finished; returns the manifest with its ``judge`` record.

    A judge stop (cap reached, provider error) is recorded and does not change the run's
    exit code: the run itself succeeded.
    """
    budget = float(args.judge_budget_usd)
    _check_budget(budget)
    manifest, _ = _judge_run(
        manifest,
        budget=budget,
        verdict_paths=[Path(path) for path in getattr(args, "judge_verdicts", None) or []],
        provider=provider,
    )
    return manifest


def _paths(values: list[str] | None) -> list[Path]:
    return [
        Path(item.strip())
        for value in values or []
        for item in value.split(",")
        if item.strip()
    ]


def cmd_judge_cognitive_v2(
    args: argparse.Namespace, *, provider: ModelProvider | None = None
) -> int:
    """Judge a run or a set of trials. Exit 1 when anything is left unjudged."""
    budget = float(args.budget_usd)
    _check_budget(budget)
    if provider is None:
        _needs_key(budget)
    verdict_paths = _paths(args.verdicts)
    output = Path(args.output) if args.output else None
    cache = Path(args.cache) if args.cache else None
    if args.run_id:
        if args.trials or args.scenarios:
            raise SystemExit("use either --run-id or --trials with --scenarios, not both")
        results_root = Path(args.results_root) if args.results_root else ROOT / "results"
        manifest_path = results_root / "raw" / f"{args.run_id}.manifest.json"
        if not manifest_path.exists():
            raise SystemExit(f"run manifest not found: {manifest_path}")
        manifest = json.loads(manifest_path.read_text())
        manifest, ledger = _judge_run(
            manifest,
            budget=budget,
            verdict_paths=verdict_paths,
            cache_path=cache,
            ledger_path=output,
            provider=provider,
        )
        print(json.dumps(manifest["judge"], indent=2, sort_keys=True))
    else:
        if not (args.trials and args.scenarios):
            raise SystemExit("give --run-id, or --trials with --scenarios")
        if budget > 0 and cache is None:
            raise SystemExit("--cache is required with --trials when --budget-usd is above 0")
        rows, ledger = _judge(
            load_trials(_paths([args.trials])),
            _paths([args.scenarios]),
            budget=budget,
            verdict_paths=verdict_paths,
            cache_path=cache,
            provider=provider,
        )
        document = {
            "ledger": ledger,
            "trials": [
                {
                    "trial_id": row.get("trial_id"),
                    "scenario_id": row.get("scenario_id"),
                    "family": row.get("family"),
                    "condition": row.get("condition"),
                    "answer_accuracy": row["evaluation"]["metrics"].get("answer_accuracy"),
                    "judged": row["evaluation"]["judged"],
                }
                for row in rows
                if isinstance((row.get("evaluation") or {}).get("judged"), dict)
            ],
        }
        if output:
            _write_json(output, document)
        print(
            json.dumps(
                {key: ledger[key] for key in ("estimate", "spent_usd", "calls", "stopped",
                                             "trials_complete", "trials_incomplete",
                                             "unjudged_pairs")},
                indent=2,
                sort_keys=True,
            )
        )
    return 1 if ledger["unjudged_pairs"] or ledger["trials_incomplete"] else 0


def register(sub: Any) -> None:
    """Add ``judge-cognitive-v2``."""
    judge = sub.add_parser(
        "judge-cognitive-v2",
        help="judge a run's wording misses under a dollar cap; 0 estimates without calls",
    )
    judge.add_argument("--run-id", help="rewrite this run's evaluated rows and steering report")
    judge.add_argument("--results-root")
    judge.add_argument("--trials", help="comma-separated trial JSONL files or directories")
    judge.add_argument("--scenarios", help="comma-separated world JSONL files or directories")
    judge.add_argument(
        "--budget-usd",
        type=float,
        required=True,
        help="most to spend on judge calls; 0 gives the estimate and bounds with no call",
    )
    judge.add_argument(
        "--verdicts", action="append", default=[], help="recorded verdict files to reuse"
    )
    judge.add_argument(
        "--cache",
        help="where new verdicts go (default with --run-id: results/judged/verdicts-<run>.jsonl)",
    )
    judge.add_argument(
        "--output",
        help="ledger JSON (with --trials also per-trial scores; default with --run-id: "
        "results/judged/<run>-ledger.json)",
    )
    judge.set_defaults(func=cmd_judge_cognitive_v2)


__all__ = [
    "JUDGE_CONFIG",
    "add_run_options",
    "cmd_judge_cognitive_v2",
    "judge_after_run",
    "preflight_run",
    "register",
]
