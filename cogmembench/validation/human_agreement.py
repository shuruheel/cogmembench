from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import ROOT
from ..evaluators.judge_ledger import (
    FIELD_FAMILY,
    NATURAL_FAMILIES,
    JudgeRequest,
    judge_requests,
)
from ..evaluators.judged import JUDGE_MODEL, PROMPT_VERSION
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..scenarios.schema import Scenario
from ..scenarios.world import LedgerOperation, WorldLedger

RELATION_LABELS = [
    "supports",
    "contradicts",
    "derived_from",
    "depends_on",
    "supersedes",
    "motivates",
    "implements",
    "produces",
    "learned_from",
    "applies_to",
    "invalidates",
    "unrelated",
    "ambiguous",
]

DECISION_RULES = {
    "supports": "The subject is evidence or a reason that raises support for the object.",
    "contradicts": "The subject and object make mutually incompatible claims in the same scope.",
    "derived_from": "The subject is an inference computed from the object.",
    "depends_on": "The subject remains valid or executable only if the object holds.",
    "supersedes": "The subject is the newer replacement for the object while preserving history.",
    "motivates": "The subject decision or goal is the reason the object action was chosen.",
    "implements": "The subject action or plan realizes the object decision or goal.",
    "produces": "The subject action causally yields the object outcome.",
    "learned_from": "The subject lesson was consolidated from the object experience or failure.",
    "applies_to": "The subject rule is valid for the object situation or scope.",
    "invalidates": "The subject correction makes the object no longer acceptable in its scope.",
    "unrelated": "No listed directed relation is supported between subject and object.",
    "ambiguous": "The supplied text is insufficient to choose one relation without guessing.",
}

ANCHORS = (
    ("supports", "The database saturation metric is sustained.", "The database is overloaded."),
    ("contradicts", "The cache is unavailable.", "The cache is healthy."),
    ("derived_from", "The failure is caused by pool exhaustion.", "The pool metric and trace."),
    ("depends_on", "Deploy the repair plan.", "The rollback window remains open."),
    ("supersedes", "Use parser version 3.", "Use parser version 2."),
    ("motivates", "Choose the low-impact repair.", "Apply the low-impact repair."),
    ("implements", "Apply the low-impact repair.", "Choose the low-impact repair."),
    ("produces", "Restart the exhausted worker pool.", "Request latency recovers."),
    ("learned_from", "Check pool limits before scaling workers.", "The pool exhaustion failure."),
    ("applies_to", "Use bounded retries for transient failures.", "A transient network reset."),
    ("invalidates", "The timestamp was corrected to Tuesday.", "The event occurred Monday."),
    ("unrelated", "The database metric is elevated.", "The design review is next Thursday."),
)


def _task(subject: str, object_: str, gold: str, locator: str) -> dict[str, Any]:
    task_id = hashlib.sha256(f"{locator}\0{gold}\0{subject}\0{object_}".encode()).hexdigest()[:24]
    return {
        "task_id": task_id,
        "task_type": "relation_vocabulary",
        "subject_text": subject,
        "object_text": object_,
        "question": "Which relation best completes: SUBJECT [relation] OBJECT?",
        "labels": RELATION_LABELS,
        "gold": gold,
    }


def build_blinded_annotation_packet(
    scenarios: list[Scenario], *, sample_size: int = 50, seed: int = 1729
) -> tuple[dict[str, Any], dict[str, Any]]:
    candidates = [
        _task(subject, object_, gold, f"anchor:{index}")
        for index, (gold, subject, object_) in enumerate(ANCHORS)
    ]
    for scenario in scenarios:
        ledger_data = scenario.hidden_world.get("world_ledger")
        if not ledger_data:
            continue
        ledger = WorldLedger.from_dict(ledger_data)
        artifacts = {
            entry.artifact.artifact_id: entry.artifact
            for entry in ledger.entries
            if entry.artifact is not None
        }
        for entry in ledger.entries:
            if entry.operation is LedgerOperation.LINK and entry.relation is not None:
                subject = artifacts.get(str(entry.source_id))
                object_ = artifacts.get(str(entry.target_id))
                if subject and object_:
                    candidates.append(
                        _task(
                            subject.content,
                            object_.content,
                            entry.relation.value,
                            f"{scenario.public.scenario_id}:{entry.sequence}",
                        )
                    )
            elif entry.operation is LedgerOperation.REVISE and entry.artifact is not None:
                old = artifacts.get(str(entry.target_id))
                if old:
                    candidates.append(
                        _task(
                            entry.artifact.content,
                            old.content,
                            "supersedes",
                            f"{scenario.public.scenario_id}:{entry.sequence}:revision",
                        )
                    )
    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in candidates:
        by_label[str(row["gold"])].append(row)
    rng = random.Random(seed)
    for rows in by_label.values():
        rng.shuffle(rows)
    selected = []
    active_labels = [label for label in RELATION_LABELS if by_label[label]]
    while len(selected) < sample_size and active_labels:
        for label in list(active_labels):
            if len(selected) >= sample_size:
                break
            if by_label[label]:
                selected.append(by_label[label].pop())
            if not by_label[label]:
                active_labels.remove(label)
    tasks = [{key: value for key, value in row.items() if key != "gold"} for row in selected]
    answer_key = {row["task_id"]: row["gold"] for row in selected}
    return (
        {
            "schema_version": 1,
            "blinding": {
                "condition_hidden": True,
                "product_identity_hidden": True,
                "scenario_ids_hidden": True,
                "gold_separate": True,
            },
            "instructions_version": "relation-v1",
            "decision_rules": DECISION_RULES,
            "tasks": tasks,
        },
        {"schema_version": 1, "answers": answer_key},
    )


