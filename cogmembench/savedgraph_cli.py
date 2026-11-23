"""Commands for saved graphs: ``run-cognitive-v2 --save-graphs``, ``saved-graphs``, ``replay-graph``."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evaluators.outcome_v2 import SCORING_VERSIONS
from .savedgraph.capture import DB_PATH_ENV, NATURAL_ADAPTER, GraphSaver
from .savedgraph.server import LocalMindGraphServer, credential_keys
from .savedgraph.store import (
    DEFAULT_MIN_FREE_BYTES,
    RUNNER_ENV_SOURCE,
    ScratchRoot,
    check_durable_root,
    default_artifacts_root,
    file_sha256,
    list_saved_graphs,
    load_saved_graph,
    safe_env,
    save_graph,
    verify_saved_graph,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _root(args: argparse.Namespace) -> Path:
    value = getattr(args, "artifacts_dir", None)
    return Path(value).expanduser() if value else default_artifacts_root()


def _env_pairs(items: list[str] | None) -> dict[str, str]:
    pairs = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise SystemExit(f"--server-env takes KEY=VALUE, got {item!r}")
        pairs[key] = value
    return pairs


def _warn_billed(extra_env: dict[str, str]) -> None:
    keys = credential_keys(extra_env)
    if keys:
        print(f"warning: {', '.join(keys)} passed to the server; its embedding calls will be "
              "billed to that key", file=sys.stderr)


# ── run-cognitive-v2 options ────────────────────────────────────────────────


def add_saved_graph_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--save-graphs", action="store_true",
        help="mindgraph-natural only: keep each world's database after its automatic-passive "
        "trial, with a manifest (docs/SAVED_GRAPHS.md)",
    )
    parser.add_argument("--artifacts-dir",
                        help="artifacts root; default $COGMEMBENCH_ARTIFACTS_DIR or "
                        "~/.local/share/cogmembench")
    parser.add_argument("--mindgraph-db-path",
                        help=f"the server's MINDGRAPH_DB_PATH; default ${DB_PATH_ENV}")
    parser.add_argument("--server-build-sha",
                        help="default $MINDGRAPH_SERVER_SOURCE_SHA")
    parser.add_argument("--server-binary-sha256",
                        help="default $MINDGRAPH_SERVER_BINARY_SHA256")
    parser.add_argument("--min-free-gb", type=float, default=DEFAULT_MIN_FREE_BYTES / (1 << 30),
                        help="refuse a copy that would leave less free space than this")


def graph_saver_from_args(args: argparse.Namespace) -> GraphSaver | None:
    if not getattr(args, "save_graphs", False):
        return None
    if getattr(args, "adapter", None) != NATURAL_ADAPTER:
        raise SystemExit(f"--save-graphs works only with --adapter {NATURAL_ADAPTER}")
    db_path = getattr(args, "mindgraph_db_path", None) or os.environ.get(DB_PATH_ENV)
    if not db_path:
        raise SystemExit(f"--save-graphs needs --mindgraph-db-path or ${DB_PATH_ENV}")
    if getattr(args, "ablation", None):
        raise SystemExit("--save-graphs keeps standard worlds only; drop --ablation")
    try:
        root = check_durable_root(_root(args))
    except ScratchRoot as exc:
        raise SystemExit(str(exc)) from None
    return GraphSaver(
        root=root,
        db_path=Path(db_path).expanduser(),
        server_build_sha=getattr(args, "server_build_sha", None)
        or os.environ.get("MINDGRAPH_SERVER_SOURCE_SHA"),
        binary_sha256=getattr(args, "server_binary_sha256", None)
        or os.environ.get("MINDGRAPH_SERVER_BINARY_SHA256"),
        min_free_bytes=int(float(getattr(args, "min_free_gb", 1.0)) * (1 << 30)),
    )


# ── saved-graphs ────────────────────────────────────────────────────────────


def cmd_saved_graphs_list(args: argparse.Namespace) -> int:
    listing = list_saved_graphs(_root(args))
    for row in listing["artifacts"]:
        print(json.dumps(row, sort_keys=True))
    print(json.dumps({"root": listing["root"], "count": len(listing["artifacts"]),
                      "total_bytes": listing["total_bytes"], "partial": listing["partial"]},
                     sort_keys=True))
    return 0


def _comparable_stats(stats: Any) -> dict[str, int]:
    if not isinstance(stats, dict):
        return {}
    return {key: value for key, value in stats.items()
            if isinstance(value, int) and not isinstance(value, bool)
            and ("node" in key or "edge" in key)}


def _open_check(saved: Any, args: argparse.Namespace) -> dict[str, Any]:
    from .savedgraph.replay import clone_database
    from .substrate.vendors import HTTPJSONTransport

    extra_env = _env_pairs(args.server_env)
    _warn_billed(extra_env)
    work = _root(args) / "replay-work" / uuid.uuid4().hex
    try:
        clone_database(saved.db_path, work / "db")
        with LocalMindGraphServer(Path(args.server_binary), work / "db", extra_env=extra_env,
                                  log_path=work / "server.log") as server:
            stats = HTTPJSONTransport(server.base_url, timeout=60).request("GET", "/stats")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    expected = _comparable_stats((saved.manifest.get("server") or {}).get("stats_at_save"))
    actual = _comparable_stats(stats)
    differs = {key: [expected[key], actual.get(key)] for key in expected
               if actual.get(key) != expected[key]}
    return {"opened": True, "stats_compared": sorted(expected), "stats_differ": differs,
            "passed": not differs}


def cmd_saved_graphs_verify(args: argparse.Namespace) -> int:
    root = _root(args)
    if args.all:
        refs = [row["path"] for row in list_saved_graphs(root)["artifacts"]]
    else:
        refs = list(args.artifacts)
    if not refs:
        raise SystemExit("nothing to verify: name artifacts or pass --all")
    if args.open and not args.server_binary:
        raise SystemExit("--open needs --server-binary")
    failed = 0
    for ref in refs:
        saved = load_saved_graph(ref, root=root)
        result = verify_saved_graph(saved)
        if args.open and result["passed"]:
            result["open"] = _open_check(saved, args)
            result["passed"] = result["open"]["passed"]
        failed += not result["passed"]
        print(json.dumps(result, sort_keys=True))
    return 1 if failed else 0


def _campaign_unit(path: Path) -> dict[str, Any]:
    document = json.loads((path / "graph.json").read_text(encoding="utf-8"))

    def first(*keys: str) -> Any:
        return next((document[key] for key in keys if document.get(key) is not None), None)

    return {
        "db_path": first("db_path", "graph_dir"),
        "build_sha": first("server_source_sha", "source_sha", "build_sha"),
        "binary_sha256": first("binary_sha256", "server_binary_sha256"),
        "world": first("scenario_id", "world"),
        "public_hash": first("scenario_public_hash", "public_hash"),
        "extraction_index": first("extraction_index"),
        "server_log": path / "run.err" if (path / "run.err").is_file() else None,
        "usage_ledger": path / "llm-usage.jsonl" if (path / "llm-usage.jsonl").is_file() else None,
    }


def cmd_saved_graphs_import(args: argparse.Namespace) -> int:
    from .scenarios.schema import load_jsonl

    unit = _campaign_unit(Path(args.from_campaign_unit)) if args.from_campaign_unit else {}
    db = args.db or unit.get("db_path")
    world_id = args.world or unit.get("world")
    if not db or not world_id:
        raise SystemExit("import needs --db and --world (or --from-campaign-unit)")
    scenarios = [s for s in load_jsonl(Path(args.scenarios)) if s.public.scenario_id == world_id]
    if unit.get("public_hash"):
        scenarios = [s for s in scenarios if s.public_hash() == unit["public_hash"]]
    if len(scenarios) != 1:
        raise SystemExit(f"{args.scenarios} holds {len(scenarios)} worlds matching {world_id!r}")
    scenario = scenarios[0]
    run: dict[str, Any] = {"extraction_index": unit.get("extraction_index")}
    if args.run_manifest:
        manifest = json.loads(Path(args.run_manifest).read_text(encoding="utf-8"))
        run.update({key: manifest.get(key) for key in
                    ("run_id", "model", "provider_model_id", "operating_mode", "scoring_version")})
    binary_sha = args.server_binary_sha256 or unit.get("binary_sha256")
    if args.server_binary:
        binary_sha = file_sha256(Path(args.server_binary))
    artifact_id = args.artifact_id or "--".join(
        part for part in (run.get("run_id") or "import", world_id,
                          datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")) if part
    )
    extra = {}
    for name, value in (("server.log", args.server_log or unit.get("server_log")),
                        ("llm-usage.jsonl", args.usage_ledger or unit.get("usage_ledger"))):
        if value:
            extra[name] = Path(value)
    saved = save_graph(
        Path(db).expanduser(),
        root=_root(args),
        artifact_id=artifact_id,
        world={"scenario_id": world_id, "scenario_public_hash": scenario.public_hash(),
               "family": scenario.public.family, "variant": scenario.public.variant,
               "scenario_file_sha256": file_sha256(Path(args.scenarios))},
        run=run,
        executor={},
        adapter={"name": NATURAL_ADAPTER, "settings": None},
        server={"build_sha": args.server_build_sha or unit.get("build_sha"),
                "binary_sha256": binary_sha, "env": safe_env(os.environ),
                "env_source": RUNNER_ENV_SOURCE, "stats_at_save": None},
        capture_mode="import-copy" if args.copy else "import-move",
        consistency=args.consistency,
        created_at=_now(),
        extra_files=extra,
    )
    print(json.dumps({"artifact_id": saved.artifact_id, "path": str(saved.path),
                      "db_sha256": saved.manifest["database"]["sha256"],
                      "size_bytes": saved.manifest["database"]["size_bytes"]}, sort_keys=True))
    return 0


# ── replay-graph ────────────────────────────────────────────────────────────


def cmd_replay_graph(args: argparse.Namespace) -> int:
    from .runners import CognitiveV2Runner
    from .savedgraph.replay import ARM_PRESETS, is_loopback_url, parse_arm, replay_saved_graph
    from .scenarios.schema import load_jsonl

    if (args.server_binary is None) == (args.base_url is None):
        raise SystemExit("give exactly one of --server-binary and --base-url")
    if args.base_url is not None and not is_loopback_url(args.base_url):
        raise SystemExit(f"--base-url must be a loopback address, not {args.base_url!r}")
    real_model = args.model != "deterministic-v1"
    if real_model and args.max_agent_usd is None:
        raise SystemExit("a real model needs --max-agent-usd: a replay states its cap")
    arms = [parse_arm(item) for item in args.arm] if args.arm else list(ARM_PRESETS[args.arms_preset])
    root = _root(args)
    artifact = load_saved_graph(args.artifact, root=root) if args.artifact else None
    scenarios = load_jsonl(Path(args.scenarios))
    world = args.world or (artifact.manifest["world"].get("scenario_id") if artifact else None)
    if world:
        scenarios = [s for s in scenarios if s.public.scenario_id == world]
    if artifact is not None:
        public_hash = artifact.manifest["world"].get("scenario_public_hash")
        scenarios = [s for s in scenarios if s.public_hash() == public_hash]
    if len(scenarios) != 1:
        raise SystemExit(f"{args.scenarios} holds {len(scenarios)} matching worlds; pass --world"
                         + (" (the artifact's world id and public hash must both match)"
                            if artifact is not None else ""))
    output = Path(args.output)
    runner = CognitiveV2Runner(
        model=args.model, adapter=NATURAL_ADAPTER, operating_mode="natural",
        max_inference_cost_usd=args.max_agent_usd if real_model else None,
        model_config=args.model_config, results_root=output.parent,
        capture_repository_state=False,
    )
    provider, provider_name = runner._provider()
    extra_env = _env_pairs(args.server_env)
    _warn_billed(extra_env)
    document = replay_saved_graph(
        artifact=artifact,
        db_path=Path(args.db).expanduser() if args.db else None,
        scenario=scenarios[0],
        provider=provider,
        provider_name=provider_name,
        cost_report=lambda: (runner._inference_cost_guard.report()
                             if runner._inference_cost_guard else None),
        arms=arms,
        trials=args.trials,
        latency_repeats=args.latency_repeats,
        output=output,
        created_at=_now(),
        work_root=root / "replay-work",
        server_binary=Path(args.server_binary) if args.server_binary else None,
        base_url=args.base_url,
        extra_server_env=extra_env,
        keep_work_dir=args.keep_work_dir,
        settings_override=json.loads(args.settings) if args.settings else None,
        scoring_version=args.scoring_version,
        model=args.model,
    )
    print(json.dumps({"world": document["world"], "arm_means": document["arm_means"],
                      "agent_cost": document["agent_cost"], "output": str(output)},
                     sort_keys=True))
    return 0


def register_saved_graph_commands(sub: Any) -> None:
    saved = sub.add_parser("saved-graphs", help="list, verify or import saved MindGraph graphs")
    saved_sub = saved.add_subparsers(dest="saved_graphs_command", required=True)

    listing = saved_sub.add_parser("list")
    listing.add_argument("--artifacts-dir")
    listing.set_defaults(func=cmd_saved_graphs_list)

    verify = saved_sub.add_parser("verify")
    verify.add_argument("artifacts", nargs="*")
    verify.add_argument("--all", action="store_true")
    verify.add_argument("--artifacts-dir")
    verify.add_argument("--open", action="store_true",
                        help="also start a server on a copy and compare /stats with the manifest")
    verify.add_argument("--server-binary")
    verify.add_argument("--server-env", action="append", metavar="KEY=VALUE")
    verify.set_defaults(func=cmd_saved_graphs_verify)

    importer = saved_sub.add_parser("import")
    importer.add_argument("--db")
    importer.add_argument("--scenarios", required=True)
    importer.add_argument("--world")
    importer.add_argument("--run-manifest")
    importer.add_argument("--copy", action="store_true",
                          help="copy instead of moving the database into the store")
    importer.add_argument("--consistency", choices=("stopped-server", "unknown"),
                          default="stopped-server")
    importer.add_argument("--server-build-sha")
    binary = importer.add_mutually_exclusive_group()
    binary.add_argument("--server-binary")
    binary.add_argument("--server-binary-sha256")
    importer.add_argument("--server-log")
    importer.add_argument("--usage-ledger")
    importer.add_argument("--artifact-id")
    importer.add_argument("--from-campaign-unit")
    importer.add_argument("--artifacts-dir")
    importer.set_defaults(func=cmd_saved_graphs_import)

    replay = sub.add_parser("replay-graph",
                            help="read a saved graph again and score the agent, no extraction")
    source = replay.add_mutually_exclusive_group(required=True)
    source.add_argument("--artifact")
    source.add_argument("--db")
    replay.add_argument("--scenarios", required=True)
    replay.add_argument("--world")
    replay.add_argument("--server-binary")
    replay.add_argument("--server-env", action="append", metavar="KEY=VALUE")
    replay.add_argument("--base-url")
    arms = replay.add_mutually_exclusive_group()
    arms.add_argument("--arms-preset", choices=("as-run", "rd1"), default="as-run")
    arms.add_argument(
        "--arm",
        action="append",
        metavar="NAME=JSON",
        help="one arm: NaturalSettings keys, plus the agent keys condition "
        "(automatic-passive or automatic-active), read_budget_multiplier and read_tools",
    )
    replay.add_argument("--settings", help="JSON object of NaturalSettings overrides")
    replay.add_argument(
        "--scoring-version",
        choices=SCORING_VERSIONS,
        help="rules for scoring the replay (docs/SCORING.md); default: the version the saved "
        "graph's run was scored under, else the default",
    )
    replay.add_argument("--trials", type=int, default=1)
    replay.add_argument("--latency-repeats", type=int, default=0)
    replay.add_argument("--model", default="deterministic-v1")
    replay.add_argument("--model-config", default="models.yaml")
    replay.add_argument("--max-agent-usd", type=float)
    replay.add_argument("--artifacts-dir")
    replay.add_argument("--keep-work-dir", action="store_true")
    replay.add_argument("--output", required=True)
    replay.set_defaults(func=cmd_replay_graph)
