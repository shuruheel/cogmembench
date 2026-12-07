"""Leaderboard rows: building, validation with reasons, the board and its markdown."""

from __future__ import annotations

import copy
import types

import pytest

from cogmembench.evaluators import trial_io
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.reports import leaderboard as lb
from cogmembench.scenarios.split import world_set_sha256

WORLDS = [(f"{i:064x}", fam) for i, fam in enumerate(
    ["bitemporal_belief_revision", "recursive_investigation", "decision_lineage"] * 2, start=1
)]
ADAPTER = "mindgraph-natural"


def _trial(world, condition, backend, det, judged, *, extraction=None, rep=0):
    metrics = {"answer_accuracy": det}
    if judged is not None:
        metrics["answer_accuracy_judged"] = judged
    row = {
        "model": "agent-model-a",
        "ablation": None,
        "retrievals": {"q1": {"budget_tokens": 1200}, "reuse": {"budget_tokens": 300}},
        "trial_id": f"{world[0][:6]}-{condition}-{backend}-{extraction}-{rep}",
        "run_id": "run-a",
        "scenario_id": f"world-{world[0][-4:]}",
        "scenario_public_hash": world[0],
        "family": world[1],
        "condition": condition,
        "backend": backend,
        "valid": True,
        "evaluation": {"metrics": metrics, "scoring_version": "natural-v1"},
    }
    if extraction is not None:
        row["extraction_index"] = extraction
    return row


def _rows(*, extractions=2, trials=2, judged=True, control_worlds=None):
    rows = []
    for world in WORLDS:
        for extraction in range(extractions):
            for rep in range(trials):
                rows.append(_trial(world, "automatic-passive", ADAPTER, 0.5, 0.6 if judged else None,
                                   extraction=extraction, rep=rep))
    for world in control_worlds or WORLDS:
        rows.append(_trial(world, "stateless", "none", 0.0, 0.0))
        rows.append(_trial(world, "transcript-full", "none", 0.9, 0.95))
        rows.append(_trial(world, "automatic-passive", "bm25-content", 0.3, 0.35))
        rows.append(_trial(world, "automatic-passive", "dense-content", 0.32, 0.37))
    return rows


def _headroom(world_set):
    return {
        "kind": "headroom-gate",
        "passed": True,
        "min_worlds": 3,
        "world_set_sha256": world_set,
        "report_sha256": "c" * 64,
        "strata": [{"stratum": "all", "worlds": 6, "passed": True, "evidence": "these worlds"}],
    }


def _row(rows=None, **overrides):
    kwargs = _row_kwargs(rows)
    kwargs.update(overrides)
    # A stored row's headroom field; build_row only accepts a gate report, so attach it after.
    headroom = kwargs.pop("headroom")
    if headroom is not None and lb.is_gate_report(headroom):
        kwargs["headroom"] = headroom
        return lb.build_row(**kwargs)
    row = lb.build_row(**kwargs)
    if headroom is not None:
        row["headroom"] = headroom
    return row


def _row_kwargs(rows=None):
    rows = rows if rows is not None else _rows()
    world_set = world_set_sha256(w for w, _ in WORLDS)
    kwargs = {
        "rows": rows,
        "scenarios": None,
        "system": {"name": "MindGraph", "adapter": ADAPTER, "version": "abc1234",
                "settings": {"mode": "natural"}},
        "split": {"name": "open"},
        "read_budget_tokens": 1200,
        "evidence": {"record": "results/aggregated/x.md"},
        "created_at": "2026-11-17T00:00:00+00:00",
        "reader_qualification": {"record_id": "rq-1", "passed": True, "record_sha256": "a" * 64},
        "cost": {"total_usd_per_world": 0.4, "status": "known", "extraction_usd_per_world": 0.3,
              "agent_usd_per_world": 0.1, "source": "usage ledger"},
        "capture_latency": {"p50_seconds": 2.0, "p90_seconds": 5.0, "method": "flags",
                         "measured": 12, "censored": 0},
        "headroom": _headroom(world_set),
        "judge_model": "openai/gpt-5.5",
        "judge_prompt_version": "v1",
    }
    return kwargs


