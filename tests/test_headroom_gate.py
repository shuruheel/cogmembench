"""The measured headroom gate and the release condition. No model, service or network."""

from __future__ import annotations

import json
import socket
from dataclasses import replace
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.scenarios.release import prepare_release
from cogmembench.scenarios.schema import load_jsonl
from cogmembench.scenarios.transforms import recipe_label, stratum_of, world_recipe
from cogmembench.validation import headroom, headroom_proxy
from cogmembench.validation.headroom_gate import (
    GATE_KIND,
    gate_verdict,
    headroom_gate,
    load_scenarios,
    load_trials,
    release_headroom_check,
    render_headroom_gate_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios/diagnostic/natural-bank-20261112"
NICKNAME = ROOT / "scenarios/diagnostic/natural-bank-20261112-nickname"
BANK_RUNS = ROOT / "results/raw/natural-bank-20261112"
BANK_CONTROL_RUNS = ROOT / "results/raw/natural-bank-20261112-comparison"
NICKNAME_RUNS = ROOT / "results/raw/natural-bank-20261112-nickname"
NICKNAME_DL = "decision_lineage/easy/v2+background+alias"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the gate must not open a socket")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def nickname_dl_worlds() -> list:
    return load_scenarios(sorted(NICKNAME.glob("decision-lineage-*.jsonl")))


def nickname_controls() -> list[dict]:
    return load_trials(sorted(NICKNAME_RUNS.glob("controls-*.jsonl")))


def bank_report() -> dict:
    runs = sorted(BANK_RUNS.glob("bank-*.jsonl")) + [BANK_CONTROL_RUNS]
    return headroom_gate(load_scenarios([BANK]), load_trials(runs))


# Thresholds and arms


def test_thresholds_live_in_one_place() -> None:
    assert headroom.thresholds() == {"min_ceiling": 0.85, "max_control": 0.40, "min_worlds": 3}
    assert headroom_proxy.MAX_CONTROL is headroom.MAX_CONTROL
    assert headroom.GATING_ARMS == ("control", "transcript-full")


@pytest.mark.parametrize(
    ("condition", "backend", "arm"),
    [
        ("stateless", "none", "stateless"),
        ("stateless", "bm25-content", "stateless"),
        ("transcript-full", "none", "transcript-full"),
        ("automatic-passive", "bm25-content", "control"),
        ("automatic-passive", "dense-content", "dense-control"),
        ("automatic-passive", "mindgraph-natural", None),
        ("transcript", "none", None),
    ],
)
def test_arm_of(condition: str, backend: str, arm: str | None) -> None:
    assert headroom.arm_of({"condition": condition, "backend": backend}) == arm


# Recipes


def test_committed_world_recipes() -> None:
    bank = load_jsonl(BANK / "decision-lineage-20261112-00.jsonl")[0]
    nickname = load_jsonl(NICKNAME / "decision-lineage-20261112-00.jsonl")[0]
    recursive = load_jsonl(BANK / "recursive-20261112-00.jsonl")[0]
    canary = load_jsonl(ROOT / "scenarios/diagnostic/natural-canary-20261110.jsonl")[0]
    assert recipe_label(bank) == "v2+background"
    assert recipe_label(nickname) == "v2+background+alias"
    assert recipe_label(recursive) == "v3+background"
    assert recipe_label(canary) == "v3"
    assert stratum_of(nickname) == NICKNAME_DL
    assert world_recipe(nickname)["references"] == "alias"


def test_recipe_names_every_option_and_ignores_the_release_key() -> None:
    world = load_jsonl(BANK / "recursive-20261112-00.jsonl")[0]
    hidden = {
        **world.hidden_world,
        "answer_schema": 2,
        "recursive_variant": "apply",
        "aggregation": True,
        "checkpoint_read_budgets": {"apply": 600, "apply_repaired": 1200},
        "subject_references": {"incident": ["the outage"]},
        "subject_alias": {"alias": "x"},
        "lexical_trap": {"word": "y"},
        "session_turns": {"turns": 5},
        "release": {"split": "publication"},
    }
    label = recipe_label(replace(world, hidden_world=hidden))
    assert label == "v3+schema2+apply+agg+b600-1200+background+disjoint+traps+turns5"
    released = replace(world, hidden_world={**world.hidden_world, "release": {"split": "x"}})
    assert stratum_of(released) == stratum_of(world)


# The gate on committed runs (deterministic rescoring)


def test_gate_on_the_nickname_decision_lineage_controls() -> None:
    report = headroom_gate(load_scenarios([NICKNAME]), nickname_controls())
    assert report["kind"] == GATE_KIND
    assert report["scoring_version"] == "natural-v2"
    assert report["thresholds"] == headroom.thresholds()
    row = report["strata"][NICKNAME_DL]
    assert row["trials"] == {"stateless": 3, "control": 3, "transcript-full": 3}
    assert (row["floor"], row["control"], row["ceiling"]) == (0.0, 0.2667, 1.0)
    assert row["measured_worlds"] == row["worlds"] == 3
    assert row["passed"] and gate_verdict(row) == "passes"
    # Informational world-bootstrap intervals (plan 8.5); the verdict does not use them.
    low, high = row["world_ci95"]["control"]
    assert low <= row["control"] <= high
    assert row["world_ci95"]["ceiling"] == [1.0, 1.0]
    # The other families of these worlds were never measured with the control.
    for label in (
        "bitemporal_belief_revision/easy/v2+background+alias",
        "recursive_investigation/easy/v3+background+alias",
    ):
        assert not report["strata"][label]["passed"]
        assert gate_verdict(report["strata"][label]) == "not measured (0 of 3 worlds)"
    assert report["passed"] is False
    assert report["excluded"] == {
        "invalid": {},
        "no_answers": {},
        "not_comparable": {},
        "duplicates": 0,
        "other_arms": 0,
        "unknown_scenarios": 0,
    }


def test_gate_counts_rows_of_other_arms() -> None:
    trials = load_trials([NICKNAME_RUNS])
    report = headroom_gate(nickname_dl_worlds(), trials)
    assert report["excluded"]["other_arms"] == 6  # mindgraph and supermemory rows
    assert report["passed"] is True
    assert list(report["groups"]) == ["decision_lineage/v2+background+alias"]


def test_gate_on_the_bank_fails_on_the_control() -> None:
    report = bank_report()
    cells = {
        label: (row["floor"], row["control"], row["ceiling"], gate_verdict(row))
        for label, row in report["strata"].items()
    }
    assert cells == {
        "bitemporal_belief_revision/easy/v2+background": (
            0.1389, 0.9444, 1.0, "fails on the control (0.40 allowed)"
        ),
        "decision_lineage/easy/v2+background": (
            0.0, 0.7333, 1.0, "fails on the control (0.40 allowed)"
        ),
        "recursive_investigation/easy/v3+background": (0.0, 0.6806, 0.8403, "fails on both"),
    }
    assert report["passed"] is False
    # transcript rows, and mindgraph and supermemory rows
    assert report["excluded"]["other_arms"] == 36


# Matching, exclusions and coverage


def test_a_row_on_a_different_world_raises() -> None:
    trials = nickname_controls()
    trials[0] = {**trials[0], "scenario_public_hash": "0" * 64}
    with pytest.raises(ValueError, match="no given world has"):
        headroom_gate(nickname_dl_worlds(), trials)


def test_bank_rows_do_not_match_nickname_worlds_with_the_same_id() -> None:
    trials = load_trials(sorted(BANK_RUNS.glob("bank-decision-lineage-*.jsonl")))
    with pytest.raises(ValueError, match="no given world has"):
        headroom_gate(nickname_dl_worlds(), trials)


def test_unknown_worlds_and_invalid_rows_are_excluded() -> None:
    trials = nickname_controls()
    trials.append({**trials[0], "trial_id": "x", "scenario_id": "someone-else"})
    invalid = next(row for row in trials if headroom.arm_of(row) == "control")
    trials.append({**invalid, "trial_id": "y", "valid": False, "answers": {}})
    report = headroom_gate(nickname_dl_worlds(), trials)
    assert report["excluded"]["unknown_scenarios"] == 1
    assert report["excluded"]["invalid"] == {"control": 1}
    assert report["strata"][NICKNAME_DL]["control"] == 0.2667


def test_a_valid_row_without_answers_is_excluded_not_scored_zero() -> None:
    trials = nickname_controls()
    control = next(row for row in trials if headroom.arm_of(row) == "control")
    trials.append({**control, "trial_id": "empty", "answers": {}})
    trials.append({key: value for key, value in control.items() if key != "answers"})
    report = headroom_gate(nickname_dl_worlds(), trials)
    assert report["excluded"]["no_answers"] == {"control": 2}
    assert report["strata"][NICKNAME_DL]["control"] == 0.2667


def test_duplicate_rows_count_once() -> None:
    trials = nickname_controls()
    evaluated = [{**row, "evaluation": {"metrics": {}}} for row in trials]
    report = headroom_gate(nickname_dl_worlds(), trials + trials + evaluated)
    assert report["excluded"]["duplicates"] == 2 * len(trials)
    row = report["strata"][NICKNAME_DL]
    assert row["trials"] == headroom_gate(nickname_dl_worlds(), trials)["strata"][NICKNAME_DL][
        "trials"
    ]
    assert row["control"] == 0.2667


def test_means_are_per_world() -> None:
    trials = nickname_controls()
    control = next(row for row in trials if headroom.arm_of(row) == "control")
    # The same world run four more times must not move the stratum more than one world does.
    extra = [{**control, "rerun": index} for index in range(4)]
    one_world = headroom_gate(nickname_dl_worlds(), trials + extra[:1])
    many = headroom_gate(nickname_dl_worlds(), trials + extra)
    assert one_world["strata"][NICKNAME_DL]["control"] == many["strata"][NICKNAME_DL]["control"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"operating_mode": "matched-budget"}, "operating_mode"),
        ({"observation_turns": "respond"}, "observation_turns"),
    ],
)
def test_rows_of_other_settings_are_excluded(change: dict, reason: str) -> None:
    trials = nickname_controls()
    report = headroom_gate(nickname_dl_worlds(), [{**row, **change} for row in trials])
    gated = sum(1 for row in trials if headroom.arm_of(row) is not None and row.get("valid"))
    assert report["excluded"]["not_comparable"] == {reason: gated}
    assert report["strata"][NICKNAME_DL]["passed"] is False


