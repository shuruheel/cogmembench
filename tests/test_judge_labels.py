"""Human labels for answer equivalence: blinded packets, label import, agreement checks.

Offline: committed trials, recorded verdicts and constructed labels. No provider is built.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.evaluators.freeze import RUNS, VERDICTS, WORLDS
from cogmembench.evaluators.judge_budget import (
    JUDGE_CONFIG,
    load_judge_config,
    preregistration_sha256,
)
from cogmembench.evaluators.judge_ledger import (
    JudgeRequest,
    load_scenarios,
    load_trials,
    match_scenarios,
)
from cogmembench.validation.human_agreement import (
    PACKET_COLUMNS,
    EquivalenceCandidate,
    build_equivalence_packets,
    cohen_kappa,
    equivalence_candidates,
    load_adjudications,
    load_equivalence_labels,
    score_equivalence_agreement,
    wilson_interval,
)

NICKNAME_WORLDS = WORLDS.parent / "natural-bank-20261112-nickname"
HIDDEN = {
    "family",
    "arm",
    "condition",
    "run",
    "run_id",
    "world",
    "scenario_id",
    "trial_id",
    "states",
    "recorded_verdict",
    "verdict_key",
    "key",
    "provenance",
}
FAMILIES = ("bitemporal_belief_revision", "decision_lineage", "recursive_investigation")


def _verdict_rows() -> list[dict]:
    return [
        {**json.loads(line), "_source": str(VERDICTS)}
        for line in VERDICTS.read_text().splitlines()
        if line.strip()
    ]


@pytest.fixture(scope="module")
def committed_candidates() -> list[EquivalenceCandidate]:
    trials = load_trials([RUNS], with_source=True)
    pairs = match_scenarios(trials, load_scenarios([WORLDS, NICKNAME_WORLDS]))
    # The committed verdict record was made under natural-v2 (docs/SCORING.md, "natural-v3").
    return equivalence_candidates(pairs, _verdict_rows(), scoring_version="natural-v2")


@pytest.fixture(scope="module")
def config() -> dict:
    return load_judge_config()


def _candidate(n: int, family: str, field: str, verdict: bool | None = None):
    request = JudgeRequest(f"key-{family}-{field}-{n}", field, f"ref {n}", f"ans {n}", ("rival",))
    return EquivalenceCandidate(request, family, ({"trial_id": f"t{n}", "arm": "x"},), verdict)


def test_committed_trials_give_59_candidates(committed_candidates) -> None:
    # Only pairs a trial asks; verdict-file rows give them their recorded verdicts.
    assert len(committed_candidates) == 59
    assert all(any("trial_id" in p for p in c.provenance) for c in committed_candidates)
    assert all(c.family in FAMILIES for c in committed_candidates)
    assert Counter(c.recorded_verdict for c in committed_candidates) == {False: 44, True: 15}
    sources = {p["source"] for c in committed_candidates for p in c.provenance}
    assert all(not str(source).startswith("/") for source in sources)


def test_verdict_file_only_pairs_join_only_on_request() -> None:
    # 13 verdict rows have no trial behind them; 7 are hand-written fixture pairs.
    trials = load_trials([RUNS], with_source=True)
    pairs = match_scenarios(trials, load_scenarios([WORLDS, NICKNAME_WORLDS]))
    widened = equivalence_candidates(
        pairs, _verdict_rows(), include_verdict_file_only=True, scoring_version="natural-v2"
    )
    assert len(widened) == 72
    extra = [c for c in widened if not any("trial_id" in p for p in c.provenance)]
    assert len(extra) == 13
    assert all(p.get("verdict_file_only") for c in extra for p in c.provenance)


def test_packets_hide_verdict_arm_and_world(committed_candidates, config, tmp_path) -> None:
    packets, key, manifest = build_equivalence_packets(
        committed_candidates, preregistration_sha256=preregistration_sha256(config)
    )
    assert set(packets) == {"a", "b"}
    for rows in packets.values():
        assert len(rows) == 59
        for row in rows:
            assert not HIDDEN & set(row)
    assert manifest["selected"] == 59 and manifest["shortfall"] == 241
    task = next(iter(key["tasks"].values()))
    assert {"verdict_key", "family", "provenance", "recorded_verdict"} <= set(task)
    # The task id is not the verdict key.
    assert all(task_id != value["verdict_key"] for task_id, value in key["tasks"].items())

    from cogmembench.validation.human_agreement import write_packet_files

    written = write_packet_files(packets, key, manifest, tmp_path / "out", tmp_path / "key.json")
    with Path(written["packet_a_csv"]).open(newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames) == PACKET_COLUMNS
        assert all(row["label"] == "" and row["annotator_id"] == "a" for row in reader)
    packet_text = Path(written["packet_b_jsonl"]).read_text()
    for value in key["tasks"].values():
        assert value["verdict_key"] not in packet_text
    assert not (tmp_path / "out" / "key.json").exists()
    # The manifest names source runs and strata, so it stays with the key.
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == [
        "instructions.json", "packet-a.csv", "packet-a.jsonl", "packet-b.csv", "packet-b.jsonl",
    ]
    assert written["manifest"] == str(tmp_path / "key.manifest.json")


def test_packets_stratify_by_family_and_field(config) -> None:
    candidates = (
        [_candidate(n, "recursive_investigation", "root_cause") for n in range(20)]
        + [_candidate(n, "decision_lineage", "decision") for n in range(3)]
        + [_candidate(n, "bitemporal_belief_revision", "value") for n in range(9)]
    )
    _, _, manifest = build_equivalence_packets(
        candidates, target_pairs=15, preregistration_sha256="x"
    )
    selected = {name: row["selected"] for name, row in manifest["strata"].items()}
    assert selected == {
        "bitemporal_belief_revision/value": 6,
        "decision_lineage/decision": 3,
        "recursive_investigation/root_cause": 6,
    }
    assert manifest["shortfall"] == 0
    _, _, manifest = build_equivalence_packets(
        candidates, target_pairs=40, preregistration_sha256="x"
    )
    assert manifest["selected"] == 32 and manifest["shortfall"] == 8


def test_sampling_ignores_recorded_verdicts(config) -> None:
    plain = [_candidate(n, "decision_lineage", "decision") for n in range(10)]
    flipped = [_candidate(n, "decision_lineage", "decision", n % 2 == 0) for n in range(10)]
    first = build_equivalence_packets(plain, target_pairs=4, preregistration_sha256="x")[1]
    second = build_equivalence_packets(flipped, target_pairs=4, preregistration_sha256="x")[1]
    assert set(first["tasks"]) == set(second["tasks"])


def test_packets_are_deterministic_and_each_annotator_gets_their_own_order(
    committed_candidates,
) -> None:
    first = build_equivalence_packets(committed_candidates, preregistration_sha256="x")
    again = build_equivalence_packets(list(reversed(committed_candidates)), preregistration_sha256="x")
    assert first == again
    packets = first[0]
    a_ids = [row["task_id"] for row in packets["a"]]
    b_ids = [row["task_id"] for row in packets["b"]]
    assert sorted(a_ids) == sorted(b_ids) and a_ids != b_ids
    other_seed = build_equivalence_packets(committed_candidates, seed=7, preregistration_sha256="x")
    assert set(other_seed[1]["tasks"]).isdisjoint(first[1]["tasks"])


def test_labels_import_from_csv_and_jsonl(tmp_path) -> None:
    table = tmp_path / "a.csv"
    with table.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PACKET_COLUMNS)
        writer.writeheader()
        writer.writerow({"task_id": "t1", "annotator_id": "a", "label": "Yes", "unsure": "x"})
        writer.writerow({"task_id": "t2", "annotator_id": "a", "label": "does_not_state"})
        writer.writerow({"task_id": "t3", "annotator_id": "a", "label": ""})
    lines = tmp_path / "b.jsonl"
    lines.write_text(
        json.dumps({"task_id": "t1", "annotator_id": "b", "label": "states"})
        + "\n"
        + json.dumps({"task_id": "t2", "annotator_id": "b", "label": "0", "note": "vague"})
        + "\n"
    )
    rows = load_equivalence_labels([table, lines])
    assert [(row["task_id"], row["annotator_id"], row["label"]) for row in rows] == [
        ("t1", "a", "states"),
        ("t2", "a", "does_not_state"),
        ("t3", "a", None),
        ("t1", "b", "states"),
        ("t2", "b", "does_not_state"),
    ]
    assert rows[0]["unsure"] is True and rows[1]["unsure"] is False
    assert rows[4]["note"] == "vague"


def test_label_import_rejects_unknown_labels_and_duplicates(tmp_path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"task_id": "t1", "annotator_id": "a", "label": "maybe"}) + "\n")
    with pytest.raises(ValueError, match="unknown label"):
        load_equivalence_labels([bad])
    duplicate = tmp_path / "dup.jsonl"
    row = json.dumps({"task_id": "t1", "annotator_id": "a", "label": "yes"})
    duplicate.write_text(row + "\n" + row + "\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_equivalence_labels([duplicate])
    anonymous = tmp_path / "anon.jsonl"
    anonymous.write_text(json.dumps({"task_id": "t1", "label": "yes"}) + "\n")
    with pytest.raises(ValueError, match="annotator_id"):
        load_equivalence_labels([anonymous])


def test_cohen_kappa_known_values() -> None:
    assert cohen_kappa(["s", "s", "n", "n"], ["s", "n", "n", "n"]) == pytest.approx(0.5)
    assert cohen_kappa(["s", "n", "s", "n"], ["s", "n", "s", "n"]) == pytest.approx(1.0)
    assert cohen_kappa(["s", "s"], ["s", "s"]) is None


def test_wilson_interval_known_values() -> None:
    low, high = wilson_interval(0, 20)
    assert low == pytest.approx(0.0, abs=1e-12) and round(high, 3) == 0.161
    low, high = wilson_interval(5, 10)
    assert round(low, 3) == 0.237 and round(high, 3) == 0.763
    assert wilson_interval(0, 0) is None


def _key(n_pos: int, n_neg: int, family: str = "decision_lineage") -> dict:
    tasks = {}
    for index in range(n_pos + n_neg):
        tasks[f"t{index}"] = {
            "verdict_key": f"k{index}",
            "field": "decision",
            "expected": f"ref {index}",
            "actual": f"ans {index}",
            "rivals": [],
            "family": family,
            "provenance": [],
            "recorded_verdict": None,
            "_truth": "states" if index < n_pos else "does_not_state",
        }
    return {"schema_version": 1, "task_type": "answer_equivalence", "tasks": tasks}


def _labels(key: dict, flip: dict[str, set[str]] | None = None) -> list[dict]:
    flip = flip or {}
    rows = []
    for annotator in ("a", "b"):
        for task_id, task in key["tasks"].items():
            label = task["_truth"]
            if task_id in flip.get(annotator, set()):
                label = "does_not_state" if label == "states" else "states"
            rows.append(
                {"task_id": task_id, "annotator_id": annotator, "label": label, "unsure": False}
            )
    return rows


def test_judge_rates_against_human_reference(config) -> None:
    key = _key(10, 10)
    verdicts = {task["verdict_key"]: task["_truth"] == "states" for task in key["tasks"].values()}
    verdicts["k10"] = True
    verdicts["k11"] = True
    result = score_equivalence_agreement(
        _labels(key),
        key,
        verdicts,
        config,
        packet_preregistration_sha256=preregistration_sha256(config),
    )
    judge = result["judge"]
    assert judge["false_accepts"] == 2 and judge["human_negative"] == 10
    assert judge["false_accept_rate"] == pytest.approx(0.2)
    assert judge["false_reject_rate"] == 0
    assert "judge_false_accept_rate_max" in result["failed_checks"]
    assert "judge_false_reject_rate_max" not in result["failed_checks"]
    assert result["human"]["cohen_kappa"] == pytest.approx(1.0)
    assert result["human"]["raw_agreement"] == 1.0
    assert result["preregistration_intact"] is True and result["passed"] is False
    assert len(judge["disagreements"]) == 2


def test_disagreements_need_adjudication(config) -> None:
    key = _key(4, 4)
    verdicts = {task["verdict_key"]: task["_truth"] == "states" for task in key["tasks"].values()}
    labels = _labels(key, {"b": {"t0", "t5"}})
    common = {
        "packet_preregistration_sha256": preregistration_sha256(config),
    }
    plain = score_equivalence_agreement(labels, key, verdicts, config, **common)
    assert plain["human"]["unresolved"] == 2
    assert plain["reference_pairs_resolved"] == 6
    assert plain["human"]["raw_agreement"] == pytest.approx(0.75)
    adjudicated = score_equivalence_agreement(
        labels,
        key,
        verdicts,
        config,
        adjudications=[{"task_id": "t0", "label": "states"}],
        **common,
    )
    assert adjudicated["human"]["unresolved"] == 1
    assert adjudicated["human"]["adjudicated"] == 1
    sources = Counter(row["source"] for row in adjudicated["reference_pairs"])
    assert sources == {"human-consensus": 6, "human-adjudicated": 1}


def test_changed_thresholds_after_export_fail_the_check(config, tmp_path) -> None:
    exported_hash = preregistration_sha256(config)
    altered = tmp_path / "judge.yaml"
    altered.write_text(
        JUDGE_CONFIG.read_text().replace(
            "judge_false_accept_rate_max: 0.05", "judge_false_accept_rate_max: 0.25"
        )
    )
    changed = load_judge_config(altered)
    key = _key(2, 2)
    verdicts = {task["verdict_key"]: task["_truth"] == "states" for task in key["tasks"].values()}
    result = score_equivalence_agreement(
        _labels(key), key, verdicts, changed, packet_preregistration_sha256=exported_hash
    )
    assert result["preregistration_intact"] is False
    assert "preregistration_intact" in result["failed_checks"]
    assert result["passed"] is False


def test_unjudged_reference_pairs_make_the_judge_check_incomplete(config) -> None:
    key = _key(3, 3)
    verdicts = {
        task["verdict_key"]: task["_truth"] == "states"
        for task_id, task in key["tasks"].items()
        if task_id != "t4"
    }
    result = score_equivalence_agreement(
        _labels(key),
        key,
        verdicts,
        config,
        packet_preregistration_sha256=preregistration_sha256(config),
    )
    assert result["judge"]["unjudged"] == 1
    assert result["judge"]["unjudged_task_ids"] == ["t4"]
    assert result["judge_complete"] is False
    assert "judge_complete" in result["failed_checks"]


def test_unknown_task_ids_raise(config) -> None:
    key = _key(1, 1)
    labels = _labels(key) + [
        {"task_id": "nope", "annotator_id": "a", "label": "states", "unsure": False}
    ]
    with pytest.raises(ValueError, match="not in the answer key"):
        score_equivalence_agreement(labels, key, {}, config, packet_preregistration_sha256="x")


def test_export_and_agreement_commands_round_trip(tmp_path) -> None:
    out, answer_key = tmp_path / "packets", tmp_path / "private" / "key.json"
    worlds = f"{WORLDS},{NICKNAME_WORLDS}"
    code = main(
        [
            "export-cognitive-v2-annotations",
            "--task-type",
            "answer-equivalence",
            "--scenarios",
            worlds,
            "--trials",
            str(RUNS),
            "--verdicts",
            str(VERDICTS),
            "--output",
            str(out),
            "--answer-key",
            str(answer_key),
            "--scoring-version",
            "natural-v2",
        ]
    )
    assert code == 0
    assert not (out / "manifest.json").exists()
    manifest_path = answer_key.with_suffix(".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    assert manifest["selected"] == 59 and manifest["seed"] == 1729
    assert manifest["target_pairs_overridden"] is False
    key = json.loads(answer_key.read_text())
    # Both annotators label every task as the recorded judge did.
    labelled = {}
    for annotator in ("a", "b"):
        with (out / f"packet-{annotator}.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            verdict = key["tasks"][row["task_id"]]["recorded_verdict"]
            row["label"] = "states" if verdict else "does_not_state"
        path = tmp_path / f"labels-{annotator}.csv"
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=PACKET_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        labelled[annotator] = path
    reference = tmp_path / "reference.jsonl"
    report = tmp_path / "agreement.json"
    code = main(
        [
            "agreement-cognitive-v2",
            "--task-type",
            "answer-equivalence",
            "--annotations",
            f"{labelled['a']},{labelled['b']}",
            "--answer-key",
            str(answer_key),
            "--packet-manifest",
            str(manifest_path),
            "--verdicts",
            str(VERDICTS),
            "--write-reference",
            str(reference),
            "--output",
            str(report),
        ]
    )
    result = json.loads(report.read_text())
    # 59 pairs are below the preregistered 200, so the check fails on size alone.
    assert code == 1
    assert result["human"]["cohen_kappa"] == pytest.approx(1.0)
    assert result["judge"]["false_accepts"] == 0 and result["judge"]["false_rejects"] == 0
    assert set(result["failed_checks"]) == {
        "min_reference_pairs",
        "min_reference_pairs_per_family",
    }
    assert len(reference.read_text().splitlines()) == 59


def _export_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "export-cognitive-v2-annotations", "--task-type", "answer-equivalence",
        "--scenarios", f"{WORLDS},{NICKNAME_WORLDS}", "--trials", str(RUNS),
        "--verdicts", str(VERDICTS), "--output", str(tmp_path / "out"),
        "--answer-key", str(tmp_path / "key.json"), "--scoring-version", "natural-v2", *extra,
    ]


def test_export_uses_the_preregistered_seed_and_refuses_another(tmp_path) -> None:
    with pytest.raises(SystemExit, match="labels.seed"):
        main(_export_args(tmp_path, "--seed", "7"))
    with pytest.raises(SystemExit, match="--sample-size"):
        main(_export_args(tmp_path, "--sample-size", "20"))
    assert main(_export_args(tmp_path, "--seed", "1729", "--target-pairs", "10")) == 0
    manifest = json.loads((tmp_path / "key.manifest.json").read_text())
    assert manifest["seed"] == 1729 and manifest["target_pairs_overridden"] is True
    assert manifest["preregistered_target_pairs"] == 300


def test_export_offers_verdict_only_pairs_on_request(tmp_path) -> None:
    assert main(_export_args(tmp_path, "--include-verdict-only-pairs")) == 0
    manifest = json.loads((tmp_path / "key.manifest.json").read_text())
    assert manifest["selected"] == 72 and manifest["verdict_file_only_included"] is True


def test_csv_with_a_byte_order_mark_loads(tmp_path) -> None:
    path = tmp_path / "a.csv"
    path.write_text("task_id,annotator_id,label\nt1,a,states\nt2,a,no\n", encoding="utf-8-sig")
    rows = load_equivalence_labels([path])
    assert [row["task_id"] for row in rows] == ["t1", "t2"]
    adjudications = tmp_path / "adj.csv"
    adjudications.write_text("task_id,label\nt1,states\n", encoding="utf-8-sig")
    assert load_adjudications(adjudications)[0]["task_id"] == "t1"
    blank = tmp_path / "blank.csv"
    blank.write_text("task_id,annotator_id,label\n,a,states\n")
    with pytest.raises(ValueError, match="no task_id"):
        load_equivalence_labels([blank])


def test_agreement_with_an_edited_config_is_not_intact(config) -> None:
    edited = {**config, "labels": {**config["labels"], "target_pairs": 50}}
    sha = preregistration_sha256(edited)
    # Export and agreement both used the edited config, so only the committed one catches it.
    task = {"verdict_key": "k1", "family": FAMILIES[0], "field": "value", "expected": "r",
            "actual": "a", "rivals": [], "recorded_verdict": True}
    key = {"tasks": {"t1": task}}
    labels = [
        {"task_id": "t1", "annotator_id": who, "label": "states", "unsure": False, "note": ""}
        for who in ("a", "b")
    ]
    result = score_equivalence_agreement(
        labels, key, {"k1": True}, edited, packet_preregistration_sha256=sha,
        committed_preregistration_sha256=preregistration_sha256(config),
    )
    assert result["preregistration_intact"] is False
    assert "preregistration_intact" in result["failed_checks"]


def test_agreement_refuses_relation_thresholds_with_answer_equivalence(tmp_path) -> None:
    with pytest.raises(SystemExit, match="preregistered"):
        main(
            [
                "agreement-cognitive-v2",
                "--task-type",
                "answer-equivalence",
                "--annotations",
                str(tmp_path / "a.csv"),
                "--kappa-threshold",
                "0.5",
            ]
        )