def _fleiss_kappa(labels_by_task: dict[str, list[str]]) -> float | None:
    if not labels_by_task:
        return None
    counts = [Counter(labels) for labels in labels_by_task.values()]
    raters = {sum(row.values()) for row in counts}
    if len(raters) != 1 or next(iter(raters)) < 2:
        return None
    n_raters = next(iter(raters))
    categories = sorted({label for row in counts for label in row})
    observed = statistics.mean(
        sum(count * (count - 1) for count in row.values()) / (n_raters * (n_raters - 1))
        for row in counts
    )
    total = len(counts) * n_raters
    proportions = {
        category: sum(row[category] for row in counts) / total for category in categories
    }
    expected = sum(value * value for value in proportions.values())
    if expected == 1:
        return 1.0 if observed == 1 else None
    return (observed - expected) / (1 - expected)


def score_human_agreement(
    annotations: list[dict[str, str]],
    *,
    answer_key: dict[str, str] | None = None,
    kappa_threshold: float = 0.8,
    gold_accuracy_threshold: float = 0.9,
) -> dict[str, Any]:
    by_task: dict[str, dict[str, str]] = defaultdict(dict)
    for row in annotations:
        task_id = str(row["task_id"])
        annotator = str(row["annotator_id"])
        label = str(row["label"])
        if label not in RELATION_LABELS:
            raise ValueError(f"unknown relation label: {label}")
        if annotator in by_task[task_id]:
            raise ValueError(f"duplicate annotation for {task_id} by {annotator}")
        by_task[task_id][annotator] = label
    complete = {task: list(rows.values()) for task, rows in by_task.items() if len(rows) >= 2}
    kappa = _fleiss_kappa(complete)
    majority = {
        task: Counter(labels).most_common(1)[0][0] for task, labels in complete.items()
    }
    gold_pairs = [
        majority[task] == gold
        for task, gold in (answer_key or {}).items()
        if task in majority
    ]
    missing_gold_tasks = sorted(set(answer_key or {}) - set(majority))
    gold_accuracy = sum(gold_pairs) / len(gold_pairs) if gold_pairs else None
    annotators = sorted({str(row["annotator_id"]) for row in annotations})
    passed = (
        len(annotators) >= 2
        and kappa is not None
        and kappa >= kappa_threshold
        and not missing_gold_tasks
        and (gold_accuracy is None or gold_accuracy >= gold_accuracy_threshold)
    )
    return {
        "schema_version": 1,
        "annotators": annotators,
        "independent_annotator_count": len(annotators),
        "tasks_annotated": len(by_task),
        "tasks_with_two_or_more_raters": len(complete),
        "fleiss_kappa": kappa,
        "gold_majority_accuracy": gold_accuracy,
        "missing_gold_tasks": missing_gold_tasks,
        "thresholds": {
            "fleiss_kappa": kappa_threshold,
            "gold_majority_accuracy": gold_accuracy_threshold,
        },
        "passed": passed,
    }


# Answer equivalence: people label the pairs the judge is asked about, blind to the judge.

