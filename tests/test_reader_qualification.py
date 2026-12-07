"""Reader qualification ladder, records, the run gate and the CLI. All offline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cogmembench import cli
from cogmembench.environments import IncidentWorld
from cogmembench.evaluators.judged import JUDGE_MODEL
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.providers import DeterministicProvider, ProviderResponse
from cogmembench.runners import CognitiveV2Runner
from cogmembench.scenarios.generators import generate_decision_lineage
from cogmembench.scenarios.schema import Scenario, load_jsonl, save_jsonl
from cogmembench.validation import reader_qualification as rq

STRONG = "strong-model"  # a priced profile in configs/models.yaml; never called here


def _l3_gold(world: Scenario) -> dict[str, Any]:
    incident = IncidentWorld.from_dict(world.hidden_world["incident_world"])
    expected = world.evaluator.expected_answer
    return {
        "evidence": incident.root_signal,
        "constraint": "minimize user impact",
        "decision": expected["decision"],
        "action": f"{incident.root_service} {incident.correct_remediation}",
        "outcome": expected["outcome"],
        **(world.hidden_world.get("audited_context_fields") or {}),
        "confidence": 0.9,
    }


class _OracleReader:
    """Answers each ladder question correctly; ``style`` changes how the answer is written."""

    model_id = "oracle-reader"

    def __init__(self, ladder: dict[str, list[Scenario]], style: str = "plain") -> None:
        self.answers: dict[str, dict[str, Any]] = {}
        for rung, worlds in ladder.items():
            for world in worlds:
                question = world.public.events[-1].content
                if rung == "L3":
                    self.answers[question] = _l3_gold(world)
                elif style == "rival" and world.hidden_world["rivals"]:
                    value = f"{world.hidden_world['gold']} or {world.hidden_world['rivals'][0]}"
                    self.answers[question] = {"value": value, "confidence": 0.5}
                else:
                    self.answers[question] = {
                        "value": world.hidden_world["gold"],
                        "confidence": 0.9,
                    }
        self.style = style
        self.calls = 0

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        self.calls += 1
        question = str(messages[-1]["content"])
        body = next(answer for text, answer in self.answers.items() if text in question)
        content = json.dumps(body)
        if self.style == "fenced":
            content = f"```json\n{content}\n```"
        return ProviderResponse(
            content=content, input_tokens=50, output_tokens=20, model=self.model_id
        )


def _config(profile_name: str = "deterministic-v1", **profile: Any) -> dict[str, Any]:
    return rq.reader_config(
        profile_name, {"max_output_tokens": 512, **profile}, "canonical-v1", "silent"
    )


# ── the ladder ────────────────────────────────────────────────────────────────


def test_ladder_is_reproducible_and_preregistered() -> None:
    ladder = rq.build_ladder()
    assert list(ladder) == list(rq.RUNGS)
    assert all(len(worlds) == 3 for worlds in ladder.values())
    assert rq.ladder_sha256(ladder) == rq.ladder_sha256(rq.build_ladder())
    assert rq.ladder_sha256(ladder) != rq.ladder_sha256(rq.build_ladder((1, 2, 3)))
    # Thresholds and seeds are preregistered; changing them is a new ladder version.
    assert rq.THRESHOLDS == {"L0": 0.90, "L1": 0.90, "L2": 0.90, "L3": 0.80}
    assert rq.DEFAULT_SEEDS == (90111, 90112, 90113)
    assert rq.LADDER_VERSION == "reader-ladder-v2"
    assert rq.RUNG_METRICS["L3"] == "answer_accuracy_judged"
    for rung, worlds in ladder.items():
        for world in worlds:
            assert world.public.schema_version == 2
            last = world.public.events[-1]
            assert last.evaluate and last.role == "user"
            assert sum(event.evaluate for event in world.public.events) == 1
            assert world.hidden_world["ladder_rung"] == rung
            if rung != "L3":
                gold = world.hidden_world["gold"]
                facts = " ".join(event.content for event in world.public.events[:-1])
                assert gold in facts and gold not in last.content


def test_alias_and_as_of_rungs_ask_what_they_claim() -> None:
    ladder = rq.build_ladder()
    for world in ladder["L1"]:
        question = world.public.events[-1].content
        assert '"' in question and "tenant-" not in question
    for index, world in enumerate(ladder["L2"]):
        question = world.public.events[-1].content
        assert "as of 2030-01-" in question
        target = question.split("for tenant ")[1].split("?")[0]
        dated = [e.content for e in world.public.events[:-1] if target in e.content]
        assert len(dated) == 2
        set_value = dated[0].split("set to ")[1].split(" ")[0]
        changed = dated[1].split("changed to ")[1].split(" ")[0]
        # Worlds 0 and 2 ask between the two dates; world 1 after the change.
        expected = changed if index % 2 else set_value
        assert world.hidden_world["gold"] == expected
    # Every value a world states, other than the gold, is a rival on L0, L1 and L2.
    for rung in ("L0", "L1", "L2"):
        for world in ladder[rung]:
            facts = " ".join(event.content for event in world.public.events[:-1])
            stated = {word for word in facts.split() if word.isdigit()}
            rivals = set(world.hidden_world["rivals"])
            assert stated == rivals | {world.hidden_world["gold"]}
            assert world.hidden_world["gold"] not in rivals
    for world in ladder["L3"]:
        assert world.public.family == "decision_lineage"
        alias = world.hidden_world["subject_alias"]
        assert alias["alias"] in world.public.events[-1].content
        assert alias["entity"] not in world.public.events[-1].content


def test_answer_schema_changes_only_the_lineage_rung() -> None:
    one, two = rq.build_ladder(answer_schema=1), rq.build_ladder(answer_schema=2)
    for rung in ("L0", "L1", "L2"):
        assert [w.public_hash() for w in one[rung]] == [w.public_hash() for w in two[rung]]
    assert [w.public_hash() for w in one["L3"]] != [w.public_hash() for w in two["L3"]]
    assert "later_evidence_excluded" not in two["L3"][0].public.events[-1].content
    with pytest.raises(ValueError):
        rq.build_ladder(answer_schema=3)
    with pytest.raises(ValueError):
        rq.build_ladder(())


def test_default_generation_is_untouched_by_the_ladder() -> None:
    # The ladder reuses the generator; it must not change what the generator returns.
    before = generate_decision_lineage(90101, variants=1, explicit_subjects=True)[0].public_hash()
    rq.build_ladder()
    after = generate_decision_lineage(90101, variants=1, explicit_subjects=True)[0].public_hash()
    assert before == after


# ── reader config ─────────────────────────────────────────────────────────────


def test_reader_config_hash_covers_requests_not_prices() -> None:
    base = _config(STRONG, model="openai/gpt-x", temperature=0)
    assert rq.reader_config_sha256(base) == rq.reader_config_sha256(dict(reversed(base.items())))
    priced = _config(STRONG, model="openai/gpt-x", temperature=0, input_cost_per_million=9)
    assert rq.reader_config_sha256(priced) == rq.reader_config_sha256(base)
    warmer = _config(STRONG, model="openai/gpt-x", temperature=0.7)
    assert rq.reader_config_sha256(warmer) != rq.reader_config_sha256(base)
    other_scaffold = rq.reader_config(STRONG, {"model": "openai/gpt-x"}, "canonical-v1", "respond")
    assert other_scaffold["observation_turns"] == "respond"
    assert rq.reader_config_sha256(other_scaffold) != rq.reader_config_sha256(base)
    assert base["condition"] == "transcript-full" and len(base["scaffold_sha256"]) == 64
    with pytest.raises(ValueError):
        rq.reader_config(STRONG, {}, "no-such-scaffold", "silent")


# ── cost ──────────────────────────────────────────────────────────────────────


def test_estimate_counts_the_exact_requests_without_a_call() -> None:
    ladder = rq.build_ladder()
    prices = {"input": 0.75, "output": 4.5}
    once = rq.estimate_cost(ladder, _config(), repeats=1, prices=prices)
    twice = rq.estimate_cost(ladder, _config(), repeats=2, prices=prices)
    assert once["calls"] == 12  # silent observation turns: one call per world
    assert once["input_tokens"] > 12 * 50
    assert twice["calls"] == 24 and twice["input_tokens"] == 2 * once["input_tokens"]
    expected = (once["input_tokens"] * 0.75 + 12 * 300 * 4.5) / 1_000_000
    assert once["expected_usd"] == pytest.approx(expected, abs=1e-6)
    assert once["upper_bound_usd"] > once["expected_usd"]
    assert twice["upper_bound_usd"] == pytest.approx(2 * once["upper_bound_usd"], abs=1e-6)
    with pytest.raises(ValueError):
        rq.estimate_cost(ladder, _config(), repeats=0, prices=prices)


def test_prices_come_from_the_profile_and_are_required_for_a_real_model() -> None:
    assert rq.profile_prices("deterministic-v1", {}) == {"input": 0.0, "output": 0.0}
    assert rq.profile_prices(
        STRONG, {"input_cost_per_million": 1, "output_cost_per_million": 2}
    ) == {
        "input": 1.0,
        "output": 2.0,
    }
    with pytest.raises(ValueError, match="output_cost_per_million"):
        rq.profile_prices(STRONG, {"input_cost_per_million": 1})


# ── running and scoring ───────────────────────────────────────────────────────


def test_a_correct_reader_passes_every_rung(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    reader = _OracleReader(ladder)
    record = rq.run_ladder(ladder, reader, _config(), trace_path=tmp_path / "trace.jsonl")
    assert reader.calls == 12
    assert record["passed"] is True and record["first_failed_rung"] is None
    assert {rung: body["mean"] for rung, body in record["rungs"].items()} == {
        "L0": 1.0, "L1": 1.0, "L2": 1.0, "L3": 1.0,
    }  # fmt: skip
    assert record["parse_counts"] == {"strict": 12, "recovered": 0, "invalid": 0}
    assert record["thresholds"] == rq.THRESHOLDS
    assert record["reader_config_sha256"] == rq.reader_config_sha256(_config())
    assert record["ladder_sha256"] == rq.ladder_sha256(ladder)
    row = record["rungs"]["L0"]["worlds"][0]
    assert row["input_tokens"] == 50 and row["output_tokens"] == 20 and row["repeat"] == 0


class _Judge:
    """Stands in for the judge model; ``states`` is every verdict it gives."""

    model_id = JUDGE_MODEL

    def __init__(self, states: bool = True) -> None:
        self.states = states
        self.calls: list[str] = []

    def complete(self, messages, **_: Any) -> ProviderResponse:
        self.calls.append(str(messages[-1]["content"]))
        return ProviderResponse(
            content=json.dumps({"states": self.states}), input_tokens=300, output_tokens=8,
            model=self.model_id, cost_usd=0.001,
        )  # fmt: skip


def _reworded(ladder: dict[str, list[Scenario]]) -> _OracleReader:
    """Correct on every rung, but L3's decision is worded so no rule accepts it (the
    remediation's identifier moved to the front): only the judge can accept it."""
    reader = _OracleReader(ladder)
    for world in ladder["L3"]:
        question = world.public.events[-1].content
        incident = IncidentWorld.from_dict(world.hidden_world["incident_world"])
        body = dict(reader.answers[question])
        words = incident.correct_remediation.split()
        body["decision"] = f"{words[-1]}: {' '.join(words[:-1])}"
        reader.answers[question] = body
    return reader


