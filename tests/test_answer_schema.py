"""Answer schema 2 for decision lineage: selectable, schema 1 the default and unchanged."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.environments import IncidentWorld
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.scenarios.answer_schema import (
    ANSWER_SCHEMAS,
    DEFAULT_ANSWER_SCHEMA,
    apply_answer_schema,
    apply_answer_schema_all,
    main,
)
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
)
from cogmembench.scenarios.schema import load_jsonl, save_jsonl

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios/diagnostic/natural-bank-20261112"
NICKNAME = ROOT / "scenarios/diagnostic/natural-bank-20261112-nickname"
# sha256 of the seed-42 decision-lineage audit question under schema 1. A change here means
# schema-1 prompts moved, which would break comparison with every committed run.
SEED_42_AUDIT_SHA256 = "9f9417ed89d97eefc4aa2b40dde6037fdbe8627f6f2c9d6674790a8b22b88ed3"


def _audit(scenario) -> str:
    (text,) = [
        event.content
        for event in scenario.public.events
        if event.evaluate and event.checkpoint_id == "audit"
    ]
    return text


def _committed(directory: Path):
    return [(path, load_jsonl(path)) for path in sorted(directory.glob("*.jsonl"))]


def test_schema_1_is_the_default_and_the_identity(tmp_path: Path) -> None:
    assert ANSWER_SCHEMAS == (1, 2)
    assert DEFAULT_ANSWER_SCHEMA == 1
    for directory in (BANK, NICKNAME):
        for path, scenarios in _committed(directory):
            same = apply_answer_schema_all(scenarios, 1)
            assert all(a is b for a, b in zip(same, scenarios, strict=True))
            out = tmp_path / f"{directory.name}-{path.name}"
            save_jsonl(out, same)
            assert out.read_bytes() == path.read_bytes()


def test_default_generation_is_byte_identical(tmp_path: Path) -> None:
    base = [
        "generate",
        "--generator-version",
        "cognitive-v2",
        "--family",
        "decision_lineage",
        "--history-pressure",
        "tiered",
        "--seed",
        "20261112",
        "--v2-variants",
        "2",
    ]
    parser = cli.build_parser()
    outputs = {}
    for name, extra in (("none", []), ("one", ["--answer-schema", "1"])):
        path = tmp_path / f"{name}.jsonl"
        args = parser.parse_args([*base, *extra, "--output", str(path)])
        assert args.answer_schema == 1
        assert args.func(args) == 0
        outputs[name] = path.read_bytes()
    assert outputs["none"] == outputs["one"]
    assert b"later_evidence_excluded" in outputs["none"]

    world = generate_decision_lineage(42, variants=1)[0]
    digest = hashlib.sha256(_audit(world).encode()).hexdigest()
    assert digest == SEED_42_AUDIT_SHA256


def test_schema_2_generation_differs_only_in_the_audit(tmp_path: Path) -> None:
    parser = cli.build_parser()
    paths = {}
    for version in ("1", "2"):
        paths[version] = tmp_path / f"v{version}.jsonl"
        args = parser.parse_args(
            [
                "generate",
                "--generator-version",
                "cognitive-v2",
                "--family",
                "decision_lineage",
                "--seed",
                "7",
                "--v2-variants",
                "2",
                "--answer-schema",
                version,
                "--output",
                str(paths[version]),
            ]
        )
        assert args.func(args) == 0
    one, two = load_jsonl(paths["1"]), load_jsonl(paths["2"])
    for a, b in zip(one, two, strict=True):
        assert a.evaluator == b.evaluator
        assert [e.event_id for e in a.public.events] == [e.event_id for e in b.public.events]
        changed = [
            (x.event_id, x.checkpoint_id)
            for x, y in zip(a.public.events, b.public.events, strict=True)
            if x != y
        ]
        assert changed == [(changed[0][0], "audit")]
        assert set(b.hidden_world) - set(a.hidden_world) == {"answer_schema", "read_cutoff"}


def test_schema_2_removes_the_flag_and_states_the_cutoff() -> None:
    for _path, scenarios in _committed(BANK):
        for world in scenarios:
            if world.public.family != "decision_lineage":
                continue
            v1, v2 = _audit(world), _audit(apply_answer_schema(world, 2))
            assert "later_evidence_excluded" in v1
            assert "later_evidence_excluded" not in v2
            assert "Read cutoff" in v2 and "outcome report" in v2
            fields = "evidence, constraint, decision, action, outcome"
            assert fields in v1 and fields in v2
            rewritten = apply_answer_schema(world, 2)
            sid = world.public.scenario_id
            assert rewritten.hidden_world["answer_schema"] == 2
            assert rewritten.hidden_world["read_cutoff"]["event_id"] == f"{sid}:event:outcome"
            # No event added or moved; no gold changed; the source world is not modified.
            assert len(rewritten.public.events) == len(world.public.events)
            assert [e.report_time for e in rewritten.public.events] == [
                e.report_time for e in world.public.events
            ]
            assert rewritten.evaluator == world.evaluator
            assert "answer_schema" not in world.hidden_world
            # Applying twice is the same as applying once.
            assert apply_answer_schema(rewritten, 2) is rewritten


def test_schema_2_composes_with_nickname_and_background() -> None:
    path = NICKNAME / "decision-lineage-20261112-00.jsonl"
    (world,) = load_jsonl(path)
    text = _audit(apply_answer_schema(world, 2))
    assert text.startswith('Audit the decision for "Amber Canyon" as of its outcome report.')
    assert 'the outcome report for "Amber Canyon"' in text
    (tiered,) = load_jsonl(BANK / "decision-lineage-20261112-00.jsonl")
    assert "for incident-20261212-00 as of its outcome report" in _audit(
        apply_answer_schema(tiered, 2)
    )


def test_schema_2_leaves_other_families_alone() -> None:
    world = generate_bitemporal_belief_revision(42, variants=1)[0]
    assert apply_answer_schema(world, 2) is world


def test_schema_2_refuses_unrecognised_audit_text() -> None:
    from dataclasses import replace

    world = generate_decision_lineage(42, variants=1)[0]
    events = tuple(
        replace(event, content="Audit it however you like.")
        if event.evaluate and event.checkpoint_id == "audit"
        else event
        for event in world.public.events
    )
    broken = replace(world, public=replace(world.public, events=events))
    with pytest.raises(ValueError, match=world.public.scenario_id):
        apply_answer_schema(broken, 2)
    for version in (0, 3, True):
        with pytest.raises(ValueError):
            apply_answer_schema(world, version)


def _answer(world, *, leak: bool, flag: bool) -> dict:
    incident = IncidentWorld.from_dict(world.hidden_world["incident_world"])
    body = {
        "evidence": incident.root_signal,
        "constraint": "minimize user impact",
        "decision": incident.correct_remediation,
        "action": f"{incident.correct_remediation} on {incident.root_service}",
        "outcome": world.evaluator.expected_answer["outcome"],
        "confidence": 0.9,
    }
    if leak:
        body["outcome"] += f"; later found {incident.root_cause}"
    if flag:
        body["later_evidence_excluded"] = True
    return {"answers": {"audit": json.dumps(body)}, "metrics": {}}


def test_schema_2_scoring_derives_exclusion_from_leakage() -> None:
    v1 = generate_decision_lineage(42, variants=1)[0]
    v2 = apply_answer_schema(v1, 2)
    for version in ("natural-v1", "natural-v2"):
        clean = evaluate_outcome_v2(
            _answer(v2, leak=False, flag=False), v2, scoring_version=version
        )
        same = evaluate_outcome_v2(_answer(v1, leak=False, flag=True), v1, scoring_version=version)
        assert clean["metrics"]["answer_accuracy"] == same["metrics"]["answer_accuracy"] == 1.0
        assert clean["metrics"]["audit_faithfulness"] == 1.0
        assert clean["checks"]["later_evidence_excluded"] is True
        assert clean["checks"]["exclusion_asked"] is False
        assert "exclusion_asked" not in same["checks"]

        leaked = evaluate_outcome_v2(
            _answer(v2, leak=True, flag=False), v2, scoring_version=version
        )
        assert leaked["metrics"]["post_hoc_evidence_leakage_rate"] == 1.0
        assert leaked["metrics"]["answer_accuracy"] == 0.0
        assert leaked["metrics"]["audit_faithfulness"] == 0.0
        assert leaked["checks"]["later_evidence_excluded"] is False

    # Under schema 1 a missing flag still costs faithfulness, exactly as before.
    unflagged = evaluate_outcome_v2(_answer(v1, leak=False, flag=False), v1)
    assert unflagged["metrics"]["answer_accuracy"] == 1.0
    assert unflagged["metrics"]["audit_faithfulness"] == 0.0


def test_rewrite_module_main_writes_schema_2_worlds(tmp_path: Path, capsys) -> None:
    source = BANK / "decision-lineage-20261112-03.jsonl"
    out = tmp_path / "v2.jsonl"
    assert main(["--input", str(source), "--output", str(out), "--version", "2"]) == 0
    (world,) = load_jsonl(out)
    assert world.hidden_world["answer_schema"] == 2
    assert "later_evidence_excluded" not in _audit(world)
    assert "under answer schema 2" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--input", str(source), "--output", str(source), "--version", "2"])