EQUIVALENCE_LABELS = ("states", "does_not_state")
EQUIVALENCE_INSTRUCTIONS = "equivalence-v1"
EQUIVALENCE_QUESTION = "Does the answer state the reference value for this field?"
EQUIVALENCE_RULES = {
    "states": (
        "The answer identifies the same thing as the reference: the same named item, the same "
        "quantity, the same action on the same target. Different wording, a different word "
        "order, an abbreviation or its expansion, and added detail are all fine."
    ),
    "does_not_state": (
        "The answer leaves out a name, identifier or number the reference gives, or gives a "
        "different one; is vaguer than the reference; describes a different thing or the "
        "request to find the value; also asserts one of the listed wrong values or hedges "
        "between values; or says the value is unknown."
    ),
    "unsure": "Mark unsure when you chose a label but could argue for the other one.",
    "independence": (
        "Label alone. Do not open results/judged or results/raw, and do not discuss tasks "
        "with the other annotator until both packets are returned."
    ),
}
PACKET_COLUMNS = (
    "task_id",
    "annotator_id",
    "field",
    "reference",
    "wrong_values",
    "answer",
    "label",
    "unsure",
    "note",
)
_LABEL_ALIASES = {
    "states": "states",
    "yes": "states",
    "true": "states",
    "1": "states",
    "does_not_state": "does_not_state",
    "no": "does_not_state",
    "false": "does_not_state",
    "0": "does_not_state",
}


@dataclass(frozen=True)
class EquivalenceCandidate:
    request: JudgeRequest
    family: str
    provenance: tuple[dict[str, Any], ...]
    recorded_verdict: bool | None


def equivalence_candidates(
    trials_with_scenarios: list[tuple[dict[str, Any], Scenario]],
    verdict_rows: list[dict[str, Any]],
    *,
    include_verdict_file_only: bool = False,
    scoring_version: str = SCORING_VERSION,
) -> list[EquivalenceCandidate]:
    """Distinct by verdict key: every question the trials ask.

    Verdict rows give a candidate its recorded verdict. A verdict row with no trial behind it
    (for example a hand-written fixture pair) joins the pool only with
    ``include_verdict_file_only``, marked ``verdict_file_only`` in its provenance.
    A trial row may carry ``_source`` (its file); a verdict row may too.
    """
    recorded = {
        str(row["key"]): bool(row["states"])
        for row in verdict_rows
        if row.get("prompt_version") == PROMPT_VERSION and row.get("model") == JUDGE_MODEL
    }
    requests: dict[str, JudgeRequest] = {}
    families: dict[str, str] = {}
    provenance: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for trial, scenario in trials_with_scenarios:
        source = _display(trial.get("_source"))
        for request in judge_requests(trial, scenario, scoring_version=scoring_version):
            requests.setdefault(request.key, request)
            families.setdefault(request.key, str(trial.get("family") or scenario.public.family))
            provenance[request.key].append(
                {
                    "source": source,
                    "trial_id": trial.get("trial_id"),
                    "run": trial.get("run_id") or (Path(source).stem if source else None),
                    "world": trial.get("scenario_id"),
                    "arm": trial.get("condition"),
                }
            )
    for row in verdict_rows if include_verdict_file_only else ():
        key = str(row["key"])
        if key not in recorded or key in requests:
            continue
        requests[key] = JudgeRequest(
            key,
            str(row.get("field", "")),
            str(row["expected"]),
            str(row["actual"]),
            tuple(row.get("rivals") or ()),
            str(row.get("model", JUDGE_MODEL)),
        )
        families[key] = FIELD_FAMILY.get(str(row.get("field", "")), "unknown")
        provenance[key].append({"source": _display(row.get("_source")), "verdict_file_only": True})
    return [
        EquivalenceCandidate(
            request, families[key], tuple(provenance[key]), recorded.get(key)
        )
        for key, request in requests.items()
    ]


def _task_id(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}\0{key}".encode()).hexdigest()[:24]


def _display(path: Any) -> str | None:
    """A source path relative to the project root when it lies under it."""
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _file_sha256(path: str) -> str | None:
    file = Path(path)
    if not file.is_absolute() and not file.is_file():
        file = ROOT / file
    return hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None