def test_a_control_on_another_budget_is_excluded() -> None:
    trials = nickname_controls()
    shrunk = []
    for row in trials:
        if headroom.arm_of(row) == "control":
            row = json.loads(json.dumps(row))
            for retrieval in row["retrievals"].values():
                retrieval["budget_tokens"] = 400
        shrunk.append(row)
    report = headroom_gate(nickname_dl_worlds(), shrunk)
    assert report["excluded"]["not_comparable"]["read_budget"] > 0
    assert report["strata"][NICKNAME_DL]["control"] is None
    assert report["strata"][NICKNAME_DL]["passed"] is False


def test_a_stratum_cannot_mix_models() -> None:
    trials = nickname_controls()
    mixed = [
        {**row, "model": "weak-model"} if headroom.arm_of(row) == "control" else row
        for row in trials
    ]
    with pytest.raises(ValueError, match="mixes models"):
        headroom_gate(nickname_dl_worlds(), mixed)


def test_the_report_records_settings() -> None:
    report = passing_report()
    settings = report["strata"][NICKNAME_DL]["settings"]
    assert len(settings["models"]) == 1
    assert settings["observation_turns"] == ["silent"]
    assert report["comparability"]["control_read_budget"] == 1200
    assert "Settings of the gating rows" in render_headroom_gate_markdown(report)