def test_complete_row_is_accepted():
    row = _row()
    assert lb.validate_row(row) == []
    assert row["worlds"]["count"] == 6
    assert row["worlds"]["families"] == {
        "bitemporal_belief_revision": 2, "decision_lineage": 2, "recursive_investigation": 2
    }
    assert row["extractions_per_world"] == 2 and row["agent_trials"] == 2
    assert row["scores"]["judged"] == {
        "status": "complete", "mean": 0.6, "trials": 24, "unjudged_trials": 0,
        "judge_model": "openai/gpt-5.5", "judge_prompt_version": "v1",
    }
    assert row["scores"]["deterministic"]["mean"] == 0.5
    assert set(row["controls"]) == {"stateless", "transcript-full", "bm25-content", "dense-content"}
    assert row["controls"]["bm25-content"]["judged"] == 0.35
    assert row["evidence"]["runs"] == ["run-a"]
    assert len(row["system"]["settings_sha256"]) == 64


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("scoring_version", "missing scoring_version"),
        ("scores.judged", "missing scores.judged"),
        ("scores.deterministic", "missing scores.deterministic.mean"),
        ("controls.stateless", "missing controls.stateless"),
        ("controls.bm25-content", "missing controls.bm25-content"),
        ("controls.dense-content", "missing controls.dense-content"),
        ("controls.transcript-full", "missing controls.transcript-full"),
        ("worlds", "missing worlds.count"),
        ("extractions_per_world", "missing extractions_per_world"),
        ("agent_trials", "missing agent_trials"),
        ("reader_qualification", "missing reader_qualification.record_id"),
        ("cost", "missing cost"),
        ("capture_latency", "missing capture_latency"),
        ("headroom", "missing headroom"),
        ("system.settings_sha256", "missing system.settings_sha256"),
        ("evidence.record", "missing evidence.record"),
    ],
)
def test_missing_field_is_rejected_with_a_reason(path, reason):
    row = copy.deepcopy(_row())
    *parents, leaf = path.split(".")
    target = row
    for part in parents:
        target = target[part]
    del target[leaf]
    reasons = lb.validate_row(row)
    assert any(r.startswith(reason) for r in reasons), reasons


def test_control_on_other_worlds_is_rejected():
    row = _row(_rows(control_worlds=WORLDS[:5]))
    reasons = lb.validate_row(row)
    assert any("control run on other worlds" in r for r in reasons)
    assert "controls.stateless.trials is below worlds.count" in reasons


def test_incomplete_judged_score_gives_its_range():
    row = _row(_rows(judged=False))
    assert row["scores"]["judged"]["status"] == "incomplete"
    assert "scores.judged is incomplete (0.500–1.000): rank needs a complete judged score" in (
        lb.validate_row(row)
    )


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("scoring_version", "natural-v0", "scoring_version 'natural-v0' is unknown"),
        ("cost", {"total_usd_per_world": 1.0, "status": "unknown", "source": "x"},
         "cost.status 'unknown' cannot be ranked"),
        ("capture_latency", {"p50_seconds": 5.0, "p90_seconds": 1.0, "method": "m",
                             "measured": 1, "censored": 0},
         "capture_latency.p90_seconds < p50_seconds"),
        ("reader_qualification", {"record_id": "rq", "passed": False, "record_sha256": "a" * 64},
         "reader_qualification.passed is not true"),
    ],
)
def test_bad_values_are_rejected(field, value, reason):
    row = _row()
    row[field] = value
    assert reason in lb.validate_row(row)