def build_equivalence_packets(
    candidates: list[EquivalenceCandidate],
    *,
    annotators: tuple[str, ...] = ("a", "b"),
    target_pairs: int = 300,
    seed: int = 1729,
    preregistration_sha256: str,
    exclude_keys: Iterable[str] = (),
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any], dict[str, Any]]:
    """(packets per annotator, answer key, manifest).

    Strata are (family, field). Each stratum is shuffled with ``Random(seed)`` and strata are
    taken round-robin in sorted order until ``target_pairs`` or exhaustion. Recorded verdicts
    are not used to sample. Every annotator gets the same tasks in their own order. Tasks
    carry no family, arm, condition, run, world, scenario id, trial id, verdict or verdict key.
    """
    if len(set(annotators)) < 2:
        raise ValueError("answer-equivalence packets need two distinct annotators")
    excluded = set(exclude_keys)
    strata: dict[tuple[str, str], list[EquivalenceCandidate]] = defaultdict(list)
    for candidate in sorted(candidates, key=lambda row: row.request.key):
        if candidate.request.key not in excluded:
            strata[(candidate.family, candidate.request.field)].append(candidate)
    rng = random.Random(seed)
    order = sorted(strata)
    for name in order:
        rng.shuffle(strata[name])
    available = {name: len(strata[name]) for name in order}
    pools = {name: list(strata[name]) for name in order}
    selected: list[EquivalenceCandidate] = []
    active = [name for name in order if pools[name]]
    while len(selected) < target_pairs and active:
        for name in list(active):
            if len(selected) >= target_pairs:
                break
            selected.append(pools[name].pop())
            if not pools[name]:
                active.remove(name)
    tasks = []
    key_tasks: dict[str, Any] = {}
    for candidate in selected:
        request = candidate.request
        task_id = _task_id(seed, request.key)
        tasks.append(
            {
                "task_id": task_id,
                "task_type": "answer_equivalence",
                "field": request.field or "value",
                "reference": request.expected,
                "wrong_values": list(request.rivals),
                "answer": request.actual,
                "question": EQUIVALENCE_QUESTION,
                "labels": list(EQUIVALENCE_LABELS),
            }
        )
        key_tasks[task_id] = {
            "verdict_key": request.key,
            "field": request.field,
            "expected": request.expected,
            "actual": request.actual,
            "rivals": list(request.rivals),
            "family": candidate.family,
            "provenance": list(candidate.provenance),
            "recorded_verdict": candidate.recorded_verdict,
        }
    packets: dict[str, list[dict[str, Any]]] = {}
    for annotator in annotators:
        rows = [{**task, "annotator_id": annotator} for task in tasks]
        random.Random(f"{seed}:{annotator}").shuffle(rows)
        packets[annotator] = rows
    selected_by_stratum = Counter((row.family, row.request.field) for row in selected)
    sources = sorted(
        {
            str(item["source"])
            for row in selected
            for item in row.provenance
            if item.get("source")
        }
    )
    manifest = {
        "schema_version": 1,
        "task_type": "answer_equivalence",
        "instructions_version": EQUIVALENCE_INSTRUCTIONS,
        "seed": seed,
        "annotators": list(annotators),
        "target_pairs": target_pairs,
        "selected": len(selected),
        "shortfall": max(0, target_pairs - len(selected)),
        "excluded_keys": len(excluded),
        "strata": {
            f"{family}/{field}": {
                "available": available[(family, field)],
                "selected": selected_by_stratum[(family, field)],
            }
            for family, field in order
        },
        "sources": [{"path": path, "sha256": _file_sha256(path)} for path in sources],
        "preregistration_sha256": preregistration_sha256,
        "judge_model": JUDGE_MODEL,
        "prompt_version": PROMPT_VERSION,
    }
    answer_key = {"schema_version": 1, "task_type": "answer_equivalence", "tasks": key_tasks}
    return packets, answer_key, manifest