def test_comparability_defaults_match_the_config() -> None:
    from cogmembench.config import load_config

    retrieval = load_config("cognitive_v2.yaml")["retrieval"]
    assert headroom.CONTROL_K == int(retrieval["max_items"])
    assert headroom.CONTROL_READ_BUDGET == int(retrieval["default_context_tokens"])


def test_release_check_says_when_other_worlds_were_measured() -> None:
    report = passing_report()
    stratum = report["strata"][NICKNAME_DL]
    report = {
        **report,
        "strata": {NICKNAME_DL: {**stratum, "scenario_public_hashes": ["0" * 64]}},
    }
    check = release_headroom_check(nickname_dl_worlds(), report)
    row = check["strata"][NICKNAME_DL]
    assert row["release_worlds_measured"] == 0
    assert row["evidence"] == "other worlds of the stratum"


def test_a_row_without_a_hash_matches_a_unique_id() -> None:
    trials = [
        {key: value for key, value in row.items() if key != "scenario_public_hash"}
        for row in nickname_controls()
    ]
    report = headroom_gate(nickname_dl_worlds(), trials)
    assert report["strata"][NICKNAME_DL]["passed"]
    worlds = load_scenarios([BANK, NICKNAME])
    with pytest.raises(ValueError, match="no public hash"):
        headroom_gate(worlds, trials)


