"""Headroom commands. ``headroom-proxy``: the free offline screen (no model, no service)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .scenarios.schema import Scenario, load_jsonl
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


def register(sub: Any) -> None:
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
