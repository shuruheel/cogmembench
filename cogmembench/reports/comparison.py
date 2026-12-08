"""Comparison report: system arms next to the four standard controls, on the same worlds.

Every table includes ``stateless``, ``bm25-content``, ``dense-content`` and ``transcript-full``.
The table covers every world any system arm ran on (with no system arm, every world). A report
where a control did not run on one of those worlds is refused unless the caller allows it; the
missing arm then shows as ``not run`` with a warning. A family mean is the mean over worlds of
each world's mean over its valid trials, so worlds weigh equally when repetitions differ. The
``all`` column is the mean over all worlds the arm scored, not the mean of the family means.

An arm that scored fewer worlds than the table covers (an invalid trial, or a world it did not
run) gets a warning, and ``paired`` holds each control's mean on that arm's own scored worlds.
Arms must also share the tested model, operating mode, observation turns, scaffold and the read
budget of each checkpoint; a report that mixes them is refused unless the caller allows it.

An arm whose embedder says it is not evidence (the hash embedder used for deterministic-v1 runs)
is labelled ``[hash embedder, not evidence]`` and named in the warnings.

The report also breaks scores down by each checkpoint's read budget (``by_budget``,
``by_family_budget``), using the natural-v1 per-checkpoint stated checks; nothing is rescored.
It carries capture latency and cost per world for each arm (``capture``, ``cost``, from
``reports.capture_cost``), where an unknown value is ``unknown``, never 0.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Any

from ..evaluators import trial_io
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..runners.controls import BUNDLE_KIND, CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM
from ..scenarios.schema import Scenario
from ..scenarios.transforms import stratum_of
from ..telemetry.tokens import DEFAULT_COUNTER
from ..validation.headroom_gate import gate_verdict, headroom_gate, release_headroom_check
from .capture_cost import arm_capture, arm_cost, format_usd, load_prices
from .judged_columns import require_complete_judged
from .world_paired import sign_flip_test, world_bootstrap_ci

REPORT_KIND = "cogmembench-comparison"
REPORT_SCHEMA_VERSION = 1
NON_PERSISTENT = ("stateless", "transcript", "transcript-full")
CONTROL_SET = (*CONTROL_ARMS, MATCHED_TRANSCRIPT_ARM)
NOT_EVIDENCE = " [hash embedder, not evidence]"
UNRECORDED_BUDGET = "unrecorded"
BUDGET_NOTES = (
    (
        "- The full transcript ignores the read budget; it is grouped by the budget the "
        "checkpoint declares."
    ),
    (
        "- Bitemporal checkpoints are unweighted here. Its trial score counts repair twice, so "
        "these means differ from the by-family table."
    ),
)
CONDITION_FIELDS = (
    "model",
    "operating_mode",
    "observation_turns",
    "scaffold_version",
    "budget_counter",
)
CAPTURE_NOTES = (
    (
        "- Ready is the time from the ingest call to the first poll that saw the memory "
        "readable, observed by the client. Measured submissions were seen pending at least "
        "once; censored ones were already ready at the first poll, so their time is only an "
        "upper bound and is left out of p50 and p90. The Supermemory, Mem0 and Zep adapters "
        "poll the oldest pending submission until it is ready, so later ones are usually "
        "censored and their measured values are mostly the first submission of each wait. "
        "MindGraph polls every pending job on each pass."
    ),
    (
        "- `immediate`: the adapter ingests synchronously. `n/a`: the arm has no memory. "
        "`not recorded`: the rows predate capture timing."
    ),
    (
        "- Memory cost follows configs/capture_prices.json. `unknown` means no price is known; "
        "`>= $x` is a lower bound; `local` runs in process."
    ),
    (
        "- Agent cost is estimated from the token counts and the list prices in "
        "configs/models.yaml. It is not billed spend."
    ),
)
FAMILY_TITLES = {
    "bitemporal_belief_revision": "Bitemporal",
    "recursive_investigation": "Recursive",
    "decision_lineage": "Decision lineage",
}


class ComparisonError(ValueError):
    """The inputs cannot make a fair comparison table."""


@dataclass(frozen=True)
class ComparisonInput:
    rows: list[dict[str, Any]]
    source: str
    role: str  # "controls" or "system"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def load_evaluated(paths: list[Path], role: str) -> list[ComparisonInput]:
    if role not in {"controls", "system"}:
        raise ValueError(f"unknown role: {role}")
    return [ComparisonInput(_read_jsonl(Path(path)), str(path), role) for path in paths]


def load_bundle(bundle_manifest: Path, results_root: Path | None = None) -> list[ComparisonInput]:
    """The evaluated rows of both runs in a standard-controls bundle, with role ``controls``."""
    bundle_manifest = Path(bundle_manifest)
    document = json.loads(bundle_manifest.read_text())
    if document.get("kind") != BUNDLE_KIND:
        raise ComparisonError(f"{bundle_manifest} is not a standard-controls bundle")
    root = Path(results_root) if results_root is not None else bundle_manifest.parent.parent
    return load_evaluated(
        [root / "evaluated" / f"{run_id}.jsonl" for run_id in document["runs"].values()],
        "controls",
    )


def load_raw_and_score(
    raw: list[Path],
    worlds: Path,
    role: str,
    *,
    scoring_version: str = SCORING_VERSION,
) -> list[ComparisonInput]:
    """Raw trial rows scored with the deterministic evaluator, no judge.

    ``raw`` holds trial files or directories of them; ``worlds`` is a scenario ``.jsonl`` or a
    directory of them. Rows are matched to worlds by id and public hash through
    ``trial_io.match_trials``: an unknown id, or an id shared by several worlds on a row without
    a hash, is refused, and a known id with another hash raises ``HashMismatch``. Invalid rows
    keep an empty evaluation. This is how a committed bank without evaluated rows is compared.
    """
    if role not in {"controls", "system"}:
        raise ValueError(f"unknown role: {role}")
    scenarios = trial_io.load_scenarios([Path(worlds)])
    inputs: list[ComparisonInput] = []
    for entry in raw:
        for described in trial_io.describe_inputs([Path(entry)]):
            path = described["path"]
            try:
                matched = trial_io.match_trials(trial_io.load_trials([path]), scenarios)
            except trial_io.HashMismatch as exc:
                raise trial_io.HashMismatch(f"{path}: {exc}") from exc
            except ValueError as exc:
                raise ComparisonError(f"{path}: {exc}") from exc
            rows = [
                {
                    **trial,
                    "scenario_public_hash": trial.get("scenario_public_hash")
                    or scenario.public_hash(),
                    "evaluation": (
                        trial_io.rescore(trial, scenario, scoring_version=scoring_version)
                        if trial.get("valid")
                        else {"metrics": {}, "checks": {}}
                    ),
                }
                for trial, scenario in matched
            ]
            inputs.append(ComparisonInput(rows, path, role))
    return inputs


def comparison_arm(row: dict[str, Any]) -> str:
    condition = row.get("condition")
    if condition in NON_PERSISTENT:
        return str(condition)
    backend = str(row.get("backend"))
    if condition == "automatic-passive":
        return backend
    return f"{backend}/{condition}"


def _world(row: dict[str, Any]) -> str:
    # build_comparison_report refuses rows without a public hash (or stamps it from the given
    # worlds), so this never falls back to the id, which the bank and nickname worlds share.
    return str(row.get("scenario_public_hash") or row.get("scenario_id"))


def _with_hashes(
    inputs: list[ComparisonInput], scenarios: list[Scenario] | None
) -> list[ComparisonInput]:
    """Every row with its world's public hash; plan 8.2: worlds are matched by hash.

    With ``scenarios`` each row is matched through ``trial_io.match_trials`` (an id shared by
    several worlds on a row without a hash is refused; another hash raises ``HashMismatch``)
    and stamped with the hash. Without them a row lacking a hash is refused.
    """
    out: list[ComparisonInput] = []
    for item in inputs:
        if scenarios is not None:
            try:
                matched = trial_io.match_trials([dict(row) for row in item.rows], scenarios)
            except ValueError as exc:
                if isinstance(exc, trial_io.HashMismatch):
                    raise
                raise ComparisonError(f"{item.source}: {exc}") from exc
            rows = [
                {**row, "scenario_public_hash": scenario.public_hash()} for row, scenario in matched
            ]
        else:
            lacking = sum(1 for row in item.rows if not row.get("scenario_public_hash"))
            if lacking:
                raise ComparisonError(
                    f"{item.source}: {lacking} row(s) carry no scenario_public_hash; give the "
                    "worlds (--worlds) so they are matched by id and hash"
                )
            rows = item.rows
        out.append(ComparisonInput(rows, item.source, item.role))
    return out


def _public_hashes(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row["scenario_public_hash"]) for row in rows if row.get("scenario_public_hash")}


def _embedding(row: dict[str, Any]) -> dict[str, Any]:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    embedding = metadata.get("embedding")
    if isinstance(embedding, dict):
        return embedding
    return {}


def _not_evidence(row: dict[str, Any]) -> bool:
    metadata = ((row.get("usage") or {}).get("metadata")) or {}
    return (
        metadata.get("scientific_evidence") is False
        or _embedding(row).get("scientific_evidence") is False
    )


def _label(arm: str, embedding_model: str | None) -> str:
    if arm == "stateless":
        return "Stateless"
    if arm == "bm25-content":
        return "Keyword search over session text (bm25-content)"
    if arm == "dense-content":
        return f"Dense search over session text (dense-content, {embedding_model or 'unknown'})"
    if arm == "transcript-full":
        return "Full transcript"
    if arm == MATCHED_TRANSCRIPT_ARM:
        return "Transcript cut to the read budget"
    return arm


def _arm_order(arms: set[str]) -> list[str]:
    controls = [arm for arm in CONTROL_SET if arm in arms]
    return controls + sorted(arms - set(CONTROL_SET))


def _checkpoints(row: dict[str, Any]) -> list[str]:
    for key in ("retrievals", "answers"):
        value = row.get(key)
        if isinstance(value, dict) and value:
            return list(value)
    return []


def trial_evaluations(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The evaluation of each agent trial on the row's read: the primary one, then the
    replicates (``evaluation_replicates``, written when a run asked for ``agent_trials`` > 1)."""
    replicates = row.get("evaluation_replicates") or []
    return [row.get("evaluation") or {}, *(item for item in replicates if isinstance(item, dict))]