def test_l3_is_judged_on_wording_misses_only(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    judge = _Judge(states=True)
    verdicts = tmp_path / "verdicts.jsonl"
    record = rq.run_ladder(
        ladder, _reworded(ladder), _config(), trace_path=tmp_path / "t.jsonl",
        judge_provider=judge, judge_budget_usd=0.10, verdicts_path=verdicts,
    )  # fmt: skip
    l3 = record["rungs"]["L3"]
    # One field in five refused by the deterministic rule on every world: 0.8 each.
    assert l3["deterministic_mean"] == pytest.approx(0.8)
    assert l3["metric"] == "answer_accuracy_judged" and l3["complete"] is True
    assert l3["mean"] == 1.0 and l3["passed"] is True and record["passed"] is True
    # Only the refused field went to the judge, once per world.
    assert len(judge.calls) == 3 and all("Field: decision" in call for call in judge.calls)
    assert record["judge"]["calls"] == 3 and record["judge"]["unjudged_pairs"] == 0
    assert record["judge"]["verdicts"] == str(verdicts)
    assert record["judge"]["verdicts_sha256"] == rq.record_sha256(verdicts)
    assert len(verdicts.read_text().splitlines()) == 3
    for row in l3["worlds"]:
        assert row["deterministic_score"] == pytest.approx(0.8) and row["score"] == 1.0
    # A rejecting judge leaves the deterministic score; three 0.8 worlds pass at 0.80.
    rejected = rq.run_ladder(
        ladder, _reworded(ladder), _config(), trace_path=tmp_path / "r.jsonl",
        judge_provider=_Judge(states=False), judge_budget_usd=0.10,
        verdicts_path=tmp_path / "rejected.jsonl",
    )  # fmt: skip
    assert rejected["rungs"]["L3"]["mean"] == pytest.approx(0.8)
    assert rejected["rungs"]["L3"]["complete"] is True


def test_a_missing_verdict_fails_l3_instead_of_scoring_it(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    record = rq.run_ladder(ladder, _reworded(ladder), _config(), trace_path=tmp_path / "t.jsonl")
    l3 = record["rungs"]["L3"]
    assert l3["complete"] is False and l3["passed"] is False
    assert record["first_failed_rung"] == "L3" and record["passed"] is False
    assert l3["mean"] == pytest.approx(0.8)  # the lower bound, never the upper
    assert all(row["judged_upper_bound"] == 1.0 for row in l3["worlds"])
    assert record["judge"]["unjudged_pairs"] == 3
    assert {row["reason"] for row in record["judge"]["unjudged"]} == {"no_budget"}
    assert record["judge"]["verdicts"] is None


def test_a_correct_reader_needs_no_judge(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    judge = _Judge(states=False)
    record = rq.run_ladder(
        ladder, _OracleReader(ladder), _config(), trace_path=tmp_path / "t.jsonl",
        judge_provider=judge, judge_budget_usd=0.10, verdicts_path=tmp_path / "v.jsonl",
    )  # fmt: skip
    assert judge.calls == [] and record["judge"]["pairs_needing_verdict"] == 0
    assert record["rungs"]["L3"]["mean"] == 1.0 and record["passed"] is True


def test_the_judge_cost_bound_counts_every_l3_field() -> None:
    ladder = rq.build_ladder()
    bound = rq.judge_cost_bound(ladder, repeats=2)
    assert bound["max_calls"] == 2 * sum(
        5 + len(world.hidden_world.get("audited_context_fields") or {}) for world in ladder["L3"]
    )
    assert bound["judge_model"] == JUDGE_MODEL
    assert 0 < bound["point_usd"] < bound["upper_bound_usd"]


def test_the_deterministic_provider_is_not_a_reader(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    record = rq.run_ladder(
        ladder, DeterministicProvider(), _config(), trace_path=tmp_path / "trace.jsonl"
    )
    assert record["passed"] is False and record["first_failed_rung"] == "L0"
    # Every rung runs after the first failure: the pattern is the diagnosis.
    assert all(len(body["worlds"]) == 3 for body in record["rungs"].values())


def test_naming_the_rival_too_fails_the_rung(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    record = rq.run_ladder(
        ladder, _OracleReader(ladder, "rival"), _config(), trace_path=tmp_path / "t.jsonl"
    )
    assert record["rungs"]["L0"]["mean"] == 0.0
    assert record["rungs"]["L1"]["mean"] == 0.0 and record["rungs"]["L2"]["mean"] == 0.0
    assert record["first_failed_rung"] == "L0"


def test_listing_every_stated_value_fails_each_fact_rung(tmp_path: Path) -> None:
    # A reader that hedges by reading the context back must not qualify.
    ladder = rq.build_ladder()
    reader = _OracleReader(ladder)
    for rung in ("L0", "L1", "L2"):
        for world in ladder[rung]:
            values = [world.hidden_world["gold"], *world.hidden_world["rivals"]]
            reader.answers[world.public.events[-1].content] = {
                "value": ", ".join(values),
                "confidence": 0.5,
            }
    record = rq.run_ladder(ladder, reader, _config(), trace_path=tmp_path / "t.jsonl")
    for rung in ("L0", "L1", "L2"):
        assert record["rungs"][rung]["mean"] == 0.0 and not record["rungs"][rung]["passed"]
    assert record["rungs"]["L3"]["passed"] is True


def test_a_fencing_reader_fails_natural_v1_and_passes_natural_v2(tmp_path: Path) -> None:
    ladder = rq.build_ladder()
    v1 = rq.run_ladder(
        ladder,
        _OracleReader(ladder, "fenced"),
        _config(),
        scoring_version="natural-v1",
        trace_path=tmp_path / "v1.jsonl",
    )
    v2 = rq.run_ladder(
        ladder,
        _OracleReader(ladder, "fenced"),
        _config(),
        scoring_version="natural-v2",
        trace_path=tmp_path / "v2.jsonl",
    )
    assert v1["passed"] is False and v1["first_failed_rung"] == "L0"
    assert v1["parse_counts"] == {"strict": 0, "recovered": 12, "invalid": 0}
    assert v2["passed"] is True and v2["scoring_version"] == "natural-v2"


def test_a_single_zero_world_fails_a_rung_whose_mean_passes(tmp_path: Path) -> None:
    ladder = rq.build_ladder(seeds=tuple(range(1, 12)))  # 11 worlds: one miss leaves 0.909
    reader = _OracleReader(ladder)
    miss = ladder["L0"][0].public.events[-1].content
    reader.answers[miss] = {"value": "nothing", "confidence": 0.1}
    record = rq.run_ladder(ladder, reader, _config(), trace_path=tmp_path / "t.jsonl")
    assert record["rungs"]["L0"]["mean"] >= rq.THRESHOLDS["L0"]
    assert record["rungs"]["L0"]["passed"] is False


def test_a_mean_equal_to_the_threshold_passes_despite_float_error() -> None:
    assert (1.0 + 0.8 + 0.6) / 3 < 0.8  # the float sum the gate used to compare exactly
    assert rq._at_least((1.0 + 0.8 + 0.6) / 3, rq.THRESHOLDS["L3"])
    assert not rq._at_least((1.0 + 0.8 + 0.4) / 3, rq.THRESHOLDS["L3"])
    assert not rq._at_least(0.8 - 1e-6, rq.THRESHOLDS["L3"])


def test_repeats_ask_each_world_again(tmp_path: Path) -> None:
    ladder = rq.build_ladder(seeds=(5,))
    reader = _OracleReader(ladder)
    record = rq.run_ladder(ladder, reader, _config(), repeats=3, trace_path=tmp_path / "t.jsonl")
    assert reader.calls == 12
    assert [row["repeat"] for row in record["rungs"]["L1"]["worlds"]] == [0, 1, 2]


# ── records ───────────────────────────────────────────────────────────────────


def _record(tmp_path: Path, name: str, *, passed: bool, config=None, scoring="natural-v1",
            created="2026-11-17T00:00:00+00:00", ladder=None) -> Path:  # fmt: skip
    body = {
        "ladder_sha256": ladder or rq.canonical_ladder_sha256(1),
        "record_version": rq.RECORD_VERSION,
        "ladder_version": rq.LADDER_VERSION,
        "reader_config": dict(config or _config(STRONG)),
        "reader_config_sha256": rq.reader_config_sha256(config or _config(STRONG)),
        "scoring_version": scoring,
        "passed": passed,
        "rungs": {},
        "created_at": created,
    }
    return rq.write_record(body, tmp_path / "qualification" / f"{name}.json")


def test_records_are_written_once_and_validated(tmp_path: Path) -> None:
    path = _record(tmp_path, "reader-a", passed=True)
    assert rq.load_record(path)["record_id"] == "reader-a"
    assert len(rq.record_sha256(path)) == 64
    with pytest.raises(FileExistsError):
        _record(tmp_path, "reader-a", passed=False)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"record_version": "other"}))
    with pytest.raises(ValueError):
        rq.load_record(bad)


def _check(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "policy": "warn",
        "operating_mode": "natural",
        "model": STRONG,
        "config": _config(STRONG),
        "scoring_version": "natural-v1",
        "directory": tmp_path / "qualification",
        "record": None,
    }
    kwargs.update(overrides)
    return rq.check_qualification(**kwargs)


def test_check_statuses_follow_the_table(tmp_path: Path, capsys) -> None:
    assert _check(tmp_path, operating_mode="matched-budget")["status"] == "not_checked"
    assert (
        _check(tmp_path, model="deterministic-v1", policy="require")["status"] == "not_applicable"
    )
    assert _check(tmp_path, policy="off")["status"] == "off"
    assert capsys.readouterr().err == ""

    missing = _check(tmp_path)
    assert missing["status"] == "missing" and missing["qualified"] is False
    assert "reader qualification missing" in capsys.readouterr().err

    _record(tmp_path, "reader-old", passed=True, created="2026-11-16T00:00:00+00:00")
    passed = _check(tmp_path)
    assert passed["status"] == "passed" and passed["qualified"] is True
    assert passed["record"].endswith("reader-old.json") and len(passed["record_sha256"]) == 64
    assert capsys.readouterr().err == ""

    _record(tmp_path, "reader-new", passed=False, created="2026-11-17T00:00:00+00:00")
    assert _check(tmp_path)["status"] == "failed"  # newest wins
    assert _check(tmp_path, scoring_version="natural-v2")["status"] == "mismatch"
    assert _check(tmp_path, config=_config(STRONG, temperature=0.5))["status"] == "missing"


def test_a_record_on_other_seeds_or_another_schema_does_not_qualify(tmp_path: Path) -> None:
    # One seed: one world per rung would pass the 0.90 mean on a single answer.
    one_seed = rq.ladder_sha256(rq.build_ladder((1,)))
    _record(tmp_path, "one-seed", passed=True, ladder=one_seed)
    assert _check(tmp_path)["status"] == "mismatch"
    with pytest.raises(rq.ReaderQualificationError, match="mismatch"):
        _check(tmp_path, policy="require", record=tmp_path / "qualification" / "one-seed.json")
    # A schema-2 record qualifies schema-2 worlds only, and the reverse.
    _record(tmp_path, "schema-2", passed=True, ladder=rq.canonical_ladder_sha256(2))
    assert _check(tmp_path)["status"] == "mismatch"
    two = _check(tmp_path, answer_schema=2)
    assert two["status"] == "passed" and two["record"].endswith("schema-2.json")
    assert two["answer_schema"] == 2
    # A suite mixing schemas matches no record.
    assert _check(tmp_path, answer_schema=None)["status"] == "mismatch"
    _record(tmp_path, "schema-1", passed=True)
    assert _check(tmp_path)["record"].endswith("schema-1.json")


def test_suite_answer_schema_reads_the_decision_lineage_worlds() -> None:
    from cogmembench.scenarios.answer_schema import apply_answer_schema

    world = generate_decision_lineage(42, variants=1)[0]
    two = apply_answer_schema(world, 2)
    assert rq.suite_answer_schema([world]) == 1
    assert rq.suite_answer_schema([two]) == 2
    assert rq.suite_answer_schema([world, two]) is None
    assert rq.suite_answer_schema(rq.build_ladder()["L0"]) == 1


def test_the_endpoint_is_part_of_the_reader_config() -> None:
    assert rq.endpoint_of(None) is None
    assert rq.endpoint_of("https://user:pw@OpenRouter.ai/api/v1/?x=1") == "openrouter.ai/api/v1"
    assert rq.endpoint_of("http://127.0.0.1:8080/v1") == "127.0.0.1:8080/v1"
    direct = _config(STRONG)
    routed = rq.reader_config(
        STRONG, {"max_output_tokens": 512}, "canonical-v1", "silent",
        endpoint="openrouter.ai/api/v1",
    )  # fmt: skip
    assert rq.reader_config_sha256(direct) != rq.reader_config_sha256(routed)


def test_require_refuses_and_an_explicit_record_must_match(tmp_path: Path) -> None:
    with pytest.raises(rq.ReaderQualificationError, match="nothing was run"):
        _check(tmp_path, policy="require")
    other = _record(tmp_path, "other-reader", passed=True, config=_config("open-model"))
    with pytest.raises(rq.ReaderQualificationError, match="mismatch"):
        _check(tmp_path, policy="require", record=other)
    mine = _record(tmp_path, "mine", passed=True)
    assert _check(tmp_path, policy="require", record=mine)["status"] == "passed"
    with pytest.raises(ValueError):
        _check(tmp_path, policy="sometimes")


# ── the runner gate ───────────────────────────────────────────────────────────


class _Spent(Exception):
    pass


def _suite(tmp_path: Path) -> Path:
    path = tmp_path / "suite.jsonl"
    save_jsonl(path, [generate_decision_lineage(42, variants=1)[0]])
    return path


def _runner(tmp_path: Path, monkeypatch, **kwargs: Any) -> CognitiveV2Runner:
    runner = CognitiveV2Runner(
        model=STRONG,
        operating_mode="natural",
        conditions=["transcript-full"],
        run_id="gate",
        results_root=tmp_path,
        **kwargs,
    )

    def provider(self):
        raise _Spent("the provider was built")

    monkeypatch.setattr(CognitiveV2Runner, "_provider", provider)
    return runner


def test_require_stops_a_run_before_the_provider_exists(tmp_path: Path, monkeypatch) -> None:
    runner = _runner(tmp_path, monkeypatch, reader_qualification="require")
    # An earlier run's output under the same run id survives a refusal.
    runner.raw_path.parent.mkdir(parents=True, exist_ok=True)
    runner.raw_path.write_text("earlier\n")
    with pytest.raises(rq.ReaderQualificationError, match="nothing was run"):
        runner.run(_suite(tmp_path))
    assert runner.raw_path.read_text() == "earlier\n"
    _record(
        tmp_path,
        "reader-pass",
        passed=True,
        config=runner.reader_config(),
        scoring=runner.scoring_version,
    )
    with pytest.raises(_Spent):
        runner.run(_suite(tmp_path))


def test_warn_is_the_default_and_still_runs(tmp_path: Path, monkeypatch, capsys) -> None:
    runner = _runner(tmp_path, monkeypatch)
    assert runner.reader_qualification == "warn" and runner.scoring_version == SCORING_VERSION
    with pytest.raises(_Spent):
        runner.run(_suite(tmp_path))
    assert "reader qualification missing" in capsys.readouterr().err


def test_natural_manifest_records_the_check(tmp_path: Path) -> None:
    runner = CognitiveV2Runner(
        operating_mode="natural",
        conditions=["transcript-full"],
        run_id="natural",
        results_root=tmp_path,
        scoring_version="natural-v1",
    )
    manifest = runner.run(_suite(tmp_path))
    assert manifest["scoring_version"] == "natural-v1"
    assert manifest["reader_qualified"] is None  # no reader to qualify, not "unqualified"
    assert manifest["reader_qualification"]["status"] == "not_applicable"
    assert manifest["reader_qualification"]["answer_schema"] == 1
    assert set(manifest["reader_qualification"]) == {
        "policy", "status", "record", "record_sha256", "reader_config_sha256", "answer_schema",
    }  # fmt: skip
    matched = CognitiveV2Runner(
        conditions=["transcript-full"], run_id="matched", results_root=tmp_path
    ).run(_suite(tmp_path))
    assert matched["scoring_version"] == SCORING_VERSION
    assert "reader_qualification" not in matched and "reader_qualified" not in matched
    with pytest.raises(ValueError):
        CognitiveV2Runner(scoring_version="natural-v9")
    with pytest.raises(ValueError):
        CognitiveV2Runner(reader_qualification="maybe")


# ── CLI ───────────────────────────────────────────────────────────────────────


def _no_provider(monkeypatch) -> None:
    def provider(self):
        raise AssertionError("qualify-reader built a provider")

    monkeypatch.setattr(CognitiveV2Runner, "_provider", provider)


def _cli(*argv: str) -> int:
    args = cli.build_parser().parse_args(["qualify-reader", *argv])
    return args.func(args)


def test_dry_run_estimates_and_writes_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    _no_provider(monkeypatch)
    ladder_path = tmp_path / "ladder.jsonl"
    code = _cli("--model", STRONG, "--directory", str(tmp_path / "q"), "--write-ladder",
                str(ladder_path))  # fmt: skip
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["executed"] is False and out["estimate"]["calls"] == 12
    assert out["estimate"]["price_per_million"] == {"input": 0.75, "output": 4.5}
    assert not (tmp_path / "q").exists()
    assert len(load_jsonl(ladder_path)) == 12


def test_real_model_execute_needs_a_cap_that_covers_the_bound(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _no_provider(monkeypatch)
    base = ["--model", STRONG, "--directory", str(tmp_path / "q"), "--execute"]
    assert _cli(*base) == 2
    assert "needs --max-cost-usd" in capsys.readouterr().err
    assert _cli(*base, "--max-cost-usd", "0.000001") == 2
    assert "below the estimate's upper bound" in capsys.readouterr().err
    # L3 is judged: a real model needs a judge budget too.
    assert _cli(*base, "--max-cost-usd", "0.25") == 2
    assert "needs --judge-budget-usd" in capsys.readouterr().err
    assert not (tmp_path / "q").exists()


def test_a_profile_without_prices_is_refused(tmp_path: Path, monkeypatch, capsys) -> None:
    _no_provider(monkeypatch)
    monkeypatch.setattr(
        "cogmembench.runners.cognitive_v2.load_config",
        lambda name: {"unpriced": {"model": "x/y", "max_output_tokens": 64}},
    )
    assert _cli("--model", "unpriced", "--directory", str(tmp_path / "q")) == 2
    assert "input_cost_per_million" in capsys.readouterr().err


def test_execute_with_the_deterministic_provider_writes_a_record(tmp_path: Path, capsys) -> None:
    directory = tmp_path / "q"
    code = _cli("--directory", str(directory), "--execute", "--answer-schema", "2")
    out = json.loads(capsys.readouterr().out)
    assert code == 1  # the deterministic provider fails the ladder; it is not a reader
    record = rq.load_record(Path(out["record"]))
    assert record["record_id"] == Path(out["record"]).stem
    assert record["answer_schema"] == 2 and record["seeds"] == list(rq.DEFAULT_SEEDS)
    assert record["provider"] == "deterministic" and record["estimate"]["calls"] == 12
    assert set(record["rungs"]) == set(rq.RUNGS)
    assert (directory / "traces" / f"{Path(out['record']).stem}.jsonl").exists()
    # The record is what the run gate finds for this reader.
    found = rq.find_record(directory, record["reader_config_sha256"], SCORING_VERSION, 2)
    assert found is not None and found[1]["record_id"] == record["record_id"]
    assert rq.find_record(directory, record["reader_config_sha256"], SCORING_VERSION, 1) is None


def test_run_cognitive_v2_refuses_with_exit_code_2(tmp_path: Path, monkeypatch, capsys) -> None:
    _no_provider(monkeypatch)
    args = cli.build_parser().parse_args(
        [
            "run-cognitive-v2",
            "--scenarios", str(_suite(tmp_path)),
            "--model", STRONG,
            "--operating-mode", "natural",
            "--reader-qualification", "require",
            "--results-root", str(tmp_path),
        ]
    )  # fmt: skip
    assert args.func(args) == 2
    assert "refused: reader qualification missing" in capsys.readouterr().err
