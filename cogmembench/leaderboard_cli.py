"""Commands for the leaderboard: ``leaderboard-row`` and ``leaderboard``."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evaluators import trial_io
from .evaluators.judged import PROMPT_VERSION, CachedVerdicts
from .evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from .reports.leaderboard import (
    build_leaderboard,
    build_row,
    reader_qualification_from_record,
    render_leaderboard_markdown,
    validate_row,
)
from .scenarios.split import load_commitments

DEFAULT_JUDGE_MODEL = "openai/gpt-5.5"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _optional_cost(args: argparse.Namespace) -> dict[str, Any] | None:
    if args.cost_total_per_world is None:
        return None
    return {
        "total_usd_per_world": args.cost_total_per_world,
        "status": args.cost_status,
        "extraction_usd_per_world": args.cost_extraction_per_world,
        "agent_usd_per_world": args.cost_agent_per_world,
        "source": args.cost_source,
    }


def _optional_latency(args: argparse.Namespace) -> dict[str, Any] | None:
    if args.capture_synchronous:
        return {"synchronous": True, "method": args.capture_method or "synchronous capture"}
    if args.capture_p50 is None and args.capture_p90 is None:
        return None
    return {
        "p50_seconds": args.capture_p50,
        "p90_seconds": args.capture_p90,
        "method": args.capture_method,
        "measured": args.capture_measured,
        "censored": args.capture_censored,
    }


def recorded_judge(rows: list[dict[str, Any]]) -> tuple[str, str] | None:
    """The one (model, prompt version) the judged rows record, or None if absent or mixed."""
    seen = set()
    for row in rows:
        evaluation = row.get("evaluation") if isinstance(row.get("evaluation"), dict) else {}
        if "answer_accuracy_judged" not in (evaluation.get("metrics") or {}):
            continue
        judge = evaluation.get("judge") or row.get("judge") or {}
        if not isinstance(judge, dict):
            return None
        seen.add((judge.get("model"), judge.get("prompt_version")))
    if len(seen) != 1:
        return None
    model, prompt = next(iter(seen))
    return (model, prompt) if model and prompt else None


def judge_provenance(
    args: argparse.Namespace, rows: list[dict[str, Any]]
) -> tuple[str | None, str | None]:
    """Who judged the row's judged score; never invented from a flag default.

    With ``--verdicts`` the verdicts are looked up under the judge model and this code's
    prompt version, so those are what scored the row. Otherwise the rows' own judge record is
    used, else ``--judge-model`` and ``--judge-prompt-version`` given explicitly; with neither,
    both stay empty and the row is rejected.
    """
    if args.verdicts:
        return args.judge_model or DEFAULT_JUDGE_MODEL, PROMPT_VERSION
    recorded = recorded_judge(rows)
    if recorded is not None:
        return recorded
    if args.judge_model and args.judge_prompt_version:
        return args.judge_model, args.judge_prompt_version
    return None, None


def cmd_leaderboard_row(args: argparse.Namespace) -> int:
    try:
        rows = trial_io.load_trials(args.rows)
        scenarios = trial_io.load_scenarios([args.scenarios]) if args.scenarios else None
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    judge = (
        CachedVerdicts(Path(args.verdicts), model=args.judge_model or DEFAULT_JUDGE_MODEL)
        if args.verdicts
        else None
    )
    judged_model, judged_prompt = (None, None)
    if judge is not None or scenarios is None:
        judged_model, judged_prompt = judge_provenance(args, rows)
    record = None
    if args.reader_qualification_record:
        path = Path(args.reader_qualification_record)
        raw = path.read_bytes()
        record = reader_qualification_from_record(json.loads(raw), raw, path.stem)
    settings = (
        json.loads(Path(args.system_settings).read_text(encoding="utf-8"))
        if args.system_settings
        else None
    )
    commitments = None
    split: dict[str, Any] = {"name": args.split}
    if args.commitment:
        commitments = load_commitments([Path(args.commitment)])
        split["commitment_sha256"] = next(iter(commitments))
    headroom = (
        json.loads(Path(args.headroom_report).read_text(encoding="utf-8"))
        if args.headroom_report
        else None
    )
    try:
        row = build_row(
            rows=rows,
            scenarios=scenarios,
            system={
                "name": args.system_name,
                "adapter": args.system_adapter,
                "version": args.system_version,
                "settings": settings,
            },
            split=split,
            read_budget_tokens=args.read_budget,
            evidence={"record": args.evidence_record, "runs": args.run or []},
            created_at=args.created_at or _now(),
            reader_qualification=record,
            cost=_optional_cost(args),
            capture_latency=_optional_latency(args),
            headroom=headroom,
            judge=judge,
            judge_model=judged_model,
            judge_prompt_version=judged_prompt,
            scoring_version=args.scoring_version,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(row, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    reasons = validate_row(row, commitments=commitments)
    print(json.dumps({"output": str(output), "accepted": not reasons, "reasons": reasons},
                     indent=2))
    return 1 if reasons else 0


def cmd_leaderboard(args: argparse.Namespace) -> int:
    files: list[Path] = []
    for item in args.rows:
        path = Path(item)
        files.extend(sorted(path.glob("*.json")) if path.is_dir() else [path])
    rows: list[tuple[str, Any]] = []
    for path in files:
        try:
            rows.append((str(path), json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            print(f"{path}: unreadable row file ({error}); rejected", file=sys.stderr)
            rows.append((str(path), None))
    commitments = load_commitments([Path(p) for p in args.commitments]) if args.commitments else None
    board = build_leaderboard(rows, generated_at=args.generated_at or _now(),
                              commitments=commitments)
    prefix = Path(args.output)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = prefix.with_name(prefix.name + ".json")
    md_path = prefix.with_name(prefix.name + ".md")
    json_path.write_text(json.dumps(board, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(render_leaderboard_markdown(board), encoding="utf-8")
    print(
        json.dumps(
            {
                "json": str(json_path),
                "markdown": str(md_path),
                "accepted": sum(len(t["rows"]) for t in board["tables"]),
                "rejected": len(board["rejected"]),
            },
            indent=2,
        )
    )
    return 1 if board["rejected"] else 0


def register_leaderboard_commands(sub: Any) -> None:
    row = sub.add_parser("leaderboard-row", help="build and validate one leaderboard row")
    row.add_argument("--system-adapter", required=True)
    row.add_argument("--system-name", required=True)
    row.add_argument("--system-version", required=True,
                     help="server build sha, package version or API version")
    row.add_argument("--system-settings", help="JSON file of the adapter settings (hashed)")
    row.add_argument("--rows", nargs="+", required=True,
                     help="raw or evaluated trial JSONL files: system and control rows")
    row.add_argument("--scenarios", help="worlds (file or directory) to rescore raw rows")
    row.add_argument("--scoring-version", choices=list(SCORING_VERSIONS),
                     default=SCORING_VERSION,
                     help="version raw rows are rescored under (with --scenarios)")
    row.add_argument("--verdicts", help="recorded judge verdicts; never calls a model")
    row.add_argument(
        "--judge-model",
        help=f"judge model of --verdicts (default {DEFAULT_JUDGE_MODEL}); for rows judged "
        "elsewhere that record no judge, give it with --judge-prompt-version",
    )
    row.add_argument("--judge-prompt-version",
                     help="judge prompt version of pre-judged rows that record no judge")
    row.add_argument("--split", choices=["open", "held-out", "diagnostic"], required=True)
    row.add_argument("--commitment", help="held-out commitment file")
    row.add_argument(
        "--headroom-report",
        help="`cogmembench headroom` report, checked on this row's worlds (needs --scenarios). "
        "Every stratum must have been measured on the row's own worlds, at least 3 of them. "
        "A hand-written headroom field is refused",
    )
    row.add_argument("--read-budget", type=int, required=True)
    row.add_argument("--reader-qualification-record")
    row.add_argument("--cost-total-per-world", type=float)
    row.add_argument("--cost-status", choices=["known", "lower_bound", "unknown"],
                     default="known")
    row.add_argument("--cost-extraction-per-world", type=float)
    row.add_argument("--cost-agent-per-world", type=float)
    row.add_argument("--cost-source")
    row.add_argument("--capture-p50", type=float)
    row.add_argument("--capture-p90", type=float)
    row.add_argument("--capture-method")
    row.add_argument("--capture-measured", type=int)
    row.add_argument("--capture-censored", type=int, default=0)
    row.add_argument("--capture-synchronous", action="store_true")
    row.add_argument("--run", action="append", help="evidence run id; repeatable")
    row.add_argument("--evidence-record", required=True, help="path to the results record")
    row.add_argument("--output", required=True)
    row.add_argument("--created-at")
    row.set_defaults(func=cmd_leaderboard_row)

    board = sub.add_parser("leaderboard", help="validate rows and write the leaderboard")
    board.add_argument("--rows", nargs="+", required=True, help="row JSON files or directories")
    board.add_argument("--commitments", nargs="*", help="commitment files or directories")
    board.add_argument("--output", required=True, help="prefix; writes PREFIX.json and PREFIX.md")
    board.add_argument("--generated-at")
    board.set_defaults(func=cmd_leaderboard)

