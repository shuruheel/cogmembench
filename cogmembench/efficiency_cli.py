"""Efficiency tier commands.

``generate-efficiency``: history groups, K worlds sharing one long history
(``scenarios/efficiency.py``). Efficiency worlds are generated, never committed: a
48,000-token history is about 650 KB of JSON per world.
``check-efficiency``: ratio, window, oracle and group checks plus the headroom proxy per
group at each read budget. Offline; no model or service.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .headroom_cli import write_report
from .scenarios.efficiency import (
    DEFAULT_GROUP_SIZE,
    DEFAULT_RATIO,
    DEFAULT_RATIO_BUDGET,
    efficiency_groups,
)
from .scenarios.schema import load_jsonl, save_jsonl
from .scenarios.transforms import REFERENCE_STYLES, SUBJECT_REFERENCES
from .validation.efficiency import (
    BASE_RETRIEVAL_K,
    K_POLICIES,
    efficiency_report,
    render_efficiency_markdown,
)

DEFAULT_FAMILIES = "decision_lineage,bitemporal_belief_revision"
DEFAULT_BUDGETS = "300,600,1200,2400"


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def cmd_generate_efficiency(args: argparse.Namespace) -> int:
    if args.lexical_traps:
        raise SystemExit("--lexical-traps is refused: the trap transform is experimental")
    if args.session_turns is not None and args.session_turns > 1:
        raise SystemExit("--session-turns > 1 is refused: it multiplies a 1,550-event history by N")
    styles = _csv(args.reference_styles) if args.reference_styles else list(REFERENCE_STYLES)
    worlds = []
    try:
        for family in _csv(args.family):
            worlds.extend(
                efficiency_groups(
                    family,
                    seed=args.seed,
                    groups=args.groups,
                    group_size=args.group_size,
                    references=args.subject_references,
                    styles=styles,
                    ratio=args.ratio,
                    ratio_budget=args.ratio_budget,
                    max_agent_steps=args.max_agent_steps,
                )
            )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    path = Path(args.output)
    save_jsonl(path, worlds)
    groups = {world.hidden_world["efficiency_history"]["group_id"] for world in worlds}
    print(
        json.dumps(
            {
                "path": str(path),
                "scenarios": len(worlds),
                "groups": len(groups),
                "history_tokens": sorted(
                    {world.hidden_world["efficiency_history"]["history_tokens"] for world in worlds}
                ),
                "seed": args.seed,
            },
            indent=2,
        )
    )
    return 0


def cmd_check_efficiency(args: argparse.Namespace) -> int:
    worlds = load_jsonl(Path(args.scenarios))
    try:
        budgets = [int(item) for item in _csv(args.budgets)]
        report = efficiency_report(worlds, budgets, k_policy=args.k_policy, base_k=args.retrieval_k)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    json_path, md_path = write_report(args.output, report, render_efficiency_markdown(report))
    print("Offline proxy, not a headroom result.")
    for group, row in report["proxy"].items():
        cells = ", ".join(
            f"{budget}: {cell['control_given_transcript']}"
            for budget, cell in row["budgets"].items()
        )
        print(f"{group}: search given transcript {cells}")
    for warning in report["warnings"]:
        print(f"warning: {warning}")
    print(f"passed: {report['passed']}; wrote {json_path} and {md_path}")
    return 0 if report["passed"] else 1


def register(sub: Any) -> None:
    generate = sub.add_parser(
        "generate-efficiency",
        help="history groups: K worlds sharing one history of ratio x ratio-budget tokens",
    )
    generate.add_argument("--family", default=DEFAULT_FAMILIES, help="comma-separated families")
    generate.add_argument("--groups", type=int, default=3)
    generate.add_argument("--group-size", type=int, default=DEFAULT_GROUP_SIZE)
    generate.add_argument("--ratio", type=int, default=DEFAULT_RATIO)
    generate.add_argument("--ratio-budget", type=int, default=DEFAULT_RATIO_BUDGET)
    generate.add_argument(
        "--subject-references", choices=SUBJECT_REFERENCES, default="alias",
        help="identifier is refused: keyword search scores 1.00 at every budget",
    )  # fmt: skip
    generate.add_argument("--reference-styles", help="comma-separated, for disjoint references")
    generate.add_argument("--seed", type=int, default=20261112)
    generate.add_argument("--max-agent-steps", type=int, default=8)
    generate.add_argument("--lexical-traps", action="store_true", help="refused")
    generate.add_argument("--session-turns", type=int, help="refused above 1")
    generate.add_argument("--output", required=True)
    generate.set_defaults(func=cmd_generate_efficiency)
    check = sub.add_parser(
        "check-efficiency",
        help="ratio, window, oracle and group checks plus the proxy per budget; offline",
    )
    check.add_argument("--scenarios", required=True)
    check.add_argument("--budgets", default=DEFAULT_BUDGETS)
    check.add_argument(
        "--k-policy",
        choices=K_POLICIES,
        default="fill",
        help="as run-budget-sweep: fill (k = retrieval-k x budget / 300) or fixed",
    )
    check.add_argument("--retrieval-k", type=int, default=BASE_RETRIEVAL_K, help="k at 300 tokens")
    check.add_argument("--output", required=True, help="prefix for PREFIX.json and PREFIX.md")
    check.set_defaults(func=cmd_check_efficiency)
