"""Judge commands and run options: judged scoring under a dollar cap.

``cli.py`` holds only the registration and dispatch lines. A run without the judge options
writes exactly what it wrote before. With ``--judge-budget-usd`` the run's evaluated rows are
judged after the run: recorded verdicts are reused, pending pairs are judged until the cap,
and every trial is marked complete or incomplete. A judged number never falls back to the
deterministic one.

The run configuration of the judge step is these command-line options; the runner itself
has no judge setting. The committed verdicts in ``results/judged`` are reused by default, so
a pair with a recorded verdict is never paid for twice and a new verdict cannot contradict
a committed one.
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
    recorded_scoring_version,
)
from .evaluators.judge_ledger import load_scenarios, load_trials, load_verdicts
from .evaluators.judged import JUDGE_MODEL, PROMPT_VERSION
from .evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS, UNVERSIONED_SCORING_VERSION
from .providers.base import ModelProvider
from .reports import build_steering_report, render_steering_markdown

# Committed recorded verdicts, reused by every judge step unless --no-recorded-verdicts.
RECORDED_VERDICTS = ROOT / "results" / "judged"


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
        help="recorded verdict file or directory to reuse (repeatable); results/judged is "
        "always reused unless --no-recorded-verdicts",
    )
    _add_no_recorded(parser)


def _add_no_recorded(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-recorded-verdicts",
        action="store_true",
        help="do not reuse the committed verdicts in results/judged",
    )


def _with_recorded(paths: list[Path], args: argparse.Namespace) -> list[Path]:
    """``paths`` plus the committed verdict directory, unless the caller opted out."""
    if getattr(args, "no_recorded_verdicts", False) or not RECORDED_VERDICTS.is_dir():
        return paths
    if any(path.resolve() == RECORDED_VERDICTS.resolve() for path in paths):
        return paths
    return [RECORDED_VERDICTS, *paths]


def _inside_recorded(path: Path) -> bool:
    return RECORDED_VERDICTS.resolve() in path.resolve().parents


def _refuse_shadow_cache(budget: float, verdict_paths: list[Path], cache: Path | None) -> None:
    """A paid step that ignores the committed verdicts may not write next to them.

    Its new verdicts could contradict a committed one, and every later load of
    ``results/judged`` as one set would then fail.
    """
    if not budget or cache is None or not _inside_recorded(cache):
        return
    if any(path.resolve() == RECORDED_VERDICTS.resolve() for path in verdict_paths):
        return
    raise SystemExit(
        "--no-recorded-verdicts with a budget above 0 would write new verdicts into "
        f"{RECORDED_VERDICTS}; give --cache (or --results-root) outside it"
    )


def _check_budget(budget: float | None) -> None:
    if budget is not None and budget < 0:
        raise SystemExit("a judge budget cannot be negative")


def _needs_key(budget: float | None, config: dict[str, Any] | None = None) -> None:
    if not budget:
        return
    if config is not None:
        from .providers.bedrock import resolve_bedrock_api_key, resolve_model_route

        judge = config.get("judge") or {}
        model = str(judge.get("model") or "")
        provider_name = str(judge.get("provider") or "").strip().lower()
        if provider_name == "bedrock" or (model and resolve_model_route(model).platform == "bedrock"):
            if not resolve_bedrock_api_key():
                raise SystemExit(
                    "judging on Bedrock with a budget above 0 needs "
                    "MINDGRAPH_BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK; use 0 to estimate only"
                )
            return
    if not os.environ.get("OPENROUTER_API_KEY", "").strip():
        raise SystemExit(
            "judging with a budget above 0 needs OPENROUTER_API_KEY; use 0 to estimate only"
        )


def preflight_run(args: argparse.Namespace) -> None:
    """Fail before the run, not after it, when the judge step could not run."""
    budget = getattr(args, "judge_budget_usd", None)
    if budget is None:
        return
    _check_budget(budget)
    config = load_judge_config()
    _needs_key(budget, config)
    if getattr(args, "no_recorded_verdicts", False):
        root = Path(args.results_root) if getattr(args, "results_root", None) else ROOT / "results"
        _refuse_shadow_cache(budget, [], root / "judged" / "verdicts-run.jsonl")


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
    scoring_version: str = SCORING_VERSION,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    _refuse_shadow_cache(budget, verdict_paths, cache_path)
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
        scoring_version=scoring_version,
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
        # The run's own version (every manifest records it); older manifests are natural-v1.
        scoring_version=str(manifest.get("scoring_version") or UNVERSIONED_SCORING_VERSION),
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
        verdict_paths=_with_recorded(
            [Path(path) for path in getattr(args, "judge_verdicts", None) or []], args
        ),
        provider=provider,
    )
    return manifest


def _trials_version(trials: list[dict[str, Any]], requested: str | None) -> str:
    """The version to judge ``--trials`` under. Evaluated rows keep their own version; a
    request for another is refused rather than mixing versions in one judged document."""
    recorded = recorded_scoring_version(trials)
    evaluated = any(row.get("evaluation") is not None for row in trials)
    if requested is None:
        return recorded
    if evaluated and requested != recorded:
        raise SystemExit(
            f"the rows were scored under {recorded}; --scoring-version {requested} would mix versions"
        )
    return requested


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
        config = load_judge_config()
        _needs_key(budget, config)
    verdict_paths = _with_recorded(_paths(args.verdicts), args)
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
        trials = load_trials(_paths([args.trials]))
        rows, ledger = _judge(
            trials,
            _paths([args.scenarios]),
            budget=budget,
            verdict_paths=verdict_paths,
            cache_path=cache,
            provider=provider,
            # The rows' own version; raw trials take --scoring-version, else the default.
            scoring_version=_trials_version(trials, getattr(args, "scoring_version", None)),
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


# --- Human labels for answer equivalence -------------------------------------------------

RELATION_VOCABULARY = "relation-vocabulary"
ANSWER_EQUIVALENCE = "answer-equivalence"
DEFAULT_VERDICTS = RECORDED_VERDICTS
# Default of the shared ``--seed`` option of export-…-annotations (set in cli.py).
_EXPORT_SEED_DEFAULT = 1729


def add_annotation_options(
    export_parser: argparse.ArgumentParser, agreement_parser: argparse.ArgumentParser
) -> None:
    """Answer-equivalence options of the two existing annotation commands.

    The default task type keeps the relation-vocabulary behaviour and output unchanged.
    """
    for parser in (export_parser, agreement_parser):
        parser.add_argument(
            "--task-type",
            choices=(RELATION_VOCABULARY, ANSWER_EQUIVALENCE),
            default=RELATION_VOCABULARY,
        )
        parser.add_argument(
            "--judge-config", help="judge config with the preregistered thresholds"
        )
        parser.add_argument(
            "--verdicts",
            action="append",
            default=[],
            help="answer-equivalence: recorded verdict file or directory (repeatable)",
        )
    export_parser.add_argument(
        "--trials", help="answer-equivalence: comma-separated trial JSONL files or directories"
    )
    export_parser.add_argument(
        "--annotators", default="a,b", help="answer-equivalence: two annotator ids"
    )
    export_parser.add_argument(
        "--scoring-version",
        choices=SCORING_VERSIONS,
        help="answer-equivalence: the version whose judge questions are sampled (default: the "
        "default version)",
    )
    export_parser.add_argument(
        "--target-pairs",
        type=int,
        help="answer-equivalence: pairs to sample (default labels.target_pairs)",
    )
    export_parser.add_argument(
        "--include-verdict-only-pairs",
        action="store_true",
        help="answer-equivalence: also offer verdict-file rows that no trial asks "
        "(hand-written fixture pairs among them)",
    )
    export_parser.add_argument(
        "--exclude-key",
        action="append",
        default=[],
        help="answer-equivalence: earlier answer key whose pairs are left out (repeatable)",
    )
    agreement_parser.add_argument(
        "--packet-manifest", help="answer-equivalence: manifest.json written with the packets"
    )
    agreement_parser.add_argument(
        "--adjudications", help="answer-equivalence: CSV or JSONL of task_id,label"
    )
    agreement_parser.add_argument(
        "--write-reference",
        help="answer-equivalence: write the resolved pairs as judge_pairs JSONL",
    )


def _verdict_rows(paths: list[Path]) -> list[dict[str, Any]]:
    rows = []
    for path in paths:
        files = sorted(path.rglob("*.jsonl")) if path.is_dir() else [path]
        for file in files:
            for line in file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append({**json.loads(line), "_source": str(file)})
    return rows


def cmd_export_equivalence_packets(args: argparse.Namespace) -> int:
    """Blinded answer-equivalence packets for two annotators, and an answer key."""
    from .evaluators.judge_budget import preregistration_sha256
    from .evaluators.judge_ledger import match_scenarios
    from .validation.human_agreement import (
        answer_key_verdict_keys,
        build_equivalence_packets,
        equivalence_candidates,
        write_packet_files,
    )

    config = load_judge_config(Path(args.judge_config) if args.judge_config else None)
    if not args.trials:
        raise SystemExit("--trials is required with --task-type answer-equivalence")
    if getattr(args, "sample_size", 50) != 50:
        raise SystemExit(
            "--sample-size applies to relation-vocabulary; answer-equivalence samples "
            "labels.target_pairs (override with --target-pairs)"
        )
    seed = int(config["labels"]["seed"])
    if args.seed not in (_EXPORT_SEED_DEFAULT, seed):
        raise SystemExit(
            f"the answer-equivalence seed is preregistered as labels.seed = {seed}; "
            f"--seed {args.seed} would draw a different sample"
        )
    preregistered_target = int(config["labels"]["target_pairs"])
    annotators = tuple(item.strip() for item in args.annotators.split(",") if item.strip())
    expected = int(config["labels"].get("annotators", 2))
    if len(annotators) != expected or len(set(annotators)) != expected:
        raise SystemExit(f"--annotators must name {expected} distinct annotators")
    verdict_paths = _paths(args.verdicts)
    # A verdict file is a source of pairs too, and gives the key its recorded verdicts.
    rows = _verdict_rows(verdict_paths)
    load_verdicts(verdict_paths)  # raises on conflicting recorded verdicts
    trials = load_trials(_paths([args.trials]), with_source=True)
    pairs = match_scenarios(trials, load_scenarios(_paths([args.scenarios])))
    candidates = equivalence_candidates(
        pairs,
        rows,
        include_verdict_file_only=bool(getattr(args, "include_verdict_only_pairs", False)),
        scoring_version=getattr(args, "scoring_version", None) or SCORING_VERSION,
    )
    packets, key, manifest = build_equivalence_packets(
        candidates,
        annotators=annotators,
        target_pairs=args.target_pairs or preregistered_target,
        seed=seed,
        preregistration_sha256=preregistration_sha256(config),
        exclude_keys=answer_key_verdict_keys(_paths(args.exclude_key)),
    )
    manifest["preregistered_target_pairs"] = preregistered_target
    manifest["target_pairs_overridden"] = manifest["target_pairs"] != preregistered_target
    manifest["verdict_file_only_included"] = bool(getattr(args, "include_verdict_only_pairs", False))
    written = write_packet_files(
        packets, key, manifest, Path(args.output), Path(args.answer_key)
    )
    print(
        json.dumps(
            {
                **written,
                "candidates": len(candidates),
                "selected": manifest["selected"],
                "shortfall": manifest["shortfall"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def cmd_equivalence_agreement(args: argparse.Namespace) -> int:
    """Human-human and judge-vs-human agreement. Exit 0 only when every check passes."""
    from .validation.human_agreement import (
        load_adjudications,
        load_equivalence_labels,
        score_equivalence_agreement,
    )

    if args.kappa_threshold != 0.8 or args.gold_accuracy_threshold != 0.9:
        raise SystemExit(
            "--kappa-threshold and --gold-accuracy-threshold apply to relation-vocabulary; "
            "answer-equivalence thresholds are preregistered in configs/judge.yaml"
        )
    if not (args.answer_key and args.packet_manifest):
        raise SystemExit("--answer-key and --packet-manifest are required with answer-equivalence")
    config = load_judge_config(Path(args.judge_config) if args.judge_config else None)
    key = json.loads(Path(args.answer_key).read_text(encoding="utf-8"))
    manifest = json.loads(Path(args.packet_manifest).read_text(encoding="utf-8"))
    if key.get("task_type") != "answer_equivalence":
        raise SystemExit(f"{args.answer_key} is not an answer-equivalence answer key")
    verdict_paths = _paths(args.verdicts)
    verdicts = load_verdicts(verdict_paths) if verdict_paths else {}
    labels = load_equivalence_labels(_paths([args.annotations]))
    named = sorted({row["annotator_id"] for row in labels})
    if manifest.get("annotators") and named != sorted(manifest["annotators"]):
        raise SystemExit(f"labels come from {named}, the packets went to {manifest['annotators']}")
    result = score_equivalence_agreement(
        labels,
        key,
        verdicts,
        config,
        packet_preregistration_sha256=str(manifest.get("preregistration_sha256")),
        adjudications=load_adjudications(args.adjudications) if args.adjudications else None,
        committed_preregistration_sha256=_committed_preregistration(),
    )
    if args.write_reference:
        reference = Path(args.write_reference)
        reference.parent.mkdir(parents=True, exist_ok=True)
        reference.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in result["reference_pairs"])
        )
    if args.output:
        _write_json(Path(args.output), result)
    summary = {name: value for name, value in result.items() if name != "reference_pairs"}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


def _committed_preregistration() -> str:
    from .evaluators.judge_budget import preregistration_sha256

    return preregistration_sha256(load_judge_config(JUDGE_CONFIG))


def cmd_validate_judge(args: argparse.Namespace) -> int:
    """Judge agreement with labelled pairs from recorded verdicts. Never calls a model."""
    from .validation.human_agreement import validate_recorded_judge

    config = load_judge_config(Path(args.judge_config) if args.judge_config else None)
    pair_paths = _paths(args.pairs)
    pairs = [
        json.loads(line)
        for path in pair_paths
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    verdict_paths = _paths(args.verdicts) or [DEFAULT_VERDICTS]
    verdicts = load_verdicts(verdict_paths)
    from .evaluators.judge_budget import preregistration_sha256

    result = validate_recorded_judge(
        pairs,
        verdicts,
        config["acceptance"],
        min_pairs=args.min_pairs,
        preregistration_intact=preregistration_sha256(config) == _committed_preregistration(),
    )
    result["judge"] = {
        "model": JUDGE_MODEL,
        "prompt_version": PROMPT_VERSION,
        "calls": 0,
        "cached": result["judged"],
        "cost_usd": 0.0,
    }
    result["sources"] = {
        "pairs": [str(path) for path in pair_paths],
        "verdicts": [str(path) for path in verdict_paths],
    }
    if args.output:
        _write_json(Path(args.output), result)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["passed"] or result["passed_reduced_gate"] else 1


def register(sub: Any) -> None:
    """Add ``judge-cognitive-v2`` and ``validate-judge``."""
    judge = sub.add_parser(
        "judge-cognitive-v2",
        help="judge a run's wording misses under a dollar cap; 0 estimates without calls",
    )
    judge.add_argument("--run-id", help="rewrite this run's evaluated rows and steering report")
    judge.add_argument("--results-root")
    judge.add_argument("--trials", help="comma-separated trial JSONL files or directories")
    judge.add_argument("--scenarios", help="comma-separated world JSONL files or directories")
    judge.add_argument(
        "--scoring-version",
        choices=SCORING_VERSIONS,
        help="with --trials: the version to score raw trials under (default: the rows' own "
        "version, else the default); refused when evaluated rows record another",
    )
    judge.add_argument(
        "--budget-usd",
        type=float,
        required=True,
        help="most to spend on judge calls; 0 gives the estimate and bounds with no call",
    )
    judge.add_argument(
        "--verdicts",
        action="append",
        default=[],
        help="recorded verdict files to reuse; results/judged is always reused unless "
        "--no-recorded-verdicts",
    )
    _add_no_recorded(judge)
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
    validate = sub.add_parser(
        "validate-judge",
        help="judge agreement with labelled pairs, from recorded verdicts only (no calls)",
    )
    validate.add_argument(
        "--pairs",
        action="append",
        required=True,
        help="judge_pairs JSONL: the fixture or agreement --write-reference output (repeatable)",
    )
    validate.add_argument(
        "--verdicts",
        action="append",
        default=[],
        help="recorded verdict file or directory (default results/judged)",
    )
    validate.add_argument(
        "--min-pairs",
        type=int,
        help="judged pairs required (default acceptance.min_reference_pairs); below that "
        "only the point rates are checked and a pass is reported as passed_reduced_gate",
    )
    validate.add_argument("--judge-config")
    validate.add_argument("--output")
    validate.set_defaults(func=cmd_validate_judge)


__all__ = [
    "JUDGE_CONFIG",
    "add_annotation_options",
    "add_run_options",
    "cmd_equivalence_agreement",
    "cmd_export_equivalence_packets",
    "cmd_judge_cognitive_v2",
    "cmd_validate_judge",
    "judge_after_run",
    "preflight_run",
    "register",
]