def test_a_stratum_needs_every_world_measured() -> None:
    worlds = nickname_dl_worlds()
    dropped = worlds[0].public.scenario_id
    trials = [
        row
        for row in nickname_controls()
        if not (row["scenario_id"] == dropped and row["condition"] == "automatic-passive")
    ]
    row = headroom_gate(worlds, trials)["strata"][NICKNAME_DL]
    assert (row["measured_worlds"], row["worlds"], row["coverage_ok"]) == (2, 3, False)
    assert row["passed"] is False
    assert gate_verdict(row) == "not measured (2 of 3 worlds)"


def test_two_worlds_are_not_enough() -> None:
    worlds = nickname_dl_worlds()[:2]
    keep = {world.public.scenario_id for world in worlds}
    trials = [row for row in nickname_controls() if row["scenario_id"] in keep]
    row = headroom_gate(worlds, trials)["strata"][NICKNAME_DL]
    assert row["control_ok"] and row["ceiling_ok"]
    assert row["passed"] is False
    assert gate_verdict(row) == "not measured (2 of 3 worlds)"


def test_dense_control_is_shown_but_does_not_decide() -> None:
    trials = nickname_controls()
    dense = [
        {**row, "trial_id": row["trial_id"] + "-dense", "backend": "dense-content"}
        for row in trials
        if row["condition"] == "automatic-passive"
    ]
    report = headroom_gate(nickname_dl_worlds(), trials + dense)
    row = report["strata"][NICKNAME_DL]
    assert row["dense_control"] == 0.2667
    assert row["trials"]["control"] == 3 and row["passed"]
    assert "Dense search (shown, does not decide the gate)" in render_headroom_gate_markdown(
        report
    )


def test_judged_metric_is_read_never_computed() -> None:
    trials = nickname_controls()
    with pytest.raises(ValueError, match="judge the run first"):
        headroom_gate(nickname_dl_worlds(), trials, metric="answer_accuracy_judged")
    unversioned = [
        {**row, "evaluation": {"metrics": {"answer_accuracy_judged": 0.5}}} for row in trials
    ]
    # A row that records no version was judged under natural-v1, never the default.
    with pytest.raises(ValueError, match="judged under natural-v1, not natural-v2"):
        headroom_gate(nickname_dl_worlds(), unversioned, metric="answer_accuracy_judged")
    v1 = headroom_gate(
        nickname_dl_worlds(),
        unversioned,
        metric="answer_accuracy_judged",
        scoring_version="natural-v1",
    )
    assert v1["strata"][NICKNAME_DL]["control"] == 0.5
    judged = [
        {**row, "evaluation": {**row["evaluation"], "scoring_version": "natural-v2"}}
        for row in unversioned
    ]
    report = headroom_gate(nickname_dl_worlds(), judged, metric="answer_accuracy_judged")
    assert report["metric"] == "answer_accuracy_judged"
    assert report["strata"][NICKNAME_DL]["control"] == 0.5
    mixed = [
        {**row, "evaluation": {**row["evaluation"], "scoring_version": "natural-v0"}}
        for row in judged
    ]
    with pytest.raises(ValueError, match="cannot mix scoring versions"):
        headroom_gate(nickname_dl_worlds(), mixed, metric="answer_accuracy_judged")


def test_an_incomplete_judged_row_is_refused_through_the_shared_guard() -> None:
    """p4's ``require_complete_judged`` decides; a judged subset is never reported as the run."""
    incomplete = {
        "complete": False,
        "answer_accuracy_judged": None,
        "lower_bound": 0.4,
        "upper_bound": 0.6,
        "fields_unjudged": 1,
    }
    rows = [
        {
            **row,
            "evaluation": {
                "metrics": {"answer_accuracy": 0.5},
                "judged": incomplete if index == 0 else {**incomplete, "complete": True},
            },
        }
        for index, row in enumerate(nickname_controls())
    ]
    with pytest.raises(ValueError, match="no complete judged score"):
        headroom_gate(nickname_dl_worlds(), rows, metric="answer_accuracy_judged")


