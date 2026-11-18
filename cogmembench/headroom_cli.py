"""Headroom commands.

``headroom-proxy``: the free offline screen (no model, no service), not a headroom result.
``headroom``: the measured gate, from evaluated or raw runs of the three arms.
``--headroom-report`` on ``prepare-cognitive-v2-release``: the release condition.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .scenarios.schema import Scenario, load_jsonl
from .validation import headroom_gate
from .validation.headroom_proxy import (
    PRIOR_ANSWERS,
    headroom_proxy_report,
    render_headroom_proxy_markdown,
)


def load_scenarios(paths: list[str]) -> list[Scenario]:
    """Worlds from JSONL files and from every ``*.jsonl`` in the given directories."""
    scenarios: list[Scenario] = []
    for raw in paths:
        path = Path(raw)
        files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
        if not files:
            raise SystemExit(f"no worlds in {path}")
        for file in files:
            scenarios.extend(load_jsonl(file))
    return scenarios


def write_report(prefix: str, report: dict[str, Any], markdown: str) -> tuple[Path, Path]:
    base = Path(prefix)
    base.parent.mkdir(parents=True, exist_ok=True)
    json_path = base.with_name(base.name + ".json")
    md_path = base.with_name(base.name + ".md")
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path


def cmd_headroom_proxy(args: argparse.Namespace) -> int:
    report = headroom_proxy_report(
        load_scenarios(args.scenarios),
        retrieval_k=args.retrieval_k,
        retrieval_tokens=args.retrieval_tokens,
        prior_answers=args.prior_answers,
    )
    json_path, md_path = write_report(args.output, report, render_headroom_proxy_markdown(report))
    print("Offline proxy, not a headroom result.")
    for family, row in report["families"].items():
        print(
            f"{family}: transcript {row['transcript_containment']}, "
            f"search {row['control_containment']}, "
            f"search given transcript {row['control_given_transcript']}: {row['screen']}"
        )
    print(f"wrote {json_path} and {md_path}")
    return 0


GATED_SPLITS = ("publication", "challenge")
MEASURE_HINT = (
    "measure it first: run-cognitive-v2 --adapter bm25-content --operating-mode natural "
    "--conditions stateless,transcript-full,automatic-passive on worlds of the same recipe, "
    "then `cogmembench headroom --scenarios WORLDS --runs RUNS --output PREFIX`"
)


def cmd_headroom(args: argparse.Namespace) -> int:
    try:
        scenarios = headroom_gate.load_scenarios(args.scenarios)
        trials = headroom_gate.load_trials(args.runs)
        inputs = {
            "runs": headroom_gate.describe_inputs(args.runs),
            "scenarios": [
                {"path": row["path"], "sha256": row["sha256"]}
                for row in headroom_gate.describe_inputs(args.scenarios)
            ],
        }
        report = headroom_gate.headroom_gate(
            scenarios, trials, metric=args.metric, inputs=inputs
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    json_path, md_path = write_report(
        args.output, report, headroom_gate.render_headroom_gate_markdown(report)
    )
    for label, row in report["strata"].items():
        print(f"{label}: {headroom_gate.gate_verdict(row)}")
    print(f"wrote {json_path} and {md_path}")
    return 0 if report["passed"] else 1


def add_release_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--headroom-report",
        help="measured gate JSON from `cogmembench headroom`; required for publication and "
        "challenge splits",
    )


def release_headroom_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    """``prepare_release`` keywords: the report, and whether this split requires it to pass."""
    required = args.split in GATED_SPLITS
    path = getattr(args, "headroom_report", None)
    if path is None:
        if required:
            raise SystemExit(f"--split {args.split} needs --headroom-report; {MEASURE_HINT}")
        return {}
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    return {"headroom": report, "require_headroom": required}


def register(sub: Any) -> None:
    gate = sub.add_parser(
        "headroom",
        help="measured headroom gate from runs of the stateless, bm25-content and "
        "transcript-full arms; exit 1 unless every stratum passes",
    )
    gate.add_argument("--scenarios", action="append", required=True, help="JSONL file or directory")
    gate.add_argument(
        "--runs", action="append", required=True, help="run JSONL file or directory (raw or evaluated)"
    )
    gate.add_argument("--metric", choices=headroom_gate.METRICS, default="answer_accuracy")
    gate.add_argument("--output", required=True, help="prefix for PREFIX.json and PREFIX.md")
    gate.set_defaults(func=cmd_headroom)
    proxy = sub.add_parser(
        "headroom-proxy",
        help="offline containment screen; no model or service; not a headroom result",
    )
    proxy.add_argument(
        "--scenarios", action="append", required=True, help="JSONL file or directory"
    )
    proxy.add_argument("--output", required=True, help="prefix for PREFIX.json and PREFIX.md")
    proxy.add_argument("--retrieval-k", type=int, default=8)
    proxy.add_argument("--retrieval-tokens", type=int, default=1200)
    proxy.add_argument("--prior-answers", choices=PRIOR_ANSWERS, default="gold")
    proxy.set_defaults(func=cmd_headroom_proxy)