def test_headroom_rules():
    row = _row()
    row["headroom"]["strata"] = [
        {"stratum": "easy", "worlds": 2, "passed": True},
        {"stratum": "hard", "worlds": 4, "passed": False},
    ]
    reasons = lb.validate_row(row)
    assert "headroom stratum easy has fewer than 3 worlds" in reasons
    assert "headroom gate not met in stratum hard" in reasons
    row["headroom"] = {"kind": "headroom-proxy"}
    assert "headroom is a proxy, not a measured gate" in lb.validate_row(row)
    diagnostic = _row(split={"name": "diagnostic"}, headroom=None)
    assert lb.validate_row(diagnostic) == []


def test_held_out_row_needs_a_matching_commitment():
    world_set = world_set_sha256(w for w, _ in WORLDS)
    commitment = {"held_out_public_set_sha256": world_set}
    row = _row(split={"name": "held-out", "commitment_sha256": "c" * 64})
    assert "held-out row cannot be checked: no commitment files given" in lb.validate_row(row)
    assert lb.validate_row(row, commitments={"c" * 64: commitment}) == []
    assert "split.commitment_sha256 does not match any commitment given" in lb.validate_row(
        row, commitments={"d" * 64: commitment}
    )
    other = {"held_out_public_set_sha256": "e" * 64}
    assert any(
        "held_out_public_set_sha256" in r
        for r in lb.validate_row(row, commitments={"c" * 64: other})
    )


def test_a_bank_shaped_row_cannot_be_ranked():
    """The 2026-11-12 bank: one extraction, one agent trial, no reader record, no timing."""
    row = _row(_rows(extractions=1, trials=1), reader_qualification=None, capture_latency=None,
               headroom=None, cost=None)
    assert row["extractions_per_world"] == 1 and row["agent_trials"] == 1
    reasons = lb.validate_row(row)
    for expected in ("missing reader_qualification.record_id", "missing capture_latency",
                     "missing cost", "missing headroom"):
        assert any(r.startswith(expected) for r in reasons), reasons


def test_rescoring_uses_worlds_by_public_hash(monkeypatch):
    class World:
        def __init__(self, public_hash):
            self._hash = public_hash
            self.public = types.SimpleNamespace(scenario_id=f"world-{public_hash[-4:]}")

        def public_hash(self):
            return self._hash

    seen = []

    def fake_eval(trial, scenario, judge=None, scoring_version="natural-v1"):
        seen.append((trial["scenario_public_hash"], scenario.public_hash(), judge))
        versions.add(scoring_version)
        if judge == "cached-without-verdict":
            raise LookupError("no verdict")
        metrics = {"answer_accuracy": 1.0}
        if judge is not None:
            metrics["answer_accuracy_judged"] = 1.0
        return {"metrics": metrics}

    versions = set()
    monkeypatch.setattr(lb.trial_io, "rescore", fake_eval)
    monkeypatch.setattr(lb, "stratum_of", lambda scenario: "one-stratum")
    worlds = [World(h) for h, _ in WORLDS]
    raw = [{k: v for k, v in r.items() if k != "evaluation"} for r in _rows()]
    row = _row(raw, scenarios=worlds, judge="fake")
    assert all(a == b for a, b, _ in seen)
    assert row["scores"]["judged"]["status"] == "complete"
    row = _row(raw, scenarios=worlds, judge="cached-without-verdict")
    assert row["scores"]["judged"]["status"] == "incomplete"
    assert versions == {SCORING_VERSION}
    with pytest.raises(ValueError, match="unknown world"):
        _row(raw, scenarios=worlds[:1])
    # A known id with another hash is the shared contract's HashMismatch.
    moved = [{**r, "scenario_public_hash": "f" * 64} if r is raw[0] else r for r in raw]
    with pytest.raises(trial_io.HashMismatch):
        _row(moved, scenarios=worlds)
    versions.clear()
    row = _row(raw, scenarios=worlds, judge="fake", scoring_version="natural-v1")
    assert versions == {"natural-v1"} and row["scoring_version"] == "natural-v1"
    with pytest.raises(ValueError, match="unknown scoring version"):
        _row(raw, scenarios=worlds, scoring_version="natural-v9")


