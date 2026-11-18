"""``run-campaign``: repeated-extraction campaigns from the command line.

Exit codes: 0 finished (or dry run), 1 a unit failed, 2 refused (estimate not acknowledged,
cap too low, unknown cost, or an invalid plan), 3 stopped at the cap.
"""

from __future__ import annotations

import argparse
import json
import shlex
import signal
import sys
from pathlib import Path
from typing import Any

from ..agents.cognitive_agent_v2 import OBSERVATION_TURNS
from ..config import ROOT
from ..validation.reader_qualification import ReaderQualificationError, add_run_arguments
from .campaign import (
    EXTRACTING_ADAPTERS,
    CampaignSpec,
    ExternalServer,
    ServerLauncher,
    SubprocessServer,
    SubprocessUnitExecutor,
    load_worlds,
    run_campaign,
)
from .campaign_cost import DEFAULT_RATES_PATH, DEFAULT_SAFETY, CampaignRefused, load_rates
from .cognitive_v2 import COGNITIVE_V2_ADAPTERS

ADAPTERS = COGNITIVE_V2_ADAPTERS
REFUSED = 2


def add_campaign_parser(sub: Any) -> argparse.ArgumentParser:
    parser = sub.add_parser(
        "run-campaign",
        help="run E fresh extractions per world, with a cost estimate and a spend cap",
    )
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--arm", required=True, help="label for this arm in analyses")
    parser.add_argument("--scenarios", required=True, help="directory of JSONL worlds or a file")
    parser.add_argument("--worlds", help="comma-separated world ids (default: all)")
    parser.add_argument("--adapter", choices=ADAPTERS, default="mindgraph-natural")
    parser.add_argument("--conditions", default="automatic-passive")
    parser.add_argument("--extractions", type=int, default=2)
    parser.add_argument("--agent-trials", type=int, default=1)
    parser.add_argument("--model", default="deterministic-v1")
    parser.add_argument("--model-config", default="models.yaml")
    parser.add_argument(
        "--operating-mode", choices=("natural", "matched-budget"), default="natural"
    )
    parser.add_argument("--observation-turns", choices=OBSERVATION_TURNS, default="silent")
    parser.add_argument("--adapter-settings", help="JSON object for the natural adapter")
    parser.add_argument("--seed", type=int, default=42)
    # --scoring-version and --reader-qualification[-record] (p2). The reader is checked once,
    # against results/qualification, and the record found is handed to every unit.
    add_run_arguments(parser)
    server = parser.add_mutually_exclusive_group()
    server.add_argument(
        "--server-command",
        help="command that starts a MindGraph server; one fresh database per unit",
    )
    server.add_argument(
        "--server-url",
        help="a dedicated server you started; units are isolated by POST /clear only",
    )
    parser.add_argument(
        "--server-env", action="append", default=[], metavar="KEY=VALUE", help="repeatable"
    )
    parser.add_argument("--base-port", type=int, default=18800)
    parser.add_argument(
        "--parallel", type=int, default=1, help="units at a time; only 1 is supported"
    )
    parser.add_argument(
        "--graphs-dir",
        help="default: <$COGMEMBENCH_ARTIFACTS_DIR or ~/.local/share/cogmembench>"
        "/graphs/.campaign-work/<campaign-id>",
    )
    parser.add_argument("--discard-graphs", action="store_true")
    parser.add_argument("--keep-failed-graphs", action="store_true")
    parser.add_argument("--max-campaign-usd", type=float, help="spend cap for the campaign")
    parser.add_argument(
        "--acknowledge-estimate",
        type=float,
        metavar="USD",
        help="repeat the printed estimate to confirm it",
    )
    parser.add_argument(
        "--allow-unpriced-adapter",
        "--allow-unknown-cost",
        dest="allow_unknown_cost",
        action="store_true",
        help="run despite costs with no rate; an unpriced adapter (mem0-natural, zep-natural) "
        'also needs "max_ingest_tokens" in --adapter-settings',
    )
    parser.add_argument("--rates", default=str(DEFAULT_RATES_PATH))
    parser.add_argument("--safety", type=float, default=DEFAULT_SAFETY)
    parser.add_argument("--max-extraction-tokens", type=int)
    parser.add_argument("--max-inference-cost-usd", type=float)
    parser.add_argument("--continue-on-invalid", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--results-root", default="results/campaigns")
    parser.set_defaults(func=cmd_run_campaign)
    return parser


def _resolve(path: str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else ROOT / candidate


def _server_env(pairs: list[str]) -> dict[str, str]:
    env = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"--server-env needs KEY=VALUE, got {pair!r}")
        env[key] = value
    return env


def _launcher(args: argparse.Namespace) -> ServerLauncher | None:
    if EXTRACTING_ADAPTERS.get(args.adapter) != "server":
        if args.server_command or args.server_url:
            raise ValueError(f"{args.adapter} does not run against a launched server")
        return None
    if args.server_command:
        return SubprocessServer(shlex.split(args.server_command), _server_env(args.server_env))
    if args.server_url:
        return ExternalServer(args.server_url)
    if args.dry_run:
        return None
    raise ValueError(f"{args.adapter} needs --server-command (or --server-url)")


def _spec(args: argparse.Namespace, campaign_dir: Path) -> CampaignSpec:
    world_ids = [w.strip() for w in args.worlds.split(",") if w.strip()] if args.worlds else None
    worlds = load_worlds(
        _resolve(args.scenarios), world_ids=world_ids, split_dir=campaign_dir / "worlds"
    )
    record = args.reader_qualification_record
    if record is not None and not Path(record).is_file():
        raise FileNotFoundError(f"no reader qualification record at {record}")
    settings = json.loads(args.adapter_settings) if args.adapter_settings else {}
    if not isinstance(settings, dict):
        raise TypeError("--adapter-settings must be a JSON object")
    return CampaignSpec(
        campaign_id=args.campaign_id,
        arm=args.arm,
        worlds=worlds,
        adapter=args.adapter,
        conditions=tuple(c.strip() for c in args.conditions.split(",") if c.strip()),
        extractions=args.extractions,
        agent_trials=args.agent_trials,
        model=args.model,
        model_config=args.model_config,
        operating_mode=args.operating_mode,
        observation_turns=args.observation_turns,
        adapter_settings=settings,
        seed=args.seed,
        max_extraction_tokens=args.max_extraction_tokens,
        max_inference_cost_usd=args.max_inference_cost_usd,
        scoring_version=args.scoring_version,
        reader_qualification=args.reader_qualification,
        reader_qualification_record=str(record) if record is not None else None,
    )


def _exit_on_signal(signum: int, frame: Any) -> None:
    # SystemExit runs atexit, which kills a launched server's process group.
    raise SystemExit(128 + signum)


def cmd_run_campaign(args: argparse.Namespace) -> int:
    if args.parallel != 1:
        print("Nothing was run. Only --parallel 1 is supported.", file=sys.stderr)
        return REFUSED
    campaign_dir = _resolve(args.results_root) / args.campaign_id
    try:
        spec = _spec(args, campaign_dir)
        launcher = _launcher(args)
        rates = load_rates(Path(args.rates))
    except (ValueError, TypeError, FileNotFoundError) as error:
        print(f"Nothing was run. {error}", file=sys.stderr)
        return REFUSED
    previous = {sig: signal.signal(sig, _exit_on_signal) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        result = run_campaign(
            spec,
            campaign_dir=campaign_dir,
            executor=SubprocessUnitExecutor(),
            launcher=launcher,
            graphs_dir=_resolve(args.graphs_dir) if args.graphs_dir else None,
            base_port=args.base_port,
            cap_usd=args.max_campaign_usd,
            acknowledged_usd=args.acknowledge_estimate,
            rates=rates,
            safety=args.safety,
            allow_unknown_cost=args.allow_unknown_cost,
            stop_on_invalid=not args.continue_on_invalid,
            keep_failed_graphs=args.keep_failed_graphs,
            discard_graphs=args.discard_graphs,
            dry_run=args.dry_run,
            stdout=sys.stdout,
        )
    except ReaderQualificationError as error:
        print(str(error), file=sys.stderr)
        return REFUSED
    except CampaignRefused as refused:
        # The estimate is already on stdout; the refusal says what to change.
        print(str(refused).splitlines()[-1], file=sys.stderr)
        return refused.exit_code
    except ValueError as error:
        print(f"Nothing was run. {error}", file=sys.stderr)
        return REFUSED
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    summary = {
        "campaign_id": result.campaign_id,
        "campaign_dir": str(campaign_dir),
        "planned": result.planned,
        "finished": len(result.finished),
        "skipped": len(result.skipped),
        "failed": result.failed,
        "stopped_reason": result.stopped_reason,
        "spent_usd": round(result.spent_usd, 4),
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return result.exit_code