def row_metric(row: dict[str, Any], metric: str = "answer_accuracy") -> float | None:
    """The row's score: the mean of ``metric`` over its agent trials, ``None`` when none has it."""
    values = [
        float(value)
        for evaluation in trial_evaluations(row)
        if (value := (evaluation.get("metrics") or {}).get(metric)) is not None
    ]
    return fmean(values) if values else None


def checkpoint_scores(
    row: dict[str, Any], metric: str = "answer_accuracy"
) -> dict[str, float] | None:
    """Per-checkpoint scores of an evaluated row, or ``None`` when it cannot be broken down.

    For ``answer_accuracy`` these are the natural-v1 stated checks already in the evaluation
    (bitemporal ``stated_checks``, recursive ``checks.stated``): the mean of each checkpoint's
    field booleans. A row with one checkpoint (decision lineage's ``audit``) takes the metric
    itself. Any other metric on a row with several checkpoints is not broken down: per-checkpoint
    judged scores, for one, are not recorded. With several agent trials on the row, a
    checkpoint's score is its mean over the trials.
    """
    per_trial = [
        _evaluation_checkpoint_scores(row, evaluation, metric)
        for evaluation in trial_evaluations(row)
    ]
    if any(scores is None for scores in per_trial):
        return None
    first = per_trial[0]
    return {
        checkpoint: fmean(scores[checkpoint] for scores in per_trial if checkpoint in scores)
        for checkpoint in first
    }