def test_board_sorts_groups_and_renders():
    best = _row(system={"name": "B", "adapter": ADAPTER, "version": "1", "settings": {}})
    worse = _row(_rows(extractions=1), system={"name": "A", "adapter": ADAPTER, "version": "1",
                                               "settings": {}})
    worse["scores"]["judged"]["mean"] = 0.4
    worse["cost"]["status"] = "lower_bound"
    diagnostic = _row(split={"name": "diagnostic"}, headroom=None)
    rejected = _row(cost=None)
    board = lb.build_leaderboard(
        [("a.json", worse), ("b.json", best), ("d.json", diagnostic), ("r.json", rejected)],
        generated_at="2026-11-17T00:00:00+00:00",
    )
    assert [t["split"] for t in board["tables"]] == ["open", "diagnostic"]
    assert [r["system"]["name"] for r in board["tables"][0]["rows"]] == ["B", "A"]
    assert board["rejected"] == [
        {"source": "r.json", "system": "MindGraph", "reasons": ["missing cost"]}
    ]
    text = lb.render_leaderboard_markdown(board)
    assert "| B (1) | 6 | 2 × 2 | 0.60 | 0.50 | 0.00 | 0.35 | 0.37 | 0.95 | 0.60 | $0.40 |" in text
    assert "| Stateless | Keyword search | Dense search | Full transcript |" in text
    assert "≥ $0.40" in text
    assert lb.EXTRACTION_VARIANCE_LINE in text
    assert lb.DIAGNOSTIC_LINE in text
    assert "## Rejected rows" in text and "  - missing cost" in text
    assert "0.45" not in text


def _edit(rows, match, **changes):
    for row in rows:
        if match(row):
            row.update(changes)
    return rows


def _is_system(row):
    return row["condition"] == "automatic-passive" and row["backend"] == ADAPTER


def test_scoring_version_comes_from_the_rows():
    row = _row()
    assert row["scoring_version"] == "natural-v1" and lb.validate_row(row) == []
    rows = _rows()
    for r in rows:
        r["evaluation"]["scoring_version"] = "legacy-v0"
    row = _row(rows)
    assert row["scoring_version"] == "legacy-v0"
    assert "scoring_version 'legacy-v0' is unknown" in lb.validate_row(row)
    rows = _rows()
    rows[0]["evaluation"]["scoring_version"] = "legacy-v0"
    row = _row(rows)
    assert "scoring_version" not in row
    assert "missing scoring_version (trials scored under legacy-v0, natural-v1)" in (
        lb.validate_row(row)
    )


def test_controls_must_share_the_system_conditions():
    rows = _rows()
    _edit(rows, lambda r: not _is_system(r), model="tiny-b")
    reasons = lb.validate_row(_row(rows))
    assert any("controls.stateless.conditions.agent_model 'tiny-b' differs" in r
               for r in reasons), reasons
    rows = _edit(_rows(), lambda r: r["condition"] == "stateless",
                 retrievals={"q1": {"budget_tokens": 300}})
    reasons = lb.validate_row(_row(rows))
    assert ("controls.stateless.conditions.read_budget_tokens [300] differs from "
            "read_budget_tokens 1200") in reasons
    assert "conditions.read_budget_tokens [1200] differs from read_budget_tokens 900" in (
        lb.validate_row(_row(read_budget_tokens=900))
    )


def test_ablated_or_mixed_model_system_trials_are_rejected():
    rows = _rows()
    rows[0].update(ablation="no-tools", ablation_applied=True)
    rows[1].update(ablation="no-tools", ablation_applied=False)
    row = _row(rows)
    assert row["conditions"]["ablation"] == ["no-tools", "none"]
    assert any(r.startswith("conditions.ablation is") for r in lb.validate_row(row))
    rows = _rows()
    rows[0]["model"] = "other"
    row = _row(rows)
    assert "agent_model" not in row
    reasons = lb.validate_row(row)
    assert reasons[0].startswith("missing agent_model")


