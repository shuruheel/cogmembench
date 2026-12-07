import pytest
from cogmembench.experiments.subject_resolution import (
    SpendLedger,
    HELDOUT_SEEDS,
    PreflightError,
    BudgetViolation,
)
from cogmembench.experiments.subject_gateway import MeteredGateway


def gateway(tmp_path, send):
    config = {
        "world": HELDOUT_SEEDS[0],
        "phase": "extraction",
        "models": {
            "fixture": {
                "max_output_tokens": 100,
                "max_input_tokens": 10000,
                "framing_token_allowance": 128,
                "input_per_million": "1",
                "output_per_million": "2",
            }
        },
    }
    ledger = SpendLedger(tmp_path / "spend.jsonl", 300000)
    return MeteredGateway(config, ledger, tmp_path / "trace.jsonl", send)


def test_gateway_reserves_before_dispatch_and_settles_actual(tmp_path):
    def send(path, body):
        assert g.ledger.totals()[f"extraction:{HELDOUT_SEEDS[0]}"] > 100
        return {"usage": {"prompt_tokens": 50, "completion_tokens": 20}, "choices": []}

    g = gateway(tmp_path, send)
    g.dispatch("/v1/chat/completions", {"model": "fixture", "max_tokens": 100, "messages": []})
    assert g.ledger.totals()[f"extraction:{HELDOUT_SEEDS[0]}"] == 90


def test_unknown_model_and_unbounded_request_never_reach_provider(tmp_path):
    for i, body in enumerate(
        (
            {"model": "other", "max_tokens": 1},
            {"model": "fixture"},
            {"model": "fixture", "max_tokens": 101},
            {"model": "fixture", "max_tokens": 1, "stream": True},
        )
    ):
        g = gateway(tmp_path / str(i), lambda *a: pytest.fail("provider reached"))
        with pytest.raises(PreflightError):
            g.dispatch("/v1/chat/completions", body)
    assert g.ledger.totals() == {}


def test_failure_stops_automatic_retries_and_keeps_charge(tmp_path):
    def fail(*a):
        raise TimeoutError()

    g = gateway(tmp_path, fail)
    body = {"model": "fixture", "max_tokens": 100}
    with pytest.raises(TimeoutError):
        g.dispatch("/v1/chat/completions", body)
    assert g.ledger.totals()[f"extraction:{HELDOUT_SEEDS[0]}"] > 0
    with pytest.raises(BudgetViolation):
        g.dispatch("/v1/chat/completions", body)


def test_write_embeddings_are_extraction_spend_and_read_arms_reuse_vector(tmp_path):
    calls = []

    def send(path, body):
        calls.append((path, body))
        return {"usage": {"prompt_tokens": 7}, "data": [{"embedding": [0.1, 0.2, 0.3]}]}

    g = gateway(tmp_path, send)
    body = {"model": "fixture", "input": "original nickname question"}
    first = g.dispatch("/v1/embeddings", body)
    assert g.ledger.totals() == {f"extraction:{HELDOUT_SEEDS[0]}": 7}
    g.config["phase"] = "read"
    assert g.dispatch("/v1/embeddings", body) == first
    assert len(calls) == 1
    g.ledger.stop("fixture stop")
    restarted = gateway(tmp_path, lambda *a: pytest.fail("provider reached"))
    with pytest.raises(BudgetViolation, match="stopped"):
        restarted.dispatch("/v1/embeddings", body)


def test_world_and_phase_refusals_persist_across_gateway_restart(tmp_path):
    g = gateway(tmp_path, lambda *a: pytest.fail("provider reached"))
    with pytest.raises(PreflightError, match="world"):
        g.dispatch(
            "/v1/chat/completions",
            {"model": "fixture", "max_tokens": 10, "_experiment_world": HELDOUT_SEEDS[1]},
        )
    restarted = gateway(tmp_path, lambda *a: pytest.fail("provider reached"))
    with pytest.raises(BudgetViolation, match="stopped"):
        restarted.dispatch("/v1/chat/completions", {"model": "fixture", "max_tokens": 10})
    assert any(r["kind"] == "stop" for r in restarted.ledger.rows)


def test_answer_routing_metadata_is_not_sent_upstream(tmp_path):
    sent = []
    g = gateway(
        tmp_path,
        lambda p, b: sent.append(b) or {"usage": {"prompt_tokens": 1, "completion_tokens": 1}},
    )
    g.config["phase"] = "answer"
    g.dispatch(
        "/v1/chat/completions",
        {
            "model": "fixture",
            "max_tokens": 10,
            "_experiment_world": HELDOUT_SEEDS[1],
            "_experiment_phase": "answer",
        },
    )
    assert all(not k.startswith("_experiment") for k in sent[0])
    assert g.ledger.totals() == {"answers_embeddings_sentinels": 3}


def test_gateway_prices_and_bounds_include_frozen_provider_routing(tmp_path):
    seen = []
    g = gateway(tmp_path, lambda path, body: seen.append(body) or {
        "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "choices": []})
    policy = {"only": ["fixture"], "allow_fallbacks": False,
              "max_price": {"prompt": 1, "completion": 2}}
    g.config["models"]["fixture"]["provider_preferences"] = policy
    g.dispatch("/v1/chat/completions", {"model": "fixture", "max_tokens": 10,
               "provider": {"allow_fallbacks": True}})
    assert seen[0]["provider"] == policy