def _evaluation_checkpoint_scores(
    row: dict[str, Any], evaluation: dict[str, Any], metric: str
) -> dict[str, float] | None:
    if metric == "answer_accuracy":
        stated = evaluation.get("stated_checks")
        if not isinstance(stated, dict):
            stated = (evaluation.get("checks") or {}).get("stated")
        if isinstance(stated, dict) and stated:
            return {
                str(checkpoint): (
                    fmean(bool(value) for value in fields.values()) if fields else 0.0
                )
                for checkpoint, fields in stated.items()
            }
    checkpoints = _checkpoints(row)
    value = (evaluation.get("metrics") or {}).get(metric)
    if len(checkpoints) == 1 and value is not None:
        return {checkpoints[0]: float(value)}
    return None


def checkpoint_budget(
    row: dict[str, Any], checkpoint: str, default: int | None = None
) -> int | None:
    """The read budget in tokens the trial recorded for a checkpoint, else ``default``."""
    retrieval = (row.get("retrievals") or {}).get(checkpoint)
    if isinstance(retrieval, dict) and isinstance(retrieval.get("budget_tokens"), int):
        return int(retrieval["budget_tokens"])
    return default


def _condition_value(row: dict[str, Any], field: str) -> Any:
    value = row.get(field)
    if field == "scaffold_version" and value is None and isinstance(row.get("scaffold"), dict):
        value = row["scaffold"].get("version")
    if field == "budget_counter" and value is None:
        value = DEFAULT_COUNTER  # rows written before the counter was a setting
    return value


def condition_differences(
    rows_by_arm: dict[str, list[dict[str, Any]]],
    worlds: set[str],
    budget_free_arms: tuple[str, ...] = (),
) -> list[str]:
    """What the arms did not share: tested model, mode, turns, scaffold, checkpoint budgets.

    A field a row does not record is not compared. Rows of an absent capability are skipped.
    Arms in ``budget_free_arms`` (the budget sweep's ``stateless`` and ``transcript-full``, run
    once for every budget) skip the budget check only.
    """
    values: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    budgets: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    for arm, rows in rows_by_arm.items():
        for row in rows:
            if _world(row) not in worlds or row.get("capability_absent"):
                continue
            for field in CONDITION_FIELDS:
                value = _condition_value(row, field)
                if value is not None:
                    values[field][arm].add(str(value))
            if arm in budget_free_arms:
                continue
            for checkpoint in row.get("retrievals") or {}:
                budget = checkpoint_budget(row, checkpoint)
                if budget is not None:
                    budgets[f"{row.get('family')}/{checkpoint}"][arm].add(budget)
    differences = []
    for field in CONDITION_FIELDS:
        by_arm = values.get(field, {})
        if len(set().union(*by_arm.values())) > 1:
            detail = "; ".join(f"{arm} {'/'.join(sorted(v))}" for arm, v in sorted(by_arm.items()))
            differences.append(f"{field} differs: {detail}")
    mixed = {
        checkpoint: by_arm
        for checkpoint, by_arm in sorted(budgets.items())
        if len(set().union(*by_arm.values())) > 1
    }
    if mixed:
        checkpoint, by_arm = next(iter(mixed.items()))
        detail = "; ".join(
            f"{arm} {'/'.join(str(b) for b in sorted(v))}" for arm, v in sorted(by_arm.items())
        )
        differences.append(
            f"read budget differs at {len(mixed)} checkpoint(s), e.g. {checkpoint}: {detail}"
        )
    return differences


def _budget_key(budget: int | None) -> str:
    return UNRECORDED_BUDGET if budget is None else str(budget)


def _budget_cells(
    valid: list[dict[str, Any]], metric: str, family_of: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any], int]:
    overall: dict[str, list[float]] = defaultdict(list)
    by_family: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    not_broken_down = 0
    for row in valid:
        scores = checkpoint_scores(row, metric)
        if scores is None:
            not_broken_down += 1
            continue
        family = family_of.get(_world(row), str(row.get("family")))
        for checkpoint, score in scores.items():
            key = _budget_key(checkpoint_budget(row, checkpoint))
            overall[key].append(score)
            by_family[family][key].append(score)

    def cells(values: dict[str, list[float]]) -> dict[str, Any]:
        return {
            key: {"mean": fmean(scores), "checkpoints": len(scores)}
            for key, scores in sorted(values.items(), key=lambda item: _budget_sort(item[0]))
        }

    return (
        cells(overall),
        {family: cells(values) for family, values in by_family.items()},
        not_broken_down,
    )