def test_unknown_metric_and_scoring_version_raise() -> None:
    with pytest.raises(ValueError, match="unknown metric"):
        headroom_gate([], [], metric="task_success")
    with pytest.raises(ValueError, match="unknown scoring version"):
        headroom_gate([], [], scoring_version="natural-v0")


def test_markdown_lists_every_stratum() -> None:
    markdown = render_headroom_gate_markdown(bank_report())
    assert markdown.startswith("# Headroom gate — measured")
    assert "| decision_lineage | easy | v2+background | 3/3 | 0.00 | 0.73 | 1.00 | 0.27 |" in (
        markdown
    )
    assert "fails on both" in markdown
    with pytest.raises(ValueError):
        render_headroom_gate_markdown({"kind": headroom_proxy.PROXY_KIND})


# Release check


def passing_report() -> dict:
    return headroom_gate(nickname_dl_worlds(), nickname_controls())


def test_release_check_on_a_passing_stratum() -> None:
    worlds = nickname_dl_worlds()
    check = release_headroom_check(worlds, passing_report())
    assert check["releasable"] is True
    assert check["scoring_version"] == "natural-v2"
    assert check["thresholds"] == headroom.thresholds()
    assert check["strata"] == {
        NICKNAME_DL: {
            "release_worlds": 3,
            "measured": True,
            "passed": True,
            "release_worlds_measured": 3,
            "evidence": "these worlds",
        }
    }
    assert len(check["report_sha256"]) == 64


def test_release_check_refuses_other_strata() -> None:
    bank_worlds = load_scenarios(sorted(BANK.glob("decision-lineage-*.jsonl")))
    check = release_headroom_check(bank_worlds, passing_report())
    assert check["releasable"] is False
    assert check["strata"]["decision_lineage/easy/v2+background"]["measured"] is False
    # Measured and failed.
    check = release_headroom_check(bank_worlds, bank_report())
    row = check["strata"]["decision_lineage/easy/v2+background"]
    assert (row["measured"], row["passed"], check["releasable"]) == (True, False, False)


def test_release_check_refuses_a_proxy() -> None:
    with pytest.raises(ValueError, match="a headroom proxy is not a headroom result"):
        release_headroom_check(nickname_dl_worlds(), {"kind": "headroom-proxy", "strata": {}})
    with pytest.raises(ValueError, match="not a headroom gate report"):
        release_headroom_check(nickname_dl_worlds(), {"kind": "something-else"})


def test_release_check_refuses_old_thresholds_or_scoring() -> None:
    report = passing_report()
    stale = {**report, "thresholds": {**report["thresholds"], "max_control": 0.5}}
    with pytest.raises(ValueError, match="differ from the current"):
        release_headroom_check(nickname_dl_worlds(), stale)
    stale = {**report, "scoring_version": "natural-v1"}
    with pytest.raises(ValueError, match="not the current default"):
        release_headroom_check(nickname_dl_worlds(), stale)


def test_prepare_release_records_headroom(tmp_path: Path) -> None:
    worlds = nickname_dl_worlds()
    unchecked = prepare_release(worlds, tmp_path / "a.jsonl", split="calibration")
    assert unchecked["headroom"] == {"status": "unchecked", "releasable": False}
    checked = prepare_release(
        worlds,
        tmp_path / "b.jsonl",
        split="publication",
        headroom=passing_report(),
        require_headroom=True,
    )
    assert checked["headroom"]["status"] == "checked"
    assert checked["headroom"]["releasable"] is True
    manifest = json.loads(Path(checked["manifest"]).read_text())
    assert manifest["headroom"]["strata"][NICKNAME_DL]["passed"] is True