def test_invalid_trials_are_counted_and_rejected():
    rows = _rows()
    for r in rows:
        if _is_system(r) and r["scenario_public_hash"] == WORLDS[0][0]:
            r["valid"] = False
    row = _row(rows)
    assert row["worlds"]["count"] == 5 and row["invalid_trials"] == 4
    assert any(r.startswith("invalid_trials is 4") for r in lb.validate_row(row))
    rows = _edit(_rows(), lambda r: r["condition"] == "stateless", valid=False)
    row = _row(rows)
    assert row["controls"]["stateless"]["invalid_trials"] == 6
    reasons = lb.validate_row(row)
    assert any(r.startswith("controls.stateless.invalid_trials is 6") for r in reasons)
    assert "missing controls.stateless.deterministic" in reasons


@pytest.mark.parametrize(
    "mutate",
    [
        lambda row: row["worlds"].update(families={"a": "x"}),
        lambda row: row["headroom"].update(min_worlds="x"),
        lambda row: row["headroom"].update(strata=["x"]),
        lambda row: row.update(controls={"stateless": "x"}),
    ],
)
def test_malformed_rows_are_rejected_not_raised(mutate):
    row = _row()
    mutate(row)
    assert lb.validate_row(row)


def test_board_rejects_non_object_and_crashing_rows(monkeypatch):
    board = lb.build_leaderboard([("a.json", []), ("b.json", None)], generated_at="x")
    assert [item["reasons"] for item in board["rejected"]] == [
        ["row is a list, not a JSON object"], ["row is a NoneType, not a JSON object"]
    ]

    def boom(row, commitments=None):
        raise KeyError("x")

    monkeypatch.setattr(lb, "validate_row", boom)
    board = lb.build_leaderboard([("c.json", _row())], generated_at="x")
    assert board["rejected"][0]["reasons"] == ["row could not be validated: KeyError: 'x'"]