def _budget_sort(key: str) -> tuple[int, int]:
    return (1, 0) if key == UNRECORDED_BUDGET else (0, int(key))


def build_comparison_report(
    inputs: list[ComparisonInput],
    *,
    metric: str = "answer_accuracy",
    prices: dict[str, Any] | None = None,
    require_controls: bool = True,
    include_system_run_controls: bool = False,
    allow_mismatched_conditions: bool = False,
    scenarios: list[Scenario] | None = None,
    headroom_report: dict[str, Any] | None = None,
    budget_free_arms: tuple[str, ...] = (),
    best_controls: tuple[str, ...] = CONTROL_ARMS,
    amortise: bool = False,
    usage_ledgers: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Arm means by family on the worlds the system arms ran; refuses an unfair table.

    ``budget_free_arms`` skip the read-budget check (``condition_differences``), and
    ``best_controls`` are the arms ``system_minus_best_control`` picks from. The budget sweep
    passes its budget-free arms and its budget-bound controls; the defaults keep this report.

    With ``scenarios`` (the worlds the rows ran on) the report also has ``by_stratum``
    (``family/tier/recipe``, ``transforms.stratum_of``), splits a family that mixes recipes
    into its strata in ``by_family`` (plan 8.10: classic and apply recursive worlds are never
    averaged together), and a ``headroom`` section: p1's ``headroom_gate`` measured on the
    comparison's own control rows, or, with ``headroom_report``, that report checked through
    ``release_headroom_check`` (which refuses a proxy). A failing stratum is a warning.

    With ``amortise`` the report also has ``amortised``: cost per correct answer amortised
    over the reads one ingestion serves (``reports.amortised_cost``), with E from
    ``usage_ledgers`` (arm to ``read_usage_ledger`` output) where given.
    """
    prices = prices if prices is not None else load_prices()
    scenarios = list(scenarios) if scenarios is not None else None
    inputs = _with_hashes(inputs, scenarios)
    rows_by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in inputs:
        for row in item.rows:
            arm = comparison_arm(row)
            if item.role == "controls" and arm not in CONTROL_SET:
                continue
            if item.role == "system" and arm in CONTROL_SET and not include_system_run_controls:
                continue
            rows_by_arm[arm].append(row)

    versions = {
        row["evaluation"].get("scoring_version")
        for rows in rows_by_arm.values()
        for row in rows
        if row.get("valid") and row.get("evaluation", {}).get("scoring_version")
    }
    if len(versions) > 1:
        raise ComparisonError(f"rows mix scoring versions: {sorted(versions)}")

    family_of: dict[str, str] = {}
    worlds_by_arm: dict[str, set[str]] = {}
    for arm, rows in rows_by_arm.items():
        worlds_by_arm[arm] = set()
        for row in rows:
            family_of[_world(row)] = str(row.get("family"))
            worlds_by_arm[arm].add(_world(row))
    systems = [arm for arm in rows_by_arm if arm not in CONTROL_SET]
    required = (
        set().union(*(worlds_by_arm[arm] for arm in systems))
        if systems
        else set(family_of)
    )

    warnings: list[str] = []
    missing: list[dict[str, Any]] = []
    for arm in CONTROL_ARMS:
        uncovered = sorted(required - worlds_by_arm.get(arm, set()))
        if uncovered:
            missing.append({"arm": arm, "worlds": uncovered})
    if missing and require_controls:
        detail = "; ".join(f"{item['arm']} on {len(item['worlds'])} world(s)" for item in missing)
        raise ComparisonError(f"standard controls missing: {detail}")
    for item in missing:
        warnings.append(f"{item['arm']} not run on {len(item['worlds'])} world(s)")
    for arm in systems:
        uncovered = required - worlds_by_arm[arm]
        if uncovered:
            warnings.append(f"{arm} not run on {len(uncovered)} world(s)")

    differences = condition_differences(rows_by_arm, required, budget_free_arms)
    if differences and not allow_mismatched_conditions:
        raise ComparisonError(
            "arms ran under different conditions: "
            + " | ".join(differences)
            + " (pass --allow-mismatched-conditions to compare anyway)"
        )
    for difference in differences:
        warnings.append(f"cells are not comparable, {difference}")

    family_of = {world: family for world, family in family_of.items() if world in required}
    strata_of: dict[str, str] = {}
    if scenarios is not None:
        by_hash = trial_io.index_by_public_hash(scenarios)
        strata_of = {world: stratum_of(by_hash[world]) for world in family_of}
        recipes: dict[str, set[str]] = defaultdict(set)
        for world, family in family_of.items():
            recipes[family].add(strata_of[world])
        for family, strata in sorted(recipes.items()):
            if len(strata) > 1:
                warnings.append(
                    f"{family} mixes {len(strata)} recipe strata; its by_family cells are "
                    "split by stratum, never averaged together"
                )
                for world in [w for w, f in family_of.items() if f == family]:
                    family_of[world] = strata_of[world]
    else:
        warnings.append(
            "worlds not given (--worlds): recipe strata and the headroom gate are not checked; "
            "a family mixing recipes (classic and apply recursive worlds) is one cell"
        )
    present = set(family_of.values())
    families = [name for name in FAMILY_TITLES if name in present]
    families += sorted(present - set(FAMILY_TITLES))
    arms_present = set(rows_by_arm) | set(CONTROL_ARMS)
    arm_docs: list[dict[str, Any]] = []
    by_family: dict[str, dict[str, Any]] = {}
    by_budget: dict[str, dict[str, Any]] = {}
    by_family_budget: dict[str, dict[str, Any]] = {}
    not_broken_down: dict[str, int] = {}
    capture: dict[str, dict[str, Any]] = {}
    cost: dict[str, dict[str, Any]] = {}
    invalid_trials: dict[str, int] = {}
    world_means: dict[str, dict[str, float]] = {}
    by_stratum: dict[str, dict[str, Any]] = {}
    stratum_names = sorted(set(strata_of.values()))
    dense_model: str | None = None
    for arm in _arm_order(arms_present):
        rows = [row for row in rows_by_arm.get(arm, []) if _world(row) in required]
        valid = [row for row in rows if row.get("valid")]
        try:
            require_complete_judged(valid, metric)
        except ValueError as exc:
            raise ComparisonError(f"{arm}: {exc}") from exc
        invalid_trials[arm] = sum(
            not row.get("valid") and not row.get("capability_absent") for row in rows
        )
        models = sorted(
            {
                str(_embedding(row)["embedding_model"])
                for row in valid
                if _embedding(row).get("embedding_model")
            }
        )
        embedding_model = ", ".join(models) or None
        if arm == "dense-content":
            dense_model = embedding_model
        scientific = not any(_not_evidence(row) for row in valid)
        notes = [] if scientific else ["hash embedder: CI only, not evidence"]
        if not scientific:
            warnings.append(f"{arm} uses the hash embedder: CI only, not evidence")
        arm_docs.append(
            {
                "arm": arm,
                "kind": "control" if arm in CONTROL_SET else "system",
                "label": _label(arm, embedding_model) + ("" if scientific else NOT_EVIDENCE),
                "scientific": scientific,
                "notes": notes,
                # Agent trials per read, [fewest, most] over the arm's valid rows; given only
                # when a row has more than one, so one-trial reports are unchanged.
                **(
                    {"agent_trials": [min(counts), max(counts)]}
                    if (counts := [len(trial_evaluations(row)) for row in valid])
                    and max(counts) > 1
                    else {}
                ),
                "world_set_sha256": (
                    trial_io.world_set_sha256(hashes) if (hashes := _public_hashes(rows)) else None
                ),
            }
        )
        scored = _scored(valid, metric)
        world_means[arm] = {world: fmean(values) for world, values in scored.items()}
        by_family[arm] = _family_cells(rows, scored, families, family_of)
        if strata_of:
            by_stratum[arm] = _family_cells(rows, scored, stratum_names, strata_of)
        absent = {_world(row) for row in rows if row.get("capability_absent")}
        unscored = {_world(row) for row in rows} - set(world_means[arm]) - absent
        if unscored:
            warnings.append(
                f"{arm}: no valid trial on {len(unscored)} world(s); its means leave them out"
            )
        empty = "absent" if absent and not valid else "not run"
        by_budget[arm], by_family_budget[arm], not_broken_down[arm] = _budget_cells(
            valid, metric, family_of
        )
        capture[arm] = arm_capture(valid, _world, empty_status=empty)
        cost[arm] = arm_cost(valid, prices, _world, empty_status=empty)
        if capture[arm]["status"] == "partial":
            warnings.append(
                f"{arm}: capture timing recorded on {capture[arm]['trials_recorded']} of "
                f"{capture[arm]['trials_recorded'] + capture[arm]['trials_not_recorded']} trials"
            )

    paired = _paired(world_means, systems, set(family_of))
    versus_controls = _versus_best_control(
        world_means, systems, family_of, controls=best_controls
    )
    version = next(iter(versions), None)
    headroom = _headroom(
        rows_by_arm, required, scenarios, headroom_report, metric, version or SCORING_VERSION
    )
    for name, cell in sorted((headroom.get("strata") or {}).items()):
        if not cell["passed"]:
            warnings.append(
                f"headroom gate: stratum {name} {cell['verdict']}; system-minus-control "
                "differences there cannot separate memory from search"
            )

    report: dict[str, Any] = {
        "kind": REPORT_KIND,
        "schema_version": REPORT_SCHEMA_VERSION,
        "scoring_version": version,
        "metric": metric,
        "worlds": len(required),
        "families": families,
        "inputs": [
            {"source": item.source, "role": item.role, "rows": len(item.rows)} for item in inputs
        ],
        "controls": {
            "complete": not missing,
            "missing": missing,
            "scientific": all(doc["scientific"] for doc in arm_docs if doc["kind"] == "control"),
            "dense_embedding_model": dense_model,
        },
        "arms": arm_docs,
        "by_family": by_family,
        "conditions": {"matched": not differences, "differences": differences},
        "by_budget": by_budget,
        "not_broken_down": not_broken_down,
        "by_family_budget": by_family_budget,
        "paired": paired,
        "by_stratum": by_stratum,
        "headroom": headroom,
        "system_minus_best_control": versus_controls,
        "capture": capture,
        "cost": cost,
        "invalid_trials": invalid_trials,
        "warnings": warnings,
    }
    if amortise:
        # Imported here: amortised_cost reads checkpoint scores from this module.
        from .amortised_cost import build_amortised, checkpoints_per_history, split_by_budget

        rows_by_budget, free_rows = split_by_budget(
            {
                arm: [row for row in rows if _world(row) in required]
                for arm, rows in rows_by_arm.items()
            }
        )
        report["amortised"] = build_amortised(
            rows_by_budget,
            free_rows,
            prices=prices,
            metric=metric,
            family_of=lambda row: family_of.get(_world(row), str(row.get("family"))),
            shared=checkpoints_per_history(scenarios),
            ledgers=usage_ledgers,
        )
    return report


def _scored(valid: list[dict[str, Any]], metric: str) -> dict[str, list[float]]:
    per_world: dict[str, list[float]] = defaultdict(list)
    for row in valid:
        value = row_metric(row, metric)
        if value is not None:
            per_world[_world(row)].append(value)
    return per_world


def _paired(
    world_means: dict[str, dict[str, float]], systems: list[str], worlds: set[str]
) -> dict[str, Any]:
    """Each arm's mean on a system arm's own scored worlds, when it scored fewer than all."""
    paired: dict[str, Any] = {}
    for system in systems:
        own = set(world_means.get(system, {}))
        if not own or own == worlds:
            continue
        means = {}
        for arm in _arm_order(set(world_means)):
            shared = sorted(own & set(world_means[arm]))
            means[arm] = {
                "mean": fmean(world_means[arm][world] for world in shared) if shared else None,
                "worlds": len(shared),
            }
        paired[system] = {"worlds": len(own), "means": means}
    return paired


def _versus_best_control(
    world_means: dict[str, dict[str, float]],
    systems: list[str],
    family_of: dict[str, str],
    controls: tuple[str, ...] = CONTROL_ARMS,
) -> dict[str, Any]:
    """Per system arm: minus the best standard control, by world, with p3's world inference.

    The best control is the standard control with the highest mean on the worlds both arms
    scored. The interval is ``world_paired.world_bootstrap_ci`` (worlds resampled within
    family) and the p value ``world_paired.sign_flip_test``.
    """
    out: dict[str, Any] = {}
    for system in systems:
        own = world_means.get(system, {})
        best: tuple[float, str, list[str]] | None = None
        for control in controls:
            shared = sorted(set(own) & set(world_means.get(control, {})))
            if not shared:
                continue
            mean = fmean(world_means[control][world] for world in shared)
            if best is None or mean > best[0]:
                best = (mean, control, shared)
        if best is None:
            out[system] = {"control": None, "worlds": 0}
            continue
        _, control, shared = best
        differences = [own[world] - world_means[control][world] for world in shared]
        ci = world_bootstrap_ci(differences, [family_of.get(world, "all") for world in shared])
        out[system] = {
            "control": control,
            "worlds": len(shared),
            "mean_difference": fmean(differences),
            "ci95": list(ci) if ci else None,
            "sign_flip_p": sign_flip_test(differences)["p_value"],
        }
    return out


def _headroom(
    rows_by_arm: dict[str, list[dict[str, Any]]],
    required: set[str],
    scenarios: list[Scenario] | None,
    report: dict[str, Any] | None,
    metric: str,
    scoring_version: str,
) -> dict[str, Any]:
    """The headroom gate for the comparison's worlds (plan 5 and 8.3)."""
    if scenarios is None:
        if report is not None:
            raise ComparisonError("a headroom report is checked on the worlds; give --worlds")
        return {"status": "not checked", "reason": "worlds not given"}
    worlds = [s for s in scenarios if s.public_hash() in required]
    if report is not None:
        try:
            check = release_headroom_check(worlds, dict(report))
        except ValueError as exc:  # a proxy, other thresholds or another scoring version
            raise ComparisonError(f"headroom report: {exc}") from exc
        return {
            "status": "checked",
            "source": "headroom report",
            "report_sha256": check["report_sha256"],
            "passed": check["releasable"],
            "strata": {
                name: {
                    "passed": cell["passed"],
                    "verdict": (
                        f"passed on {cell['evidence']}" if cell["passed"] else "fails or unmeasured"
                    ),
                    "worlds": cell["release_worlds"],
                    "measured_worlds": cell["release_worlds_measured"],
                }
                for name, cell in check["strata"].items()
            },
        }
    controls = [
        row
        for arm in CONTROL_SET
        for row in rows_by_arm.get(arm, [])
        if _world(row) in required
    ]
    gate_metric = metric if metric in ("answer_accuracy", "answer_accuracy_judged") else (
        "answer_accuracy"
    )
    try:
        gate = headroom_gate(
            worlds, controls, metric=gate_metric, scoring_version=scoring_version
        )
    except ValueError as exc:
        return {"status": "not computed", "reason": str(exc)}
    return {
        "status": "measured",
        "source": "these control rows",
        "metric": gate_metric,
        "passed": gate["passed"],
        "strata": {
            name: {
                "passed": cell["passed"],
                "verdict": gate_verdict(cell),
                # Both control arms; the gate's control is the one with the higher mean.
                "keyword": cell["arms"]["keyword-control"]["mean"],
                "dense": cell["arms"]["dense-control"]["mean"],
                "control_arm": cell["control_arm"],
                "control": cell["control"],
                "control_upper95": cell["control_upper95"],
                "ceiling": cell["ceiling"],
                "ceiling_lower95": cell["ceiling_lower95"],
                "worlds": cell["worlds"],
                "measured_worlds": cell["measured_worlds"],
            }
            for name, cell in gate["strata"].items()
        },
    }


def _family_cells(
    rows: list[dict[str, Any]],
    per_world: dict[str, list[float]],
    families: list[str],
    family_of: dict[str, str],
) -> dict[str, Any]:
    world_means = {world: fmean(values) for world, values in per_world.items()}
    trials = {world: len(values) for world, values in per_world.items()}
    absent = {_world(row) for row in rows if row.get("capability_absent")}

    def cell(worlds: list[str]) -> dict[str, Any]:
        scored = [world for world in worlds if world in world_means]
        if scored:
            return {
                "mean": fmean(world_means[world] for world in scored),
                "worlds": len(scored),
                "trials": sum(trials[world] for world in scored),
                "status": "ok",
            }
        status = "absent" if any(world in absent for world in worlds) else "not run"
        return {"mean": None, "worlds": 0, "trials": 0, "status": status}

    cells = {
        family: cell([world for world, name in family_of.items() if name == family])
        for family in families
    }
    cells["all"] = cell(list(family_of))
    return cells


def _fmt(cell: dict[str, Any]) -> str:
    return f"{cell['mean']:.2f}" if cell["status"] == "ok" else cell["status"]


def render_comparison_markdown(report: dict[str, Any]) -> str:
    families = report["families"]
    controls = report["controls"]
    lines = [
        "# Comparison",
        "",
        f"- Worlds: {report['worlds']}",
        f"- Metric: {report['metric']}",
        f"- Scoring version: {report['scoring_version'] or 'unknown'}",
        "- Standard controls: "
        + ("complete" if controls["complete"] else "incomplete")
        + ("" if controls["scientific"] else "; not evidence (hash embedder)"),
    ]
    invalid = {arm: count for arm, count in report["invalid_trials"].items() if count}
    if invalid:
        detail = ", ".join(f"{arm} {count}" for arm, count in invalid.items())
        lines.append(f"- Invalid trials, left out of the means: {detail}")
    lines += [f"- Warning: {warning}" for warning in report["warnings"]]
    header = ["Arm", *(FAMILY_TITLES.get(family, family) for family in families), "All", "Worlds"]
    lines += ["", "## By family", "", "| " + " | ".join(header) + " |"]
    lines.append("|" + "|".join("---" for _ in header) + "|")
    for arm in report["arms"]:
        cells = report["by_family"][arm["arm"]]
        values = [_fmt(cells[family]) for family in families]
        lines.append(
            "| "
            + " | ".join([arm["label"], *values, _fmt(cells["all"]), str(cells["all"]["worlds"])])
            + " |"
        )
    lines += _paired_markdown(report)
    lines += _stratum_markdown(report)
    lines += _headroom_markdown(report)
    lines += _versus_markdown(report)
    lines += _budget_markdown(report)
    lines += _capture_cost_markdown(report)
    if report.get("amortised"):
        from .amortised_cost import render_amortised_markdown

        labels = {arm["arm"]: arm["label"] for arm in report["arms"]}
        lines += render_amortised_markdown(report["amortised"], labels, FAMILY_TITLES)
    return "\n".join(lines) + "\n"


def _paired_markdown(report: dict[str, Any]) -> list[str]:
    paired = report.get("paired") or {}
    if not paired:
        return []
    lines = [
        "",
        "## On each system's scored worlds",
        "",
        (
            "A system arm scored fewer worlds than the table covers. Each row gives every arm's "
            "mean on that system's scored worlds, then the number of those worlds the arm scored."
        ),
        "",
    ]
    labels = {arm["arm"]: arm["label"] for arm in report["arms"]}
    for system, entry in paired.items():
        lines += [f"### {labels.get(system, system)} ({entry['worlds']} worlds)", ""]
        lines += _table(
            ["Arm", "Mean", "Worlds"],
            [
                [
                    labels.get(arm, arm),
                    "-" if cell["mean"] is None else f"{cell['mean']:.2f}",
                    str(cell["worlds"]),
                ]
                for arm, cell in entry["means"].items()
            ],
        )
        lines.append("")
    return lines[:-1]


def _stratum_markdown(report: dict[str, Any]) -> list[str]:
    by_stratum = report.get("by_stratum") or {}
    if not by_stratum:
        return []
    names = sorted({name for cells in by_stratum.values() for name in cells if name != "all"})
    lines = ["", "## By stratum (family/tier/recipe)", ""]
    body = []
    for arm in report["arms"]:
        cells = by_stratum.get(arm["arm"])
        if cells:
            body.append([arm["label"], *(_fmt(cells[name]) for name in names)])
    return lines + _table(["Arm", *names], body)


def _headroom_markdown(report: dict[str, Any]) -> list[str]:
    headroom = report.get("headroom") or {}
    lines = ["", "## Headroom gate", ""]
    if headroom.get("status") not in ("measured", "checked"):
        reason = headroom.get("reason", "")
        return lines + [f"Not checked: {reason}. Give --worlds to measure it on these controls."]
    lines.append(
        f"Source: {headroom['source']}. "
        + ("Every stratum passes." if headroom["passed"] else "Some strata fail: read their "
           "system-minus-control differences as search, not memory.")
    )
    lines.append("")
    lines += [
        (
            "The control is the better of keyword and dense search; a stratum passes on "
            "one-sided 95% world-bootstrap bounds (docs/HEADROOM.md)."
        ),
        "",
    ]
    body = [
        [
            name,
            cell["verdict"],
            cell.get("control_arm") or "-",
            str(cell["measured_worlds"]),
            str(cell["worlds"]),
        ]
        for name, cell in sorted(headroom["strata"].items())
    ]
    return lines + _table(["Stratum", "Verdict", "Control", "Measured worlds", "Worlds"], body)


def _versus_markdown(report: dict[str, Any]) -> list[str]:
    versus = report.get("system_minus_best_control") or {}
    if not versus:
        return []
    labels = {arm["arm"]: arm["label"] for arm in report["arms"]}
    body = []
    for system, cell in versus.items():
        if cell.get("control") is None:
            body.append([labels.get(system, system), "-", "-", "-", "-", "0"])
            continue
        ci = cell["ci95"]
        body.append(
            [
                labels.get(system, system),
                labels.get(cell["control"], cell["control"]),
                f"{cell['mean_difference']:+.3f}",
                "-" if ci is None else f"[{ci[0]:+.3f}, {ci[1]:+.3f}]",
                "-" if cell["sign_flip_p"] is None else f"{cell['sign_flip_p']:.3f}",
                str(cell["worlds"]),
            ]
        )
    lines = [
        "",
        "## System minus the best control",
        "",
        "World-level: 95% bootstrap interval resampling worlds within family; sign-flip p.",
        "",
    ]
    return lines + _table(
        ["System", "Best control", "Difference", "95% CI", "Sign-flip p", "Worlds"], body
    )


def _table(header: list[str], body: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return lines + ["| " + " | ".join(row) + " |" for row in body]


def _budget_cell(cells: dict[str, Any], key: str) -> str:
    cell = cells.get(key)
    if not cell:
        return "-"
    return f"{cell['mean']:.2f} ({cell['checkpoints']})"


def _budget_columns(cells_by_arm: list[dict[str, Any]]) -> list[str]:
    keys = {key for cells in cells_by_arm for key in cells}
    return sorted(keys, key=_budget_sort)


def _budget_title(key: str) -> str:
    return "Budget unrecorded" if key == UNRECORDED_BUDGET else f"{key} tokens"


def _not_broken_down_note(report: dict[str, Any]) -> list[str]:
    skipped = {
        arm: count for arm, count in report["not_broken_down"].items() if count
    }
    if not skipped:
        return []
    detail = ", ".join(f"{arm} {count}" for arm, count in skipped.items())
    return [
        f"- Trials not broken down (per-checkpoint {report['metric']} not recorded): {detail}."
    ]


def _budget_markdown(report: dict[str, Any]) -> list[str]:
    arms = report["arms"]
    by_budget = report["by_budget"]
    columns = _budget_columns([by_budget[arm["arm"]] for arm in arms])
    lines = ["", "## By read budget", ""]
    if not columns:
        return lines + ["No row could be broken down by checkpoint.", *_not_broken_down_note(report)]
    lines.append(
        "Each cell is the mean score over checkpoints read at that budget, then the number of "
        "checkpoints."
    )
    lines.append("")
    lines += _table(
        ["Arm", *(_budget_title(key) for key in columns)],
        [[arm["label"], *(_budget_cell(by_budget[arm["arm"]], key) for key in columns)]
         for arm in arms],
    )
    for family in report["families"]:
        family_cells = [report["by_family_budget"][arm["arm"]].get(family, {}) for arm in arms]
        family_columns = _budget_columns(family_cells)
        if len(family_columns) < 2:
            continue
        lines += ["", f"### {FAMILY_TITLES.get(family, family)} by read budget", ""]
        lines += _table(
            ["Arm", *(_budget_title(key) for key in family_columns)],
            [[arm["label"], *(_budget_cell(cells, key) for key in family_columns)]
             for arm, cells in zip(arms, family_cells)],
        )
    lines += ["", *BUDGET_NOTES]
    return lines + _not_broken_down_note(report)


def _seconds(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.1f}"


def _capture_cells(capture: dict[str, Any]) -> list[str]:
    status = capture["status"]
    if status in {"n/a", "immediate", "not run", "absent", "not recorded"}:
        return [status] * 4
    p50 = capture["ready_p50_s"]
    if p50 is None and capture["censored"]:
        ready_p50 = f"<= {capture['ready_p50_upper_bound_s']:.1f}"
    else:
        ready_p50 = _seconds(p50)
    return [
        ready_p50,
        _seconds(capture["ready_p90_s"]),
        f"{capture['measured']} / {capture['censored']}",
        _seconds(capture["read_wait_s_per_world"]),
    ]


def _capture_cost_markdown(report: dict[str, Any]) -> list[str]:
    header = [
        "Arm",
        "Ready p50 (s)",
        "Ready p90 (s)",
        "Measured / censored",
        "Read wait per world (s)",
        "Memory $ per world",
        "Agent $ per world (est.)",
    ]
    body = []
    for arm in report["arms"]:
        name = arm["arm"]
        cost = report["cost"][name]
        body.append(
            [
                arm["label"],
                *_capture_cells(report["capture"][name]),
                format_usd(cost["memory_usd_per_world"], cost["memory_cost_status"]),
                format_usd(cost["agent_usd_per_world"], cost["agent_cost_status"]),
            ]
        )
    return [
        "",
        "## Capture and cost",
        "",
        *_table(header, body),
        "",
        *CAPTURE_NOTES,
    ]
