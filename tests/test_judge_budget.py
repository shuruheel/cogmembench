"""Judged scoring under a dollar cap. Offline: a fake provider and the committed records."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from cogmembench import cli, cli_judge
from cogmembench.evaluators.freeze import RUNS, VERDICTS, WORLDS
from cogmembench.evaluators.judge_budget import (
    estimate,
    judge_pending,
    judge_rows,
    load_judge_config,
    request_cost_bound,
)
from cogmembench.evaluators.judge_ledger import (
    judge_requests,
    load_scenarios,
    load_trials,
    load_verdicts,
    match_scenarios,
)
from cogmembench.evaluators.judged import JUDGE_MODEL, EquivalenceJudge, verdict_key
from cogmembench.providers.base import ProviderResponse
from cogmembench.runners import CognitiveV2Runner
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
    generate_recursive_investigation,
)
from cogmembench.scenarios.schema import save_jsonl

NICKNAME_WORLDS = WORLDS.parent / "natural-bank-20261112-nickname"


class FakeJudge:
    """Says every answer states its reference. Optionally reports cost or tokens, or fails."""

    model_id = JUDGE_MODEL

    def __init__(self, *, cost=0.01, tokens=None, fail_on=None):
        self.cost = cost
        self.tokens = tokens
        self.fail_on = fail_on
        self.calls = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        if self.fail_on is not None and self.calls >= self.fail_on:
            raise RuntimeError("provider down")
        input_tokens, output_tokens = self.tokens or (None, None)
        return ProviderResponse(
            content='{"states": true}',
            cost_usd=self.cost,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


class NoCalls:
    model_id = JUDGE_MODEL

    def complete(self, messages, **kwargs):
        raise AssertionError("no call may be made")


@pytest.fixture(scope="module")
def bank():
    trials = load_trials([RUNS])
    scenarios = load_scenarios([WORLDS, NICKNAME_WORLDS])
    return trials, scenarios


@pytest.fixture(scope="module")
def config():
    return load_judge_config()


def _pending(bank):
    trials, scenarios = bank
    seen: dict[str, object] = {}
    for trial, scenario in match_scenarios(trials, scenarios):
        # The committed record was judged under natural-v2; natural-v3 asks five more pairs
        # (docs/SCORING.md, "natural-v3").
        for request in judge_requests(trial, scenario, scoring_version="natural-v2"):
            seen.setdefault(request.key, request)
    return list(seen.values())


def test_verdict_key_matches_the_cache_key() -> None:
    row = json.loads(VERDICTS.read_text().splitlines()[0])
    args = (row["field"], row["expected"], row["actual"], tuple(row["rivals"]))
    assert verdict_key(JUDGE_MODEL, *args) == row["key"]
    assert EquivalenceJudge(FakeJudge(), None)._key(*args) == row["key"]


def test_committed_bank_asks_59_distinct_pairs_all_recorded(bank) -> None:
    pending = _pending(bank)
    recorded = load_verdicts([VERDICTS])
    assert len(pending) == 59
    assert all(request.key in recorded for request in pending)


def test_estimate_counts_only_pending_pairs(bank, config) -> None:
    pending = _pending(bank)
    recorded = {request.key: True for request in pending[::2]}
    left = [request for request in pending if request.key not in recorded]
    result = estimate(left, config)
    assert result["pending_pairs"] == len(left) == 29
    assert result["point_usd"] == pytest.approx(29 * 0.0038)
    assert result["upper_usd"] == pytest.approx(
        sum(request_cost_bound(request, config) for request in left), abs=1e-6
    )
    # A bound per call is about $0.031 output plus a little input at $5/$30.
    assert 0.031 < request_cost_bound(left[0], config) < 0.045


def test_recorded_pairs_cost_nothing(bank, config, tmp_path) -> None:
    trials, scenarios = bank
    rows, ledger = judge_rows(
        trials,
        scenarios,
        verdict_paths=[VERDICTS],
        cap_usd=1.0,
        provider=NoCalls(),
        cache_path=tmp_path / "verdicts.jsonl",
        config=config,
        scoring_version="natural-v2",
    )
    assert ledger.calls == 0
    assert ledger.cached == 59
    assert ledger.trials_complete == 54 and ledger.trials_incomplete == 0
    assert all(row["evaluation"]["judged"]["complete"] for row in rows)
    assert not (tmp_path / "verdicts.jsonl").exists()


def test_the_cap_stops_cleanly_and_records_what_is_unjudged(bank, config, tmp_path) -> None:
    trials, scenarios = bank
    pending = _pending(bank)
    bounds = [request_cost_bound(request, config) for request in pending]
    # The fake reports each call at its full bound, so the cap admits exactly two calls.
    provider = FakeJudge(cost=max(bounds[:2]))
    cap = max(bounds[:2]) * 2 + min(bounds[2], 1e-6)
    cache = tmp_path / "verdicts.jsonl"
    rows, ledger = judge_rows(
        trials,
        scenarios,
        verdict_paths=[],
        cap_usd=cap,
        provider=provider,
        cache_path=cache,
        config=config,
    )
    assert provider.calls == ledger.calls == 2
    assert ledger.stopped == "budget"
    assert ledger.spent_usd <= cap
    assert len(ledger.unjudged) == 57
    assert all(row["reason"] == "budget" and row["trial_ids"] for row in ledger.unjudged)
    assert len(cache.read_text().splitlines()) == 2
    incomplete = [row for row in rows if not row["evaluation"]["judged"]["complete"]]
    assert incomplete and ledger.trials_incomplete == len(incomplete)
    for row in incomplete:
        judged = row["evaluation"]["judged"]
        assert judged["answer_accuracy_judged"] is None
        assert "answer_accuracy_judged" not in row["evaluation"]["metrics"]
        assert judged["unjudged_reason"] == "budget"
        assert judged["lower_bound"] <= judged["upper_bound"]


def test_a_zero_budget_makes_no_call(bank, config) -> None:
    trials, scenarios = bank
    _, ledger = judge_rows(
        trials,
        scenarios,
        verdict_paths=[],
        cap_usd=0,
        provider=None,
        cache_path=None,
        config=config,
    )
    assert ledger.calls == 0 and ledger.stopped is None
    assert ledger.estimate["pending_pairs"] == 59
    assert len(ledger.unjudged) == 59
    assert {row["reason"] for row in ledger.unjudged} == {"no_budget"}
    assert ledger.trials_complete + ledger.trials_incomplete == 54
    # Trials with no wording miss are complete without any verdict.
    assert ledger.trials_complete > 0


def test_a_provider_error_stops_cleanly(bank, config, tmp_path) -> None:
    pending = _pending(bank)[:4]
    cache = tmp_path / "verdicts.jsonl"
    verdicts, ledger = judge_pending(
        pending,
        provider=FakeJudge(fail_on=2),
        cap_usd=5.0,
        cache_path=cache,
        config=config,
    )
    assert len(verdicts) == 1 and ledger.calls == 1
    assert ledger.stopped.startswith("error: RuntimeError")
    assert [row["reason"] for row in ledger.unjudged] == ["error"] * 3
    assert len(cache.read_text().splitlines()) == 1


def test_spend_without_reported_cost_uses_tokens_then_the_bound(bank, config, tmp_path) -> None:
    pending = _pending(bank)[:2]
    _, by_tokens = judge_pending(
        pending[:1],
        provider=FakeJudge(cost=None, tokens=(1000, 10)),
        cap_usd=5.0,
        cache_path=tmp_path / "a.jsonl",
        config=config,
    )
    assert by_tokens.cost_source == {"tokens": 1}
    assert by_tokens.spent_usd == pytest.approx((1000 * 5 + 10 * 30) / 1e6)
    _, by_bound = judge_pending(
        pending[1:],
        provider=FakeJudge(cost=None),
        cap_usd=5.0,
        cache_path=tmp_path / "b.jsonl",
        config=config,
    )
    assert by_bound.cost_source == {"bound": 1}
    assert by_bound.spent_usd == pytest.approx(request_cost_bound(pending[1], config))


def test_a_negative_budget_is_refused(config) -> None:
    with pytest.raises(ValueError, match="negative"):
        judge_pending([], provider=None, cap_usd=-1, cache_path=None, config=config)


def test_config_must_name_the_frozen_judge(tmp_path) -> None:
    from cogmembench.evaluators.judge_budget import JUDGE_CONFIG

    altered = tmp_path / "judge.yaml"
    altered.write_text(JUDGE_CONFIG.read_text().replace("openai/gpt-5.5", "openai/gpt-6"))
    with pytest.raises(ValueError, match="rule change"):
        load_judge_config(altered)


def _run(tmp_path: Path, run_id: str, **runner_kwargs) -> tuple[dict, Path]:
    scenarios = [
        generate_bitemporal_belief_revision(42, variants=1)[0],
        generate_recursive_investigation(42, variants=1)[0],
        generate_decision_lineage(42, variants=1)[0],
    ]
    path = tmp_path / "suite.jsonl"
    save_jsonl(path, scenarios)
    runner = CognitiveV2Runner(run_id=run_id, results_root=tmp_path / "results", **runner_kwargs)
    return runner.run(path), runner.evaluated_path


def test_judge_after_run_updates_rows_manifest_and_steering(tmp_path) -> None:
    manifest, evaluated = _run(tmp_path, "judged-run")
    args = SimpleNamespace(judge_budget_usd=0.25, judge_verdicts=[])
    manifest = cli_judge.judge_after_run(args, manifest, provider=FakeJudge())

    rows = [json.loads(line) for line in evaluated.read_text().splitlines()]
    outcome = [row for row in rows if row["valid"] and row["condition"] != "oracle-passive"]
    assert outcome and all("judged" in row["evaluation"] for row in outcome)
    assert all(
        "judged" not in row["evaluation"] for row in rows if row["condition"] == "oracle-passive"
    )
    judge = manifest["judge"]
    assert set(judge) == {
        "model", "prompt_version", "config_sha256", "cap_usd", "estimate", "spent_usd",
        "calls", "cached", "stopped", "trials_complete", "trials_incomplete",
        "unjudged_pairs", "ledger", "verdicts",
    }
    assert judge["cap_usd"] == 0.25 and judge["trials_complete"] == len(outcome)
    saved = json.loads((tmp_path / "results/raw/judged-run.manifest.json").read_text())
    assert saved["judge"] == judge
    ledger = json.loads(Path(judge["ledger"]).read_text())
    assert ledger["run_id"] == "judged-run"
    markdown = Path(manifest["artifacts"]["steering_markdown"]).read_text()
    assert "| Condition | Answer accuracy, judged | Answer accuracy, deterministic |" in markdown
    steering = json.loads(Path(manifest["artifacts"]["steering_json"]).read_text())
    family = steering["families"]["decision_lineage"]
    assert family["answer_accuracy_judged_by_condition"]["transcript"]["status"] == "complete"


def test_judge_after_run_judges_under_the_runs_scoring_version(tmp_path) -> None:
    manifest, evaluated = _run(tmp_path, "judged-v2", scoring_version="natural-v2")
    assert manifest["scoring_version"] == "natural-v2"
    args = SimpleNamespace(judge_budget_usd=0.25, judge_verdicts=[])
    manifest = cli_judge.judge_after_run(args, manifest, provider=FakeJudge())

    rows = [json.loads(line) for line in evaluated.read_text().splitlines()]
    blocks = [row["evaluation"]["judged"] for row in rows if "judged" in row["evaluation"]]
    assert blocks and {block["scoring_version"] for block in blocks} == {"natural-v2"}


def test_a_run_without_judge_flags_writes_no_judge_keys(tmp_path) -> None:
    manifest, evaluated = _run(tmp_path, "plain-run")
    rows = [json.loads(line) for line in evaluated.read_text().splitlines()]
    assert all("judged" not in row["evaluation"] for row in rows)
    assert "judge" not in manifest
    assert not (tmp_path / "results" / "judged").exists()
    markdown = Path(manifest["artifacts"]["steering_markdown"]).read_text()
    assert "not judged" in markdown


def test_run_options_parse_and_preflight_needs_a_key(monkeypatch) -> None:
    parser = cli.build_parser()
    args = parser.parse_args(
        ["run-cognitive-v2", "--scenarios", "x.jsonl", "--judge-budget-usd", "0.25",
         "--judge-verdicts", "a.jsonl", "--judge-verdicts", "b.jsonl"]
    )
    assert args.judge_budget_usd == 0.25 and args.judge_verdicts == ["a.jsonl", "b.jsonl"]
    assert parser.parse_args(["run-cognitive-v2", "--scenarios", "x"]).judge_budget_usd is None
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY"):
        cli_judge.preflight_run(args)
    cli_judge.preflight_run(SimpleNamespace(judge_budget_usd=0.0))
    cli_judge.preflight_run(SimpleNamespace(judge_budget_usd=None))
    with pytest.raises(SystemExit, match="negative"):
        cli_judge.preflight_run(SimpleNamespace(judge_budget_usd=-0.1))


def test_judge_command_from_records_is_free_and_complete(tmp_path, capsys) -> None:
    output = tmp_path / "scores.json"
    trials = f"{RUNS}"
    scenarios = f"{WORLDS},{NICKNAME_WORLDS}"
    code = cli.main(
        ["judge-cognitive-v2", "--trials", trials, "--scenarios", scenarios,
         "--budget-usd", "0", "--verdicts", str(VERDICTS), "--output", str(output),
         "--scoring-version", "natural-v2"]
    )
    assert code == 0
    document = json.loads(output.read_text())
    assert len(document["trials"]) == 54
    assert all(row["judged"]["complete"] for row in document["trials"])
    assert document["ledger"]["calls"] == 0

    # The committed verdicts in results/judged are reused without --verdicts.
    code = cli.main(
        ["judge-cognitive-v2", "--trials", trials, "--scenarios", scenarios,
         "--budget-usd", "0", "--output", str(output), "--scoring-version", "natural-v2"]
    )
    assert code == 0
    ledger = json.loads(output.read_text())["ledger"]
    assert ledger["unjudged_pairs"] == 0 and ledger["estimate"]["pending_pairs"] == 0

    code = cli.main(
        ["judge-cognitive-v2", "--trials", trials, "--scenarios", scenarios,
         "--budget-usd", "0", "--no-recorded-verdicts", "--output", str(output)]
    )
    assert code == 1
    assert json.loads(output.read_text())["ledger"]["unjudged_pairs"] == 59


def test_judge_command_with_a_run_id_rewrites_the_run(tmp_path, capsys) -> None:
    _run(tmp_path, "later")
    code = cli.main(
        ["judge-cognitive-v2", "--run-id", "later", "--results-root",
         str(tmp_path / "results"), "--budget-usd", "0"]
    )
    assert code == 0
    saved = json.loads((tmp_path / "results/raw/later.manifest.json").read_text())
    assert saved["judge"]["calls"] == 0
    assert (tmp_path / "results/judged/later-ledger.json").exists()


class BilledThenBroken:
    """Answers and bills, but the answer cannot be read."""

    model_id = JUDGE_MODEL

    def complete(self, messages, **kwargs):
        return ProviderResponse(content=None, cost_usd=0.02)


def test_a_billed_call_that_errors_is_counted(bank, config, tmp_path) -> None:
    verdicts, ledger = judge_pending(
        _pending(bank)[:2], provider=BilledThenBroken(), cap_usd=5.0,
        cache_path=tmp_path / "verdicts.jsonl", config=config,
    )
    assert verdicts == {} and ledger.stopped.startswith("error:")
    assert ledger.calls == 1 and ledger.spent_usd == pytest.approx(0.02)


def test_config_output_cap_must_match_the_judge_call(tmp_path) -> None:
    from cogmembench.evaluators.judge_budget import JUDGE_CONFIG
    from cogmembench.evaluators.judged import MAX_OUTPUT_TOKENS

    assert config_value(JUDGE_CONFIG) == MAX_OUTPUT_TOKENS
    altered = tmp_path / "judge.yaml"
    altered.write_text(
        JUDGE_CONFIG.read_text().replace("max_output_tokens: 1024", "max_output_tokens: 512")
    )
    with pytest.raises(ValueError, match="max_output_tokens"):
        load_judge_config(altered)


def config_value(path: Path) -> int:
    return int(load_judge_config(path)["judge"]["max_output_tokens"])


def test_judge_steps_reuse_the_committed_verdicts_by_default(tmp_path) -> None:
    extra = tmp_path / "more.jsonl"
    assert cli_judge._with_recorded([extra], SimpleNamespace()) == [
        cli_judge.RECORDED_VERDICTS, extra,
    ]
    assert cli_judge._with_recorded(
        [extra], SimpleNamespace(no_recorded_verdicts=True)
    ) == [extra]
    already = [cli_judge.RECORDED_VERDICTS]
    assert cli_judge._with_recorded(already, SimpleNamespace()) == already
    assert VERDICTS.parent == cli_judge.RECORDED_VERDICTS
    args = cli.build_parser().parse_args(
        ["run-cognitive-v2", "--scenarios", "x", "--no-recorded-verdicts"]
    )
    assert args.no_recorded_verdicts is True


def test_an_unknown_scoring_version_is_refused(bank) -> None:
    trials, scenarios = bank
    trial, scenario = match_scenarios(trials, scenarios)[0]
    with pytest.raises(ValueError, match="unknown scoring version"):
        judge_requests(trial, scenario, scoring_version="natural-v9")


def test_natural_v2_asks_the_same_questions_on_the_committed_bank(bank) -> None:
    # Scoring goes through trial_io.rescore, so every version in SCORING_VERSIONS is judged.
    # The committed answers parse identically under natural-v2 (docs/SCORING.md), so the
    # judge is asked exactly the same questions.
    trials, scenarios = bank
    for trial, scenario in match_scenarios(trials, scenarios):
        v1 = [
            request.key
            for request in judge_requests(trial, scenario, scoring_version="natural-v1")
        ]
        v2 = [
            request.key
            for request in judge_requests(trial, scenario, scoring_version="natural-v2")
        ]
        assert v1 == v2


def test_a_paid_step_without_recorded_verdicts_may_not_write_beside_them(tmp_path, bank) -> None:
    inside = cli_judge.RECORDED_VERDICTS / "verdicts-new.jsonl"
    with pytest.raises(SystemExit, match="no-recorded-verdicts"):
        cli_judge._refuse_shadow_cache(0.25, [], inside)
    cli_judge._refuse_shadow_cache(0.25, [cli_judge.RECORDED_VERDICTS], inside)
    cli_judge._refuse_shadow_cache(0.25, [], tmp_path / "verdicts.jsonl")
    cli_judge._refuse_shadow_cache(0.0, [], inside)
    with pytest.raises(SystemExit, match="no-recorded-verdicts"):
        cli_judge._judge(
            [], [], budget=0.25, verdict_paths=[], cache_path=inside, provider=NoCalls()
        )
    assert not inside.exists()