def _bank_gate(passed=True, kind=None):
    from cogmembench.config import ROOT
    from cogmembench.scenarios.transforms import stratum_of
    from cogmembench.validation.headroom import thresholds
    from cogmembench.validation.headroom_gate import GATE_KIND

    worlds = trial_io.load_scenarios([ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"])
    strata = {}
    for world in worlds:
        cell = strata.setdefault(stratum_of(world), {"passed": True, "scenario_public_hashes": []})
        cell["scenario_public_hashes"].append(world.public_hash())
    first = min(strata)
    strata[first]["passed"] = passed
    report = {"kind": kind or GATE_KIND, "thresholds": thresholds(), "scoring_version": SCORING_VERSION,
              "metric": "answer_accuracy", "strata": strata}
    return worlds, report, first


def test_a_measured_gate_report_becomes_the_rows_headroom_through_p1s_check():
    worlds, report, _ = _bank_gate()
    assert lb.is_gate_report(report)
    field = lb.headroom_from_gate(report, worlds)
    assert field["world_set_sha256"] == world_set_sha256(w.public_hash() for w in worlds)
    assert field["passed"] is True and len(field["report_sha256"]) == 64
    assert sorted(cell["worlds"] for cell in field["strata"]) == [3, 3, 3]
    assert not lb.is_gate_report(field)
    reasons = []
    lb._check_headroom(field, field["world_set_sha256"], reasons)
    assert reasons == []

    worlds, report, failing = _bank_gate(passed=False)
    reasons = []
    field = lb.headroom_from_gate(report, worlds)
    lb._check_headroom(field, field["world_set_sha256"], reasons)
    assert reasons == [f"headroom gate not met in stratum {failing}"]


def test_a_proxy_report_or_a_gate_report_without_worlds_is_refused():
    worlds, report, _ = _bank_gate(kind="headroom-proxy")
    with pytest.raises(ValueError, match="proxy"):
        lb.headroom_from_gate(report, worlds)
    _, gate, _ = _bank_gate()
    with pytest.raises(ValueError, match="--scenarios"):
        _row(headroom=gate)


def test_a_gate_that_did_not_measure_the_rows_worlds_is_not_headroom():
    worlds, report, first = _bank_gate()
    # Two of the stratum's three worlds dropped: one measured world, under the floor of two.
    dropped = [report["strata"][first]["scenario_public_hashes"].pop() for _ in range(2)]
    field = lb.headroom_from_gate(report, worlds)
    row_set = world_set_sha256(w.public_hash() for w in worlds)
    assert field["world_set_sha256"] != row_set
    reasons = []
    lb._check_headroom(field, row_set, reasons)
    assert any("world_set_sha256 differs" in r for r in reasons)
    assert f"headroom stratum {first} has fewer than 2 worlds" in reasons
    # The release check alone would pass the stratum on other worlds of it.
    report["strata"][first]["scenario_public_hashes"] = ["f" * 64, "e" * 64, "d" * 64]
    field = lb.headroom_from_gate(report, worlds)
    cell = next(c for c in field["strata"] if c["stratum"] == first)
    assert cell["passed"] is True and cell["evidence"] == "other worlds of the stratum"
    reasons = []
    lb._check_headroom(field, field["world_set_sha256"], reasons)
    assert f"headroom stratum {first} has fewer than 2 worlds" in reasons
    assert dropped


def test_build_row_refuses_a_hand_written_headroom_field():
    with pytest.raises(ValueError, match="gate report"):
        lb.build_row(**{**_row_kwargs(), "headroom": _headroom("a" * 64)})
    with pytest.raises(ValueError, match="proxy"):
        lb.build_row(**{**_row_kwargs(), "headroom": {"kind": "headroom-proxy"}})


def test_board_tables_split_by_world_set_and_judge():
    base = _row()
    other_worlds = copy.deepcopy(base)
    other_worlds["worlds"]["world_set_sha256"] = "b" * 64
    other_worlds["headroom"]["world_set_sha256"] = "b" * 64
    for cell in other_worlds["controls"].values():
        cell["world_set_sha256"] = "b" * 64
    other_judge = copy.deepcopy(base)
    other_judge["scores"]["judged"]["judge_model"] = "other/judge"
    for row in (base, other_worlds, other_judge):
        assert lb.validate_row(row) == []
    board = lb.build_leaderboard(
        [("a", base), ("b", other_worlds), ("c", other_judge)], generated_at="2026-11-17"
    )
    assert len(board["tables"]) == 3
    assert all(len(t["rows"]) == 1 for t in board["tables"])
    assert {t["judge_model"] for t in board["tables"]} == {"openai/gpt-5.5", "other/judge"}


def test_per_family_splits_a_family_that_mixes_recipes(monkeypatch):
    worlds, _, _ = _bank_gate()
    family = worlds[0].public.family
    members = [w for w in worlds if w.public.family == family]
    recipe = {w.public_hash(): ("apply" if i % 2 else "classic") for i, w in enumerate(members)}
    monkeypatch.setattr(
        lb, "stratum_of", lambda s: f"{s.public.family}/t/{recipe.get(s.public_hash(), 'v')}"
    )
    rows = [
        {"trial_id": f"t{i}", "scenario_public_hash": w.public_hash(), "family": family,
         "extraction_index": 0,
         "evaluation": {"metrics": {"answer_accuracy": float(i % 2), "answer_accuracy_judged": 0.5}}}
        for i, w in enumerate(members)
    ]
    by_hash = {w.public_hash(): w for w in members}
    summary = lb._arm_summary(rows, None, None)
    assert set(summary["per_family"]) == {family}
    monkeypatch.setattr(lb.trial_io, "rescore", lambda row, *_a, **_k: row["evaluation"])
    summary = lb._arm_summary(rows, by_hash, None)
    assert set(summary["per_family"]) == {f"{family}/t/apply", f"{family}/t/classic"}
    assert summary["families"] == {family: len(members)}
