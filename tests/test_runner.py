from __future__ import annotations

import json

from cogmembench.runners import BenchmarkRunner
from cogmembench.scenarios.generators import generate_suite
from cogmembench.scenarios.schema import save_jsonl


def test_checkpoint_resume_does_not_duplicate_trials(tmp_path, monkeypatch):
    scenarios = generate_suite("smoke", 7, 1, [42], 8)[:1]
    path = tmp_path / "one.jsonl"
    save_jsonl(path, scenarios)
    run_id = "pytest-resume"
    results = tmp_path / "results"
    runner = BenchmarkRunner(scale="smoke", model="deterministic-v1", conditions=["stateless", "flat"], backend="reference", base_seed=7, run_id=run_id, results_root=results)
    runner.run(path)
    raw = results / "raw" / f"{run_id}.jsonl"
    before = raw.read_text().splitlines()
    BenchmarkRunner(scale="smoke", model="deterministic-v1", conditions=["stateless", "flat"], backend="reference", base_seed=7, run_id=run_id, resume=True, results_root=results).run(path)
    after = raw.read_text().splitlines()
    assert len(before) == len(after) == 2


def test_provider_failure_is_preserved_per_trial(tmp_path, monkeypatch):
    class FailProvider:
        model_id = "fail"

        def complete(self, *args, **kwargs):
            raise RuntimeError("synthetic provider outage")

    scenarios = generate_suite("smoke", 8, 1, [42], 8)[:1]
    path = tmp_path / "failure.jsonl"
    save_jsonl(path, scenarios)
    results = tmp_path / "results"
    runner = BenchmarkRunner(scale="smoke", model="deterministic-v1", conditions=["stateless"], backend="reference", base_seed=8, run_id="pytest-failure", results_root=results)
    monkeypatch.setattr(runner, "_provider", lambda: (FailProvider(), "test-failure"))
    runner.run(path)
    raw = results / "raw" / "pytest-failure.jsonl"
    row = json.loads(raw.read_text().splitlines()[-1])
    assert not row["valid"]
    assert "synthetic provider outage" in row["error"]

    recovered = BenchmarkRunner(
        scale="smoke",
        model="deterministic-v1",
        conditions=["stateless"],
        backend="reference",
        base_seed=8,
        run_id="pytest-failure",
        resume=True,
        results_root=results,
    )
    recovered.run(path)
    attempts = [json.loads(line) for line in raw.read_text().splitlines()]
    assert len(attempts) == 2
    assert attempts[-1]["valid"]
