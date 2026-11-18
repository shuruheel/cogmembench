"""Commands for the leaderboard: ``leaderboard-row`` and ``leaderboard``."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evaluators.judged import PROMPT_VERSION, CachedVerdicts
from .reports.leaderboard import (
    build_leaderboard,
    build_row,
    reader_qualification_from_record,
    render_leaderboard_markdown,
    validate_row,
)
from .scenarios.schema import Scenario, load_jsonl
from .scenarios.split import load_commitments


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _scenarios(target: Path) -> list[Scenario]:
    files = sorted(target.glob("*.jsonl")) if target.is_dir() else [target]
    return [world for path in files for world in load_jsonl(path)]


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


def cmd_leaderboard_row(args: argparse.Namespace) -> int:
    rows = [row for path in args.rows for row in _jsonl(Path(path))]
    scenarios = _scenarios(Path(args.scenarios)) if args.scenarios else None
    judge = CachedVerdicts(Path(args.verdicts), model=args.judge_model) if args.verdicts else None
    judged_model = args.judge_model if args.verdicts else None
    if judge is None and rows and all(
        "answer_accuracy_judged" in ((row.get("evaluation") or {}).get("metrics") or {})
        for row in rows
    ):
        judged_model = args.judge_model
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
            judge_prompt_version=PROMPT_VERSION if judged_model else None,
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
    rows = [(str(path), json.loads(path.read_text(encoding="utf-8"))) for path in files]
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
    row.add_argument("--verdicts", help="recorded judge verdicts; never calls a model")
    row.add_argument("--judge-model", default="openai/gpt-5.5")
    row.add_argument("--split", choices=["open", "held-out", "diagnostic"], required=True)
    row.add_argument("--commitment", help="held-out commitment file")
    row.add_argument("--headroom-report", help="headroom gate JSON for this row's worlds")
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