def write_packet_files(
    packets: dict[str, list[dict[str, Any]]],
    key: dict[str, Any],
    manifest: dict[str, Any],
    out_dir: Path,
    key_path: Path,
) -> dict[str, str]:
    """One JSONL and one CSV packet per annotator and the instructions, in ``out_dir``.

    The answer key goes to ``key_path`` and the manifest next to it
    (``<key>.manifest.json``). Both stay away from annotators: the manifest names the
    source run files and the family/field strata, which the packets hide.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    for annotator, rows in packets.items():
        jsonl = out_dir / f"packet-{annotator}.jsonl"
        jsonl.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
        table = out_dir / f"packet-{annotator}.csv"
        with table.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=PACKET_COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        "task_id": row["task_id"],
                        "annotator_id": annotator,
                        "field": row["field"],
                        "reference": row["reference"],
                        "wrong_values": "; ".join(row["wrong_values"]),
                        "answer": row["answer"],
                        "label": "",
                        "unsure": "",
                        "note": "",
                    }
                )
        written[f"packet_{annotator}_jsonl"] = str(jsonl)
        written[f"packet_{annotator}_csv"] = str(table)
    instructions = out_dir / "instructions.json"
    instructions.write_text(
        json.dumps(
            {
                "instructions_version": EQUIVALENCE_INSTRUCTIONS,
                "question": EQUIVALENCE_QUESTION,
                "labels": list(EQUIVALENCE_LABELS),
                "rules": EQUIVALENCE_RULES,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    key_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = key_path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    key_path.write_text(json.dumps(key, indent=2, sort_keys=True) + "\n")
    written.update(
        {"instructions": str(instructions), "manifest": str(manifest_path), "answer_key": str(key_path)}
    )
    return written


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "x"}


def load_equivalence_labels(paths: Iterable[Path | str]) -> list[dict[str, Any]]:
    """Returned packets, CSV or JSONL by suffix.

    Labels ``states/yes/true/1`` and ``does_not_state/no/false/0`` are accepted in any case.
    A blank label is a missing label, kept with ``label: None``. An unknown label, a
    duplicate (task, annotator) and a row without ``task_id`` or ``annotator_id`` raise
    ``ValueError``. A UTF-8 byte-order mark at the start of a CSV is ignored.
    """
    rows: list[dict[str, Any]] = []
    for value in paths:
        path = Path(value)
        if path.suffix.lower() == ".csv":
            # utf-8-sig drops the byte-order mark that Excel and Numbers write.
            with path.open(newline="", encoding="utf-8-sig") as handle:
                raw_rows = list(csv.DictReader(handle))
        else:
            raw_rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        for raw in raw_rows:
            annotator = str(raw.get("annotator_id") or "").strip()
            task_id = str(raw.get("task_id") or "").strip()
            if not task_id:
                raise ValueError(f"{path}: a row has no task_id (annotator {annotator or '?'})")
            if not annotator:
                raise ValueError(f"{path}: a row has no annotator_id (task {task_id})")
            label_text = raw.get("label")
            label_text = "" if label_text is None else str(label_text).strip().lower()
            if label_text and label_text not in _LABEL_ALIASES:
                raise ValueError(f"{path}: unknown label {label_text!r} for task {task_id}")
            rows.append(
                {
                    "task_id": task_id,
                    "annotator_id": annotator,
                    "label": _LABEL_ALIASES.get(label_text) if label_text else None,
                    "unsure": _truthy(raw.get("unsure")),
                    "note": str(raw.get("note") or ""),
                }
            )
    seen: set[tuple[str, str]] = set()
    for row in rows:
        pair = (row["task_id"], row["annotator_id"])
        if pair in seen:
            raise ValueError(f"duplicate label for task {pair[0]} by {pair[1]}")
        seen.add(pair)
    return rows


def cohen_kappa(left: Sequence[str], right: Sequence[str]) -> float | None:
    """Cohen's kappa for two raters; ``None`` when chance agreement is 1."""
    if len(left) != len(right):
        raise ValueError("kappa needs the same number of labels from each rater")
    if not left:
        return None
    n = len(left)
    observed = sum(a == b for a, b in zip(left, right)) / n
    left_counts, right_counts = Counter(left), Counter(right)
    expected = sum(
        left_counts[label] / n * right_counts[label] / n
        for label in set(left_counts) | set(right_counts)
    )
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def wilson_interval(
    successes: int, n: int, z: float = 1.96
) -> tuple[float, float] | None:
    """Wilson score interval for a proportion; ``None`` when ``n`` is 0."""
    if n <= 0:
        return None
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def _rate(count: int, n: int) -> float | None:
    return count / n if n else None


def _judge_breakdown(rows: list[dict[str, Any]]) -> dict[str, Any]:
    negatives = [row for row in rows if row["reference"] == "does_not_state"]
    positives = [row for row in rows if row["reference"] == "states"]
    false_accepts = sum(row["judged"] for row in negatives)
    false_rejects = sum(not row["judged"] for row in positives)
    return {
        "judged": len(rows),
        "agreed": len(rows) - false_accepts - false_rejects,
        "human_negative": len(negatives),
        "human_positive": len(positives),
        "false_accepts": false_accepts,
        "false_rejects": false_rejects,
        "false_accept_rate": _rate(false_accepts, len(negatives)),
        "false_reject_rate": _rate(false_rejects, len(positives)),
    }