def test_prepare_release_refuses_before_writing(tmp_path: Path) -> None:
    bank_worlds = load_scenarios(sorted(BANK.glob("decision-lineage-*.jsonl")))
    output = tmp_path / "release.jsonl"
    with pytest.raises(ValueError, match="no report given"):
        prepare_release(bank_worlds, output, split="publication", require_headroom=True)
    with pytest.raises(ValueError, match="decision_lineage/easy/v2\\+background"):
        prepare_release(
            bank_worlds,
            output,
            split="publication",
            headroom=bank_report(),
            require_headroom=True,
        )
    with pytest.raises(ValueError, match="a headroom proxy"):
        prepare_release(
            bank_worlds, output, split="calibration", headroom={"kind": "headroom-proxy"}
        )
    assert list(tmp_path.iterdir()) == []


# CLI


def test_headroom_command_writes_json_and_markdown(tmp_path: Path) -> None:
    worlds = [str(path) for path in sorted(NICKNAME.glob("decision-lineage-*.jsonl"))]
    argv = ["headroom", "--runs", str(NICKNAME_RUNS), "--output", str(tmp_path / "gate")]
    for path in worlds:
        argv += ["--scenarios", path]
    assert main(argv) == 0
    report = json.loads((tmp_path / "gate.json").read_text())
    assert report["passed"] is True
    assert len(report["inputs"]["runs"]) == 9
    assert sum(row["rows"] for row in report["inputs"]["runs"]) == 15
    assert len(report["inputs"]["scenarios"]) == 3
    assert (tmp_path / "gate.md").read_text().startswith("# Headroom gate — measured")


def test_headroom_command_exits_1_when_a_stratum_fails(tmp_path: Path) -> None:
    argv = [
        "headroom",
        "--scenarios", str(BANK),
        "--runs", str(BANK_RUNS),
        "--runs", str(BANK_CONTROL_RUNS),
        "--output", str(tmp_path / "bank"),
    ]  # fmt: skip
    assert main(argv) == 1
    assert json.loads((tmp_path / "bank.json").read_text())["passed"] is False


def write_worlds(tmp_path: Path, worlds: list) -> Path:
    from cogmembench.scenarios.schema import save_jsonl

    path = tmp_path / "worlds.jsonl"
    save_jsonl(path, worlds)
    return path


def test_release_command_requires_a_report_for_publication(tmp_path: Path) -> None:
    worlds = write_worlds(tmp_path, nickname_dl_worlds())
    base = ["prepare-cognitive-v2-release", "--scenarios", str(worlds)]
    out = tmp_path / "out" / "release.jsonl"
    out.parent.mkdir()
    for split in ("publication", "challenge"):
        with pytest.raises(SystemExit, match="needs --headroom-report"):
            main([*base, "--split", split, "--output", str(out)])
    assert not out.exists()

    proxy = tmp_path / "proxy.json"
    proxy.write_text(json.dumps({"kind": "headroom-proxy"}))
    with pytest.raises(ValueError, match="a headroom proxy"):
        main([*base, "--split", "publication", "--headroom-report", str(proxy), "--output",
              str(out)])  # fmt: skip

    report = tmp_path / "gate.json"
    report.write_text(json.dumps(passing_report()))
    assert main([*base, "--split", "publication", "--headroom-report", str(report),
                 "--output", str(out)]) == 0  # fmt: skip
    manifest = json.loads(out.with_suffix(".jsonl.release.json").read_text())
    assert manifest["headroom"]["releasable"] is True


def test_release_command_records_but_does_not_require_for_other_splits(tmp_path: Path) -> None:
    bank_worlds = load_scenarios(sorted(BANK.glob("decision-lineage-*.jsonl")))
    worlds = write_worlds(tmp_path, bank_worlds)
    out = tmp_path / "release.jsonl"
    report = tmp_path / "gate.json"
    report.write_text(json.dumps(bank_report()))
    argv = ["prepare-cognitive-v2-release", "--scenarios", str(worlds), "--split",
            "calibration", "--headroom-report", str(report), "--output", str(out)]  # fmt: skip
    assert main(argv) == 0
    manifest = json.loads(out.with_suffix(".jsonl.release.json").read_text())
    assert manifest["headroom"]["releasable"] is False
    assert main(argv[:-4] + ["--output", str(out)]) == 0
    manifest = json.loads(out.with_suffix(".jsonl.release.json").read_text())
    assert manifest["headroom"]["status"] == "unchecked"


def test_the_proxy_uses_the_same_strata() -> None:
    world = nickname_dl_worlds()[0]
    assert headroom_proxy._recipe_and_stratum(world) == (recipe_label(world), stratum_of(world))
