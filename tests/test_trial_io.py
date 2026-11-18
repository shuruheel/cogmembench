from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.freeze import RUNS, VERDICTS, committed_scores
from cogmembench.evaluators.judged import CachedVerdicts
from cogmembench.evaluators.trial_io import (
    HashMismatch,
    committed_worlds,
    describe_inputs,
    index_by_public_hash,
    load_scenarios,
    load_trials,
    match_trials,
    rescore,
    world_set_sha256,
)
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_recursive_investigation,
)
from cogmembench.scenarios.schema import save_jsonl

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
NICKNAME = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112-nickname"


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _trial(trial_id: str, scenario_id: str, digest: str | None = None, **extra) -> dict:
    row = {"trial_id": trial_id, "scenario_id": scenario_id, "condition": "stateless", **extra}
    if digest is not None:
        row["scenario_public_hash"] = digest
    return row


# ── loading ──────────────────────────────────────────────────────────────────


def test_load_trials_skips_manifests_and_recurses_in_sorted_order(tmp_path: Path) -> None:
    _write_jsonl(tmp_path / "b" / "run.jsonl", [_trial("t3", "w")])
    _write_jsonl(
        tmp_path / "a.jsonl",
        [{"kind": "manifest", "run_id": "r"}, _trial("t1", "w"), {"trial_id": "ledger-only"}],
    )
    (tmp_path / "a.jsonl").write_text(
        (tmp_path / "a.jsonl").read_text() + "\n" + json.dumps(_trial("t2", "w")) + "\n"
    )

    assert [row["trial_id"] for row in load_trials([tmp_path])] == ["t1", "t2", "t3"]
    assert [row["trial_id"] for row in load_trials([str(tmp_path / "b" / "run.jsonl")])] == ["t3"]


def test_missing_paths_and_empty_directories_raise(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no such file"):
        load_trials([tmp_path / "absent.jsonl"])
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="no JSONL files"):
        load_trials([tmp_path / "empty"])


def test_describe_inputs_names_each_file_with_its_hash_and_row_count(tmp_path: Path) -> None:
    path = _write_jsonl(tmp_path / "run.jsonl", [_trial("t1", "w"), {"kind": "manifest"}])

    assert describe_inputs([tmp_path]) == [
        {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "rows": 2,
        }
    ]


def test_load_scenarios_reads_files_and_directories() -> None:
    from_dir = load_scenarios([BANK])
    assert len(from_dir) == 9
    first = min(BANK.glob("*.jsonl"))
    assert [s.public_hash() for s in load_scenarios([first])] == [from_dir[0].public_hash()]


def test_index_by_public_hash_keeps_the_first_of_identical_worlds() -> None:
    world = generate_recursive_investigation(42, variants=1)[0]
    twin = generate_recursive_investigation(42, variants=1)[0]

    index = index_by_public_hash([world, twin])
    assert list(index) == [world.public_hash()]
    assert index[world.public_hash()] is world


# ── matching ─────────────────────────────────────────────────────────────────


def test_match_by_hash_and_by_unique_id() -> None:
    bitemporal = generate_bitemporal_belief_revision(42, variants=1)[0]
    recursive = generate_recursive_investigation(42, variants=1)[0]
    rows = [
        _trial("t1", bitemporal.public.scenario_id, bitemporal.public_hash()),
        _trial("t2", recursive.public.scenario_id),
    ]

    pairs = match_trials(rows, [bitemporal, recursive])
    assert [(row["trial_id"], world) for row, world in pairs] == [
        ("t1", bitemporal),
        ("t2", recursive),
    ]


def test_a_row_without_hash_on_a_shared_id_is_unmatched() -> None:
    worlds = load_scenarios([BANK, NICKNAME])
    shared = worlds[0].public.scenario_id
    row = _trial("t1", shared)

    with pytest.raises(ValueError, match="names 2 worlds"):
        match_trials([row], worlds)
    assert match_trials([row], worlds, unmatched="skip") == []


def test_unknown_ids_raise_or_skip() -> None:
    world = generate_recursive_investigation(42, variants=1)[0]
    rows = [_trial("t1", "nowhere"), _trial("t2", world.public.scenario_id, invalid=True)]

    with pytest.raises(ValueError, match="unknown world"):
        match_trials(rows, [world])
    pairs = match_trials(rows, [world], unmatched="skip")
    # Invalid rows come back like any other; callers filter them.
    assert [row["trial_id"] for row, _ in pairs] == ["t2"]


def test_a_known_id_with_another_hash_always_raises() -> None:
    world = generate_recursive_investigation(42, variants=1)[0]
    row = _trial("t1", world.public.scenario_id, "0" * 64)

    for unmatched in ("raise", "skip"):
        with pytest.raises(HashMismatch):
            match_trials([row], [world], unmatched=unmatched)
    assert issubclass(HashMismatch, ValueError)


def test_unmatched_must_be_raise_or_skip() -> None:
    with pytest.raises(ValueError, match="unmatched"):
        match_trials([], [], unmatched="ignore")  # type: ignore[arg-type]


# ── rescoring and world sets ─────────────────────────────────────────────────


def test_rescoring_the_committed_runs_reproduces_the_frozen_scores() -> None:
    judge = CachedVerdicts(VERDICTS)
    pairs = match_trials(load_trials([RUNS]), committed_worlds().values())
    expected = committed_scores("natural-v1")

    assert len(pairs) == len(expected)
    for (trial, scenario), frozen in zip(pairs, expected, strict=True):
        result = rescore(trial, scenario, judge=judge, scoring_version="natural-v1")
        assert result["scoring_version"] == "natural-v1"
        assert round(result["metrics"]["answer_accuracy"], 4) == frozen["answer_accuracy"]
        assert (
            round(result["metrics"]["answer_accuracy_judged"], 4)
            == frozen["answer_accuracy_judged"]
        )
        assert result == evaluate_outcome_v2(trial, scenario, judge, scoring_version="natural-v1")


def test_rescore_rejects_an_unknown_scoring_version() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    with pytest.raises(ValueError, match="unknown scoring version"):
        rescore({"answers": {}, "metrics": {}}, scenario, scoring_version="natural-v0")


def test_world_set_sha256_ignores_order_and_duplicates() -> None:
    expected = hashlib.sha256(b"a\nb").hexdigest()
    assert world_set_sha256(["b", "a", "b"]) == expected
    assert world_set_sha256(iter(["a", "b"])) == expected


def test_committed_worlds_are_keyed_by_hash_because_ids_repeat(tmp_path: Path) -> None:
    worlds = committed_worlds()
    bank = {s.public_hash() for s in load_scenarios([BANK])}
    nickname = {s.public_hash() for s in load_scenarios([NICKNAME])}

    assert bank | nickname <= set(worlds)
    assert all(worlds[digest].public_hash() == digest for digest in worlds)
    ids = [s.public.scenario_id for s in worlds.values()]
    assert len(set(ids)) < len(ids)

    world = generate_recursive_investigation(42, variants=1)[0]
    save_jsonl(tmp_path / "scenarios" / "diagnostic" / "one.jsonl", [world])
    assert list(committed_worlds(tmp_path)) == [world.public_hash()]
