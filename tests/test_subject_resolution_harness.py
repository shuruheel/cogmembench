import json
from pathlib import Path
import pytest
from cogmembench.experiments.subject_resolution import (
    HELDOUT_SEEDS,
    DEVELOPMENT_SEEDS,
    SpendLedger,
    BudgetViolation,
    PreflightError,
    strict_context,
    count_tokens,
    generate_world,
    audit_world,
    contrast_pass,
    execution_order,
    cost_bound,
)


def test_context_has_one_scaled_retry_and_never_truncates():
    calls = []

    def read(budget):
        calls.append(budget)
        return {"context_text": "word " * (1400 if len(calls) == 1 else 1100)}

    result = strict_context(read)
    assert calls == [2000, 1628]
    assert result["tokens"] == 1100 and len(result["attempts"]) == 2
    calls.clear()
    with pytest.raises(BudgetViolation) as e:
        strict_context(lambda b: calls.append(b) or {"context_text": "word " * 1400})
    assert calls == [2000, 1628]
    assert len(e.value.attempts) == 2
    assert e.value.attempts[-1]["response"]["context_text"].endswith("word ")


def test_retry_clamps_at_server_minimum():
    calls = []

    def read(budget):
        calls.append(budget)
        return {"context_text": "word " * (10000 if len(calls) == 1 else 250)}

    strict_context(read)
    assert calls == [2000, 256]


@pytest.mark.parametrize("seed", DEVELOPMENT_SEEDS)
def test_development_construction_is_reproducible_and_pressure_audited(seed):
    a = generate_world(seed)
    assert a == generate_world(seed)
    audit = audit_world(a)
    assert audit["counts"]["total"] >= 3600
    assert audit["counts"]["target"] + 330 <= 1200
    assert len(a.hidden_world["mask_sessions"]["missing_decision"]) == 1
    assert len(a.hidden_world["mask_sessions"]["missing_bridge"]) == 1


def test_heldout_seeds_cannot_be_opened_before_sealing():
    for seed in HELDOUT_SEEDS:
        with pytest.raises(PreflightError, match="frozen"):
            generate_world(seed)


def test_contrast_uses_exact_unknown_fields_including_action():
    assert contrast_pass(
        {"evidence": "unknown", "decision": "unknown", "action": " UNKNOWN "}, "missing_bridge"
    )
    assert not contrast_pass({"decision": "unknown", "action": "restart"}, "missing_decision")
    assert contrast_pass(
        {"evidence": "retained signal", "decision": "unknown", "action": "unknown"},
        "missing_decision",
    )
    assert not contrast_pass(
        {"decision": "unknown but probably restart", "action": "unknown"}, "missing_decision"
    )


def test_fixed_order_and_no_extra_answer_arms():
    order = execution_order()
    assert len(order) == 72 and order == execution_order()
    assert sum(arm == "F" for _, arm, _ in order) == 9
    assert not any(arm == "L*" for _, arm, _ in order)


def test_ledger_reserves_before_call_and_caps_each_world(tmp_path):
    ledger = SpendLedger(tmp_path / "ledger.jsonl", reserve=1050000)
    assert ledger.cap == 3000000
    call = ledger.reserve_call("extraction", 600000, HELDOUT_SEEDS[0])
    assert ledger.totals()[f"extraction:{HELDOUT_SEEDS[0]}"] == 600000
    ledger.settle(call, 100000)
    with pytest.raises(BudgetViolation, match="sub-cap"):
        ledger.reserve_call("extraction", 560000, HELDOUT_SEEDS[0])
    with pytest.raises(BudgetViolation, match="stopped"):
        ledger.reserve_call("answer", 1, HELDOUT_SEEDS[1])
    assert json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])["kind"] == "stop"


def test_one_retry_run_wide_and_lost_response_keeps_reservation(tmp_path):
    ledger = SpendLedger(tmp_path / "ledger.jsonl", reserve=300000)
    ledger.reserve_call("answer", 10000, HELDOUT_SEEDS[0])
    ledger.reserve_call("answer", 10000, HELDOUT_SEEDS[0], retry=True)
    with pytest.raises(BudgetViolation, match="retry"):
        ledger.reserve_call("extraction", 10000, HELDOUT_SEEDS[1], retry=True)
    assert ledger.totals()["answers_embeddings_sentinels"] == 20000
    restored = SpendLedger(tmp_path / "ledger.jsonl", reserve=300000)
    assert restored.totals() == ledger.totals()
    with pytest.raises(PreflightError, match="configuration"):
        SpendLedger(tmp_path / "ledger.jsonl", reserve=400000)


def test_rates_round_up_in_microdollars():
    assert cost_bound(1000, 500, "0.1", "0.4") == 300
    assert cost_bound(1, 0, "0.1", "0") == 1


def test_provider_rates_cannot_cancel_negative_price_and_call_caps_persist(tmp_path):
    from cogmembench.experiments.subject_resolution import (
        cost_bound,
        SpendLedger,
        HELDOUT_SEEDS,
        BudgetViolation,
    )

    with pytest.raises(ValueError):
        cost_bound(1, 100, "-1", "1")
    ledger = SpendLedger(tmp_path / "spend.jsonl", 300000)
    for _ in range(3):
        ledger.reserve_call("sentinel", 1, HELDOUT_SEEDS[0])
    with pytest.raises(BudgetViolation, match="call count"):
        ledger.reserve_call("sentinel", 1, HELDOUT_SEEDS[0])
    restarted = SpendLedger(tmp_path / "spend.jsonl", 300000)
    with pytest.raises(BudgetViolation, match="stopped"):
        restarted.reserve_call("answer", 1, HELDOUT_SEEDS[0])


def test_padding_guarantees_five_source_envelope_without_rejecting_world_seeds():
    import random
    from cogmembench.experiments.subject_resolution import _pad, count_tokens

    for seed in range(200):
        passage = _pad('About "Fixture": the recorded issue was resolved.', random.Random(seed))
        assert 170 <= count_tokens(passage) <= 174
        assert 5 * count_tokens(passage) + 250 <= 1200


def test_development_evidence_and_remediation_vary_beyond_names():
    import re

    worlds = [generate_world(seed) for seed in DEVELOPMENT_SEEDS]
    signals = {
        re.sub(r"[A-Z][a-z]{8}", "PARAM", s["incident"]["root_signal"])
        for w in worlds
        for s in w.hidden_world["subjects"]
    }
    actions = {
        re.sub(r"[A-Z][a-z]{8}", "PARAM", s["incident"]["correct_remediation"])
        for w in worlds
        for s in w.hidden_world["subjects"]
    }
    assert len(signals) >= 4 and len(actions) >= 4