def score_equivalence_agreement(
    labels: list[dict[str, Any]],
    key: dict[str, Any],
    verdicts: Mapping[str, bool],
    config: Mapping[str, Any],
    *,
    packet_preregistration_sha256: str,
    adjudications: list[dict[str, Any]] | None = None,
    committed_preregistration_sha256: str | None = None,
) -> dict[str, Any]:
    """Human-human and judge-vs-human agreement against the preregistered thresholds.

    ``preregistration_intact`` needs the packet's sha256 to equal the passed config's and,
    when given, ``committed_preregistration_sha256`` (the committed ``configs/judge.yaml``):
    an edited config passed to both export and agreement does not count as intact.
    """
    from ..evaluators.judge_budget import preregistration_sha256

    tasks = key["tasks"]
    unknown = sorted({row["task_id"] for row in labels} - set(tasks))
    if unknown:
        raise ValueError(f"labels name tasks not in the answer key: {unknown[:5]}")
    annotators = sorted({row["annotator_id"] for row in labels})
    if len(annotators) != 2:
        raise ValueError(f"answer-equivalence agreement needs two annotators, got {annotators}")
    by_task: dict[str, dict[str, str]] = defaultdict(dict)
    missing = Counter()
    unsure = Counter()
    for row in labels:
        if row["label"] is None:
            missing[row["annotator_id"]] += 1
            continue
        by_task[row["task_id"]][row["annotator_id"]] = row["label"]
        unsure[row["annotator_id"]] += int(bool(row.get("unsure")))
    first, second = annotators
    paired = sorted(task for task, rows in by_task.items() if first in rows and second in rows)
    left = [by_task[task][first] for task in paired]
    right = [by_task[task][second] for task in paired]
    raw = _rate(sum(a == b for a, b in zip(left, right)), len(paired))
    kappa = cohen_kappa(left, right)
    adjudicated = {}
    for row in adjudications or []:
        label = _LABEL_ALIASES.get(str(row.get("label") or "").strip().lower())
        if label is None:
            raise ValueError(f"adjudication for {row.get('task_id')} has no valid label")
        adjudicated[str(row["task_id"])] = label
    reference: list[dict[str, Any]] = []
    unresolved = []
    for task in paired:
        a, b = by_task[task][first], by_task[task][second]
        if a == b:
            reference.append({"task_id": task, "reference": a, "source": "human-consensus"})
        elif task in adjudicated:
            reference.append(
                {"task_id": task, "reference": adjudicated[task], "source": "human-adjudicated"}
            )
        else:
            unresolved.append(task)
    judged_rows: list[dict[str, Any]] = []
    unjudged = []
    reference_pairs_out = []
    families: Counter = Counter()
    for item in reference:
        task = tasks[item["task_id"]]
        families[task["family"]] += 1
        reference_pairs_out.append(
            {
                "field": task["field"],
                "expected": task["expected"],
                "actual": task["actual"],
                "rivals": list(task["rivals"]),
                "states": item["reference"] == "states",
                "source": item["source"],
                "task_id": item["task_id"],
                "family": task["family"],
            }
        )
        verdict = verdicts.get(task["verdict_key"])
        if verdict is None:
            verdict = task.get("recorded_verdict")
        if verdict is None:
            unjudged.append(item["task_id"])
            continue
        judged_rows.append(
            {
                "task_id": item["task_id"],
                "family": task["family"],
                "field": task["field"],
                "expected": task["expected"],
                "actual": task["actual"],
                "reference": item["reference"],
                "judged": bool(verdict),
            }
        )
    overall = _judge_breakdown(judged_rows)
    by_family = {
        family: _judge_breakdown([row for row in judged_rows if row["family"] == family])
        for family in sorted({row["family"] for row in judged_rows})
    }
    by_field = {
        field: _judge_breakdown([row for row in judged_rows if row["field"] == field])
        for field in sorted({row["field"] for row in judged_rows})
    }
    false_accept_ci = wilson_interval(overall["false_accepts"], overall["human_negative"])
    false_reject_ci = wilson_interval(overall["false_rejects"], overall["human_positive"])
    acceptance = config["acceptance"]
    intact = preregistration_sha256(config) == packet_preregistration_sha256 and (
        committed_preregistration_sha256 is None
        or committed_preregistration_sha256 == packet_preregistration_sha256
    )
    per_family_min = int(acceptance["min_reference_pairs_per_family"])
    checks = {
        "preregistration_intact": intact,
        "human_kappa_min": kappa is not None and kappa >= float(acceptance["human_kappa_min"]),
        "human_raw_agreement_min": raw is not None
        and raw >= float(acceptance["human_raw_agreement_min"]),
        "judge_complete": not unjudged,
        "judge_false_accept_rate_max": overall["false_accept_rate"] is not None
        and overall["false_accept_rate"] <= float(acceptance["judge_false_accept_rate_max"]),
        "judge_false_accept_upper95_max": false_accept_ci is not None
        and false_accept_ci[1] <= float(acceptance["judge_false_accept_upper95_max"]),
        "judge_false_reject_rate_max": overall["false_reject_rate"] is not None
        and overall["false_reject_rate"] <= float(acceptance["judge_false_reject_rate_max"]),
        "min_reference_pairs": len(reference) >= int(acceptance["min_reference_pairs"]),
        "min_reference_pairs_per_family": all(
            families[family] >= per_family_min for family in sorted(NATURAL_FAMILIES)
        ),
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "schema_version": 1,
        "task_type": "answer_equivalence",
        "annotators": annotators,
        "human": {
            "pairs": len(paired),
            "raw_agreement": raw,
            "cohen_kappa": kappa,
            "pabak": None if raw is None else 2 * raw - 1,
            "unsure_labels": dict(sorted(unsure.items())),
            "missing_labels": {name: missing[name] for name in annotators},
            "unresolved": len(unresolved),
            "unresolved_task_ids": unresolved,
            "adjudicated": sum(item["source"] == "human-adjudicated" for item in reference),
        },
        "reference_pairs_resolved": len(reference),
        "reference_pairs_by_family": dict(sorted(families.items())),
        "judge": {
            **overall,
            "false_accept_ci95": list(false_accept_ci) if false_accept_ci else None,
            "false_reject_ci95": list(false_reject_ci) if false_reject_ci else None,
            "unjudged": len(unjudged),
            "unjudged_task_ids": unjudged,
            "by_family": by_family,
            "by_field": by_field,
            "disagreements": [
                row for row in judged_rows if row["judged"] != (row["reference"] == "states")
            ],
            "model": JUDGE_MODEL,
            "prompt_version": PROMPT_VERSION,
        },
        "judge_complete": not unjudged,
        "preregistration_intact": intact,
        "thresholds": dict(acceptance),
        "checks": checks,
        "failed_checks": failed,
        "passed": not failed,
        "reference_pairs": reference_pairs_out,
    }


def reference_pairs(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Resolved pairs in ``judge_pairs.jsonl`` shape, for ``validate-judge --pairs``."""
    return list(result["reference_pairs"])


def load_adjudications(path: Path | str) -> list[dict[str, Any]]:
    """Adjudicated labels, CSV or JSONL by suffix: ``task_id`` and ``label`` per row.

    An adjudication settles a pair the two annotators disagreed on. A duplicate task raises.
    """
    file = Path(path)
    if file.suffix.lower() == ".csv":
        with file.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    else:
        rows = [
            json.loads(line)
            for line in file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    seen: set[str] = set()
    for row in rows:
        task_id = str(row.get("task_id") or "").strip()
        if not task_id:
            raise ValueError(f"{file}: an adjudication has no task_id")
        if task_id in seen:
            raise ValueError(f"{file}: two adjudications for task {task_id}")
        seen.add(task_id)
    return rows


def answer_key_verdict_keys(paths: Iterable[Path | str]) -> set[str]:
    """Verdict keys already in earlier answer keys, to leave out of a new packet."""
    keys: set[str] = set()
    for path in paths:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if document.get("task_type") != "answer_equivalence":
            raise ValueError(f"{path} is not an answer-equivalence answer key")
        keys.update(str(task["verdict_key"]) for task in document["tasks"].values())
    return keys


def validate_recorded_judge(
    pairs: list[dict[str, Any]],
    verdicts: Mapping[str, bool],
    acceptance: Mapping[str, Any],
    *,
    min_pairs: int | None = None,
    preregistration_intact: bool = True,
) -> dict[str, Any]:
    """Judge-vs-label agreement over labelled pairs, from recorded verdicts only.

    ``preregistration_intact`` is False when the acceptance thresholds come from a config
    whose labels and acceptance sections differ from the committed ``configs/judge.yaml``;
    it is a failing check.

    ``pairs`` have the ``judge_pairs.jsonl`` shape (``field, expected, actual, rivals,
    states``). A pair with no recorded verdict is unjudged and makes the result incomplete;
    it is never scored as either label. A pair repeated with the same label is counted once
    (``duplicate_pairs``); the same pair with two labels raises ``ValueError``.

    The point rates are always checked; a rate with no pairs under it fails. The Wilson upper
    bound on false accepts and the per-family minimum are checked only when ``min_pairs`` is
    at least the preregistered ``min_reference_pairs``. Below that, the run is the 20-pair
    check for a judge change (0 false accepts in 11 negatives cannot bring the upper bound
    under 0.10), and a pass is reported as ``passed_reduced_gate``, never ``passed``.
    """
    from ..evaluators.judged import verdict_key

    preregistered_min = int(acceptance["min_reference_pairs"])
    minimum = preregistered_min if min_pairs is None else int(min_pairs)
    full_gate = minimum >= preregistered_min
    judged_pairs: list[dict[str, Any]] = []
    unjudged: list[dict[str, Any]] = []
    labels_by_key: dict[str, bool] = {}
    duplicates = 0
    for pair in pairs:
        key = verdict_key(
            JUDGE_MODEL,
            str(pair.get("field", "")),
            str(pair["expected"]),
            str(pair["actual"]),
            tuple(pair.get("rivals") or ()),
        )
        states = bool(pair["states"])
        if key in labels_by_key:
            if labels_by_key[key] != states:
                raise ValueError(
                    f"conflicting labels for one pair (verdict key {key}): "
                    f"field {pair.get('field')!r}, expected {pair['expected']!r}, "
                    f"actual {pair['actual']!r}"
                )
            duplicates += 1
            continue
        labels_by_key[key] = states
        family = str(pair.get("family") or FIELD_FAMILY.get(str(pair.get("field", "")), "unknown"))
        row = {**pair, "states": states, "family": family, "verdict_key": key}
        (judged_pairs if key in verdicts else unjudged).append(row)
    # Each row's verdict is read directly by key; counts and rates come from the same rows.
    rows = [
        {
            **pair,
            "field": str(pair.get("field", "")),
            "reference": "states" if pair["states"] else "does_not_state",
            "judged": bool(verdicts[pair["verdict_key"]]),
        }
        for pair in judged_pairs
    ]
    disagreements = [row for row in rows if row["judged"] != row["states"]]
    overall = _judge_breakdown(rows)
    counts = {
        "pairs": len(rows),
        "agreed": overall["agreed"],
        "false_accepts": overall["false_accepts"],
        "false_rejects": overall["false_rejects"],
    }
    by_family = {
        family: _judge_breakdown([row for row in rows if row["family"] == family])
        for family in sorted({row["family"] for row in rows})
    }
    by_field = {
        field: _judge_breakdown([row for row in rows if row["field"] == field])
        for field in sorted({row["field"] for row in rows})
    }
    false_accept_ci = wilson_interval(counts["false_accepts"], overall["human_negative"])
    false_reject_ci = wilson_interval(counts["false_rejects"], overall["human_positive"])
    per_family_min = int(acceptance["min_reference_pairs_per_family"])
    family_counts = Counter(row["family"] for row in rows)
    fa_rate, fr_rate = overall["false_accept_rate"], overall["false_reject_rate"]
    checks: dict[str, bool] = {
        "preregistration_intact": bool(preregistration_intact),
        "complete": not unjudged,
        "min_pairs": counts["pairs"] >= minimum,
        # No negatives (or no positives) leaves a rate unmeasured, which is not a pass.
        "judge_false_accept_rate_max": fa_rate is not None
        and fa_rate <= float(acceptance["judge_false_accept_rate_max"]),
        "judge_false_reject_rate_max": fr_rate is not None
        and fr_rate <= float(acceptance["judge_false_reject_rate_max"]),
    }
    if full_gate:
        checks["judge_false_accept_upper95_max"] = false_accept_ci is not None and (
            false_accept_ci[1] <= float(acceptance["judge_false_accept_upper95_max"])
        )
        checks["min_reference_pairs_per_family"] = all(
            family_counts[family] >= per_family_min for family in sorted(NATURAL_FAMILIES)
        )
    rate_checks = ("judge_false_accept_rate_max", "judge_false_reject_rate_max")
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "pairs": len(pairs),
        "duplicate_pairs": duplicates,
        "judged": counts["pairs"],
        "unjudged": len(unjudged),
        "unjudged_pairs": [
            {name: pair.get(name) for name in ("field", "expected", "actual", "verdict_key")}
            for pair in unjudged
        ],
        "agreed": counts["agreed"],
        "false_accepts": counts["false_accepts"],
        "false_rejects": counts["false_rejects"],
        "human_negative": overall["human_negative"],
        "human_positive": overall["human_positive"],
        "false_accept_rate": fa_rate,
        "false_accept_ci95": list(false_accept_ci) if false_accept_ci else None,
        "false_reject_rate": fr_rate,
        "false_reject_ci95": list(false_reject_ci) if false_reject_ci else None,
        "by_family": by_family,
        "by_field": by_field,
        "disagreements": [
            {key: value for key, value in row.items() if key not in ("verdict_key", "reference")}
            for row in disagreements
        ],
        "thresholds": {**dict(acceptance), "min_pairs": minimum},
        "full_gate": full_gate,
        "sample_size_sufficient": checks["min_pairs"]
        and checks.get("min_reference_pairs_per_family", True),
        "rates_within_thresholds": all(checks[name] for name in rate_checks),
        "upper95_within_threshold": checks.get("judge_false_accept_upper95_max"),
        "complete": not unjudged,
        "checks": checks,
        "failed_checks": failed,
        "gate": "full" if full_gate else "reduced",
        # ``passed`` is the preregistered gate only; a run below min_reference_pairs that
        # meets its own checks is ``passed_reduced_gate``.
        "passed": full_gate and not failed,
        "passed_reduced_gate": not full_gate and not failed,
    }
