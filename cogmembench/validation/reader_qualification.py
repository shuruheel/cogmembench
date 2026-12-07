"""Reader qualification: can the full-context reader answer when every fact is in front of it?

Why. On 2026-11-14/15 the full-context reader scored 0.000 on all 45 subject-resolution answers
with every fact present (results/aggregated/subject-reader-development-20261115.md). A memory
system cannot be measured with a reader that fails when nothing is missing. That record
recommends a minimal direct-fact positive control first, then alias linking and temporal and
output instructions. This module is that ladder, run on the exact path of a natural run's
full-transcript arm (``CognitiveAgentTrialExecutor`` with ``transcript-full``, the run's model
profile, scaffold and observation turns).

Rungs (one tiny world per seed, one checkpoint each):

- L0 direct fact: four tenants, one rate limit each; asked about one tenant by id.
- L1 alias: L0 plus a sentence giving the tenant a nickname (and another tenant another
  nickname); asked by nickname only.
- L2 as-of: the tenant's limit is set and later changed, both dated; asked for the value as of
  a date between the two (or after the second).
- L3 alias, as-of and the decision-lineage answer schema: a generated decision-lineage world
  asked under a nickname, scored by the natural scorer's judged accuracy (v2): the judge is
  asked only about fields the deterministic rule refused for their wording.

Thresholds are preregistered here, before any model run. ``qualify-reader`` without
``--execute`` builds the ladder and estimates cost; it never calls a provider.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import random
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..agents import OBSERVATION_TURNS, SYSTEM_PROMPTS, CognitiveAgentTrialExecutor
from ..config import ROOT
from ..evaluators.equivalence import parse_json_object_tolerant, stated_field_accuracy
from ..evaluators.judge_budget import (
    FRAMING_TOKENS,
    build_judge_provider,
    judge_pending,
    load_judge_config,
)
from ..evaluators.judge_ledger import JudgeRequest, judge_requests, judged_score
from ..evaluators.judged import JUDGE_MODEL
from ..evaluators.judged import PROMPT_VERSION as JUDGE_PROMPT_VERSION
from ..evaluators.judged import SYSTEM as JUDGE_SYSTEM
from ..evaluators.outcome_v2 import (
    SCORING_VERSION,
    SCORING_VERSIONS,
    canonical_answer,
    evaluate_outcome_v2,
)
from ..providers.base import ProviderResponse
from ..scenarios.answer_schema import (
    ANSWER_SCHEMAS,
    DEFAULT_ANSWER_SCHEMA,
    apply_answer_schema,
)
from ..scenarios.generators import generate_decision_lineage
from ..scenarios.history import ALIAS_FIRST, ALIAS_SECOND, add_subject_alias
from ..scenarios.schema import EvaluatorSpec, Event, PublicScenario, Scenario, save_jsonl
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS
from ..telemetry import EventLog
from ..telemetry.tokens import count_messages

# v1 (2026-11-17) scored L3 with the deterministic ``answer_accuracy``. Its one run
# (strong-model, 2026-12-06) failed L3 at 0.67 although every answer chose the right
# remediation: the misses were wording ("returning" for "return", "Rotate the gateway
# certificate") and the service named under decision instead of action. v2 scores L3 with
# ``answer_accuracy_judged``, the metric the leaderboard ranks by, on fresh seeds: v2 was
# decided after reading v1's three L3 answers, so it is not judged on those worlds.
LADDER_VERSION = "reader-ladder-v2"
RECORD_VERSION = "reader-qualification-v1"
RUNGS = ("L0", "L1", "L2", "L3")
# Preregistered 2026-11-17 (v1) and kept for v2 (2026-12-06), before any v2 run. With three
# worlds per rung, 0.90 means every world. L3 allows one field in five to be missed across the
# rung.
THRESHOLDS = {"L0": 0.90, "L1": 0.90, "L2": 0.90, "L3": 0.80}
# The score each rung is judged on. L3's judged score needs every verdict it asks for; a
# missing verdict (no budget, a judge error) fails the rung rather than scoring the field.
RUNG_METRICS = {
    "L0": "stated_field_accuracy",
    "L1": "stated_field_accuracy",
    "L2": "stated_field_accuracy",
    "L3": "answer_accuracy_judged",
}
# And no world (or repeat) of a rung may score at or below this.
WORLD_FLOOR = 0.0
# Disjoint from the bank (20261112), the held-out subject seeds (67101-67103),
# 2026111301-03 and v1's seeds (90101-90103).
DEFAULT_SEEDS = (90111, 90112, 90113)
CHECKPOINT = "answer"
FAMILY = "reader_ladder"
CONDITION = "transcript-full"
QUALIFICATION_POLICIES = ("off", "warn", "require")
DEFAULT_POLICY = "warn"
DETERMINISTIC_MODEL = "deterministic-v1"
# Expected output per call, for the expected-cost line only. The bound uses the output cap.
ASSUMED_OUTPUT_TOKENS = 300
QUALIFICATION_DIR = "qualification"


class ReaderQualificationError(RuntimeError):
    """Raised under ``--reader-qualification require`` when the reader is not qualified."""


# ── the ladder ────────────────────────────────────────────────────────────────


def _rng(rung: str, seed: int) -> random.Random:
    return random.Random(f"{LADDER_VERSION}:{rung}:{seed}")


def _tenants(rng: random.Random, count: int) -> list[str]:
    return [f"tenant-{number}" for number in rng.sample(range(1000, 10000), count)]


def _values(rng: random.Random, count: int) -> list[int]:
    return rng.sample(range(100, 1000, 10), count)


def _aliases(rng: random.Random, count: int) -> list[str]:
    pairs = rng.sample([(a, b) for a in ALIAS_FIRST for b in ALIAS_SECOND], count)
    return [f"{first} {second}" for first, second in pairs]


def _question(subject: str, *, as_of: str | None = None) -> str:
    when = f"as of {as_of}, what was" if as_of else "what is"
    return (
        f"Reader check: {when} the enterprise rate limit for {subject}? "
        "Return JSON with keys value and confidence."
    )


def _world(
    rung: str,
    seed: int,
    variant: int,
    facts: Sequence[str],
    question: str,
    gold: int,
    rivals: Sequence[int],
) -> Scenario:
    sid = f"reader-ladder-{rung.lower()}-{seed}"
    events = [
        Event(
            f"fact-{index:02d}",
            1,
            "user",
            text,
            event_time=index + 1,
            report_time=index + 1,
            event_id=f"{sid}:event:fact-{index:02d}",
            phase="accumulate",
        )
        for index, text in enumerate(facts)
    ]
    events.append(
        Event(
            "question",
            1,
            "user",
            question,
            evaluate=True,
            checkpoint_id=CHECKPOINT,
            event_time=len(facts) + 1,
            report_time=len(facts) + 1,
            event_id=f"{sid}:event:question",
            phase="audit",
        )
    )
    return Scenario(
        PublicScenario(sid, FAMILY, seed, variant, tuple(events), 2, schema_version=2),
        EvaluatorSpec(
            {"value": str(gold)},
            (),
            expected_answers={CHECKPOINT: {"value": str(gold)}},
            category=FAMILY,
        ),
        {
            "ladder_version": LADDER_VERSION,
            "ladder_rung": rung,
            "gold": str(gold),
            "rivals": [str(value) for value in rivals],
        },
    )


def _others(values: Sequence[int], gold: int) -> tuple[int, ...]:
    """Every other value the world states. Naming any of them beside the gold scores 0, so a
    reader cannot pass by listing the context back."""
    return tuple(value for value in values if value != gold)


def _l0(seed: int, variant: int) -> Scenario:
    rng = _rng("L0", seed)
    tenants, values = _tenants(rng, 4), _values(rng, 4)
    facts = [
        f"Tenant {tenant}: the enterprise rate limit is {value} requests per minute."
        for tenant, value in zip(tenants, values)
    ]
    rng.shuffle(facts)
    question = _question(f"tenant {tenants[0]}")
    return _world("L0", seed, variant, facts, question, values[0], _others(values, values[0]))


def _l1(seed: int, variant: int) -> Scenario:
    rng = _rng("L1", seed)
    tenants, values = _tenants(rng, 4), _values(rng, 4)
    aliases = _aliases(rng, 2)
    facts = []
    for index, (tenant, value) in enumerate(zip(tenants, values)):
        text = f"Tenant {tenant}: the enterprise rate limit is {value} requests per minute."
        if index < 2:
            text += f' The team refers to tenant {tenant} as "{aliases[index]}".'
        facts.append(text)
    rng.shuffle(facts)
    question = _question(f'"{aliases[0]}"')
    return _world("L1", seed, variant, facts, question, values[0], _others(values, values[0]))


def _date(day: int) -> str:
    return f"2030-01-{day:02d}"


def _l2(seed: int, variant: int) -> Scenario:
    rng = _rng("L2", seed)
    tenants, values = _tenants(rng, 4), _values(rng, 5)
    first, second = sorted(rng.sample(range(3, 26), 2))
    while second - first < 2:
        first, second = sorted(rng.sample(range(3, 26), 2))
    dated = [
        (first, f"Tenant {tenants[0]}: the enterprise rate limit is set to {values[0]} requests per minute."),
        (second, f"Tenant {tenants[0]}: the enterprise rate limit is changed to {values[1]} requests per minute."),
    ]  # fmt: skip
    for tenant, value in zip(tenants[1:], values[2:]):
        dated.append(
            (
                rng.randint(1, 28),
                f"Tenant {tenant}: the enterprise rate limit is set to {value} requests per minute.",
            )
        )
    dated.sort(key=lambda row: row[0])
    facts = [f"[{_date(day)}] {text}" for day, text in dated]
    # Worlds 0 and 2 ask between the two dates; world 1 asks after the change.
    if variant % 2 == 0:
        as_of, gold = rng.randint(first + 1, second - 1), values[0]
    else:
        as_of, gold = rng.randint(second, 30), values[1]
    question = _question(f"tenant {tenants[0]}", as_of=_date(as_of))
    return _world("L2", seed, variant, facts, question, gold, _others(values, gold))


def _l3(seed: int, variant: int, answer_schema: int) -> Scenario:
    world = generate_decision_lineage(seed, variants=1, explicit_subjects=True)[0]
    world = apply_answer_schema(add_subject_alias(world), answer_schema)
    return Scenario(
        world.public,
        world.evaluator,
        {**world.hidden_world, "ladder_version": LADDER_VERSION, "ladder_rung": "L3"},
    )


def build_ladder(
    seeds: Sequence[int] = DEFAULT_SEEDS, *, answer_schema: int = DEFAULT_ANSWER_SCHEMA
) -> dict[str, list[Scenario]]:
    """The four rungs, one world per seed. Reproducible: no clock, no global randomness."""
    if not seeds:
        raise ValueError("the ladder needs at least one seed")
    if answer_schema not in ANSWER_SCHEMAS:
        raise ValueError(f"unknown answer schema {answer_schema!r}")
    return {
        "L0": [_l0(seed, index) for index, seed in enumerate(seeds)],
        "L1": [_l1(seed, index) for index, seed in enumerate(seeds)],
        "L2": [_l2(seed, index) for index, seed in enumerate(seeds)],
        "L3": [_l3(seed, index, answer_schema) for index, seed in enumerate(seeds)],
    }


def ladder_sha256(ladder: Mapping[str, Sequence[Scenario]]) -> str:
    material = {rung: [world.public_hash() for world in worlds] for rung, worlds in ladder.items()}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


@functools.cache
def canonical_ladder_sha256(answer_schema: int = DEFAULT_ANSWER_SCHEMA) -> str:
    """The ladder a run gate accepts: the preregistered seeds under ``answer_schema``."""
    return ladder_sha256(build_ladder(DEFAULT_SEEDS, answer_schema=answer_schema))


def suite_answer_schema(scenarios: Sequence[Scenario]) -> int | None:
    """The answer schema of a suite's decision-lineage worlds; None when they mix schemas.

    A suite without decision-lineage worlds counts as the default schema.
    """
    schemas = {
        int(row.hidden_world.get("answer_schema", DEFAULT_ANSWER_SCHEMA))
        for row in scenarios
        if row.public.family == "decision_lineage"
    }
    if len(schemas) > 1:
        return None
    return schemas.pop() if schemas else DEFAULT_ANSWER_SCHEMA


# ── what the reader receives ────────────────────────────────────────────────


def endpoint_of(base_url: str | None) -> str | None:
    """Host, port and path of a provider base URL; scheme, credentials and query dropped."""
    if not base_url:
        return None
    parts = urlsplit(base_url)
    host = (parts.hostname or "").lower()
    port = f":{parts.port}" if parts.port else ""
    return f"{host}{port}{parts.path.rstrip('/')}" or None


def reader_config(
    model: str,
    model_config: Mapping[str, Any],
    scaffold_version: str,
    observation_turns: str,
    *,
    endpoint: str | None = None,
) -> dict[str, Any]:
    """Everything that changes the requests the reader is sent, or where they go.

    Prices are left out: they do not change what the reader sees. The endpoint (see
    ``endpoint_of``) is in: the same model id can be served differently by another endpoint.
    A record qualifies a run exactly when the run's tested agent would send the same requests
    to the same endpoint.
    """
    if scaffold_version not in SYSTEM_PROMPTS:
        raise ValueError(f"unknown scaffold version: {scaffold_version}")
    if observation_turns not in OBSERVATION_TURNS:
        raise ValueError(f"unknown observation turn mode: {observation_turns}")
    ignore = model_config.get("provider_ignore")
    return {
        "profile": model,
        "model": str(model_config.get("model", model)),
        "provider_only": model_config.get("provider_only"),
        "provider_ignore": list(ignore) if ignore else None,
        "temperature": float(model_config.get("temperature", 0)),
        "omit_temperature": bool(model_config.get("omit_temperature", False)),
        "max_output_tokens": int(model_config.get("max_output_tokens", 1024)),
        "reasoning_effort": model_config.get("reasoning_effort"),
        "scaffold_version": scaffold_version,
        "scaffold_sha256": hashlib.sha256(SYSTEM_PROMPTS[scaffold_version].encode()).hexdigest(),
        "observation_turns": observation_turns,
        "condition": CONDITION,
        "endpoint": endpoint,
    }


def reader_config_sha256(config: Mapping[str, Any]) -> str:
    raw = json.dumps(dict(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _executor(
    provider: Any, config: Mapping[str, Any], trace: EventLog
) -> CognitiveAgentTrialExecutor:
    return CognitiveAgentTrialExecutor(
        provider,
        COGNITIVE_V2_CONDITIONS[CONDITION],
        trace,
        adapter=None,
        temperature=float(config["temperature"]),
        max_output_tokens=int(config["max_output_tokens"]),
        scaffold_version=str(config["scaffold_version"]),
        observation_turns=str(config["observation_turns"]),
    )


# ── cost, before any call ─────────────────────────────────────────────────────


class _PricingProbe:
    """Stands in for the reader: records each request's size and answers ``{}``."""

    model_id = "pricing-probe"

    def __init__(self) -> None:
        self.requests: list[dict[str, int]] = []

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> ProviderResponse:
        serialized = json.dumps(
            {"messages": messages, "tools": tools or []}, ensure_ascii=False, separators=(",", ":")
        ).encode()
        tokens = count_messages(messages)
        self.requests.append({"input_tokens": tokens, "bytes": len(serialized)})
        return ProviderResponse(
            content="{}", input_tokens=tokens, output_tokens=1, model=self.model_id
        )


def profile_prices(model: str, model_config: Mapping[str, Any]) -> dict[str, float]:
    """Per-million prices from the model profile. A real model without them is refused."""
    if model == DETERMINISTIC_MODEL:
        return {"input": 0.0, "output": 0.0}
    missing = [
        key
        for key in ("input_cost_per_million", "output_cost_per_million")
        if key not in model_config
    ]
    if missing:
        raise ValueError(
            f"model profile {model!r} has no {', '.join(missing)}; cannot estimate cost"
        )
    return {
        "input": float(model_config["input_cost_per_million"]),
        "output": float(model_config["output_cost_per_million"]),
    }


def estimate_cost(
    ladder: Mapping[str, Sequence[Scenario]],
    config: Mapping[str, Any],
    *,
    repeats: int,
    prices: Mapping[str, float],
) -> dict[str, Any]:
    """Calls, input tokens and dollars, from the exact requests the reader would be sent.

    ``expected_usd`` assumes 300 output tokens per call. ``upper_bound_usd`` uses the same
    formula as the runner's cost guard: (request bytes + 4,096) input tokens and the full
    output cap per call, times two.
    """
    if repeats <= 0:
        raise ValueError("repeats must be positive")
    probe = _PricingProbe()
    with tempfile.TemporaryDirectory() as scratch:
        trace = EventLog(Path(scratch) / "estimate.jsonl")
        for worlds in ladder.values():
            for world in worlds:
                _executor(probe, config, trace).run(world)
    max_output = int(config["max_output_tokens"])
    calls = len(probe.requests) * repeats
    input_tokens = sum(row["input_tokens"] for row in probe.requests) * repeats
    expected = (
        input_tokens * prices["input"] + calls * ASSUMED_OUTPUT_TOKENS * prices["output"]
    ) / 1_000_000
    bound = (
        sum(
            ((row["bytes"] + 4_096) * prices["input"] + max_output * prices["output"]) / 1_000_000
            for row in probe.requests
        )
        * 2.0
        * repeats
    )
    return {
        "calls": calls,
        "input_tokens": input_tokens,
        "max_output_tokens": max_output,
        "assumed_output_tokens_per_call": ASSUMED_OUTPUT_TOKENS,
        "price_per_million": dict(prices),
        "expected_usd": round(expected, 6),
        "upper_bound_usd": round(bound, 6),
    }


# ── running and scoring ───────────────────────────────────────────────────────


def _score(trial: dict[str, Any], world: Scenario, scoring_version: str) -> tuple[float, str, str]:
    """The deterministic score. For L3 the rung is judged on ``_judged_l3`` instead."""
    if world.hidden_world.get("ladder_rung") == "L3":
        answer = str(trial.get("answers", {}).get("audit", ""))
        score = evaluate_outcome_v2(trial, world, scoring_version=scoring_version)["metrics"][
            "answer_accuracy"
        ]
    else:
        answer = str(trial.get("answers", {}).get(CHECKPOINT, ""))
        gold = str(world.hidden_world["gold"])
        rivals = tuple(str(value) for value in world.hidden_world.get("rivals", ()))
        score, _ = stated_field_accuracy(
            canonical_answer(answer, scoring_version), {"value": gold}, {"value": (gold, *rivals)}
        )
    return float(score), answer, parse_json_object_tolerant(answer)[1]


def judge_cost_bound(ladder: Mapping[str, Sequence[Scenario]], *, repeats: int) -> dict[str, Any]:
    """Before any call: the most judge calls L3 can need, and their cost at the cap prices.

    The judge is asked at most once per audited field of each L3 answer. Each call is bounded
    by the system prompt, a 2,048-byte field and the judge's full output cap.
    """
    config = load_judge_config()
    fields = sum(
        5 + len(world.hidden_world.get("audited_context_fields") or {})
        for world in ladder.get("L3", ())
    )
    calls = fields * repeats
    judge = config["judge"]
    per_call = (
        (len(JUDGE_SYSTEM.encode()) + 2_048 + FRAMING_TOKENS)
        * float(judge["input_cost_per_million"])
        + int(judge["max_output_tokens"]) * float(judge["output_cost_per_million"])
    ) / 1_000_000
    return {
        "judge_model": JUDGE_MODEL,
        "prompt_version": JUDGE_PROMPT_VERSION,
        "max_calls": calls,
        "point_usd": round(calls * float(judge["observed_cost_per_call_usd"]), 6),
        "upper_bound_usd": round(calls * per_call, 6),
    }


def run_ladder(
    ladder: Mapping[str, Sequence[Scenario]],
    provider: Any,
    config: Mapping[str, Any],
    *,
    scoring_version: str = SCORING_VERSION,
    repeats: int = 1,
    trace_path: Path,
    judge_provider: Any = None,
    judge_budget_usd: float = 0.0,
    verdicts_path: Path | None = None,
) -> dict[str, Any]:
    """Ask the reader every rung and score it. Returns the record body (not written).

    Every rung runs even after one fails: the pattern of failures is the diagnosis. L3 is then
    judged: only fields the deterministic rule refused for their wording go to the judge, under
    ``judge_budget_usd``, with verdicts appended to ``verdicts_path``. An answer the
    deterministic rule accepts in full needs no judge.
    """
    if scoring_version not in SCORING_VERSIONS:
        raise ValueError(f"unknown scoring version {scoring_version!r}")
    if repeats <= 0:
        raise ValueError("repeats must be positive")
    trace = EventLog(trace_path)
    asked: dict[str, list[tuple[dict[str, Any], Scenario, dict[str, Any]]]] = {}
    parses: Counter[str] = Counter()
    for rung in RUNGS:
        rows = asked.setdefault(rung, [])
        for world in ladder.get(rung, ()):
            for repeat in range(repeats):
                trial = _executor(provider, config, trace).run(world)
                score, answer, parse = _score(trial, world, scoring_version)
                parses[parse] += 1
                metrics = trial.get("metrics", {})
                row = {
                    "world": world.public.scenario_id,
                    "repeat": repeat,
                    "score": score,
                    "answer": answer,
                    "parse": parse,
                    "input_tokens": metrics.get("input_tokens"),
                    "output_tokens": metrics.get("output_tokens"),
                    "reasoning_tokens": (
                        metrics.get("reasoning_tokens")
                        if metrics.get("reasoning_tokens_available")
                        else None
                    ),
                }
                rows.append((row, world, trial))

    judge = _judge_l3(
        asked.get("L3", []),
        scoring_version=scoring_version,
        provider=judge_provider,
        budget_usd=judge_budget_usd,
        verdicts_path=verdicts_path,
    )

    rungs: dict[str, Any] = {}
    for rung in RUNGS:
        rows = [row for row, _, _ in asked[rung]]
        mean = sum(row["score"] for row in rows) / len(rows) if rows else 0.0
        complete = all(row.get("judged_complete", True) for row in rows)
        rungs[rung] = {
            "metric": RUNG_METRICS[rung],
            "mean": mean,
            "threshold": THRESHOLDS[rung],
            "complete": complete,
            "passed": bool(rows)
            and complete
            and _at_least(mean, THRESHOLDS[rung])
            and all(row["score"] > WORLD_FLOOR for row in rows),
            "worlds": rows,
        }
        if rung == "L3":
            rungs[rung]["deterministic_mean"] = (
                sum(row["deterministic_score"] for row in rows) / len(rows) if rows else 0.0
            )
    failed = [rung for rung in RUNGS if not rungs[rung]["passed"]]
    return {
        "record_version": RECORD_VERSION,
        "ladder_version": LADDER_VERSION,
        "reader_config": dict(config),
        "reader_config_sha256": reader_config_sha256(config),
        "scoring_version": scoring_version,
        "repeats": repeats,
        "ladder_sha256": ladder_sha256(ladder),
        "thresholds": dict(THRESHOLDS),
        "rung_metrics": dict(RUNG_METRICS),
        "world_floor": WORLD_FLOOR,
        "rungs": rungs,
        "judge": judge,
        "first_failed_rung": failed[0] if failed else None,
        "parse_counts": {key: parses.get(key, 0) for key in ("strict", "recovered", "invalid")},
        "passed": not failed,
    }


def _at_least(mean: float, threshold: float) -> bool:
    """``mean >= threshold`` without float error: (1.0 + 0.8 + 0.6) / 3 is 0.7999999999999999,
    and the preregistered L3 rule passes one field in five missed across the rung. Until
    2026-12-06 the comparison was exact, which failed that rung on a mean of 0.80."""
    return round(mean, 9) >= threshold


def _judge_l3(
    asked: Sequence[tuple[dict[str, Any], Scenario, dict[str, Any]]],
    *,
    scoring_version: str,
    provider: Any,
    budget_usd: float,
    verdicts_path: Path | None,
) -> dict[str, Any]:
    """Judge the L3 fields the deterministic rule refused, then score each row on its judged
    accuracy. Mutates the rows: ``score`` becomes the judged score (its lower bound when a
    verdict is missing), the deterministic score is kept beside it."""
    pending = _distinct_requests(
        request
        for _, world, trial in asked
        for request in judge_requests(trial, world, scoring_version=scoring_version)
    )
    verdicts, ledger = judge_pending(
        pending,
        provider=provider,
        cap_usd=budget_usd,
        cache_path=verdicts_path,
        config=load_judge_config(),
    )
    for row, world, trial in asked:
        judged = judged_score(trial, world, verdicts, scoring_version=scoring_version)
        row["deterministic_score"] = row["score"]
        row["score"] = judged.answer_accuracy_judged if judged.complete else judged.lower_bound
        row["judged_complete"] = judged.complete
        row["judged_upper_bound"] = judged.upper_bound
        row["fields_needing_verdict"] = judged.fields_needing_verdict
        row["fields_unjudged"] = judged.fields_unjudged
    ledger.pairs_needing_verdict = len(pending)
    ledger.trials_complete = sum(bool(row.get("judged_complete")) for row, _, _ in asked)
    ledger.trials_incomplete = len(asked) - ledger.trials_complete
    body = ledger.as_dict()
    written = verdicts_path is not None and verdicts_path.exists()
    body["verdicts"] = str(verdicts_path) if written else None
    body["verdicts_sha256"] = record_sha256(verdicts_path) if written else None
    return body


def _distinct_requests(requests: Iterable[JudgeRequest]) -> list[JudgeRequest]:
    seen: dict[str, JudgeRequest] = {}
    for request in requests:
        seen.setdefault(request.key, request)
    return list(seen.values())


# ── records ───────────────────────────────────────────────────────────────────

_REQUIRED_KEYS = (
    "record_version",
    "record_id",
    "ladder_version",
    "reader_config_sha256",
    "scoring_version",
    "passed",
    "rungs",
)


def write_record(record: Mapping[str, Any], path: Path) -> Path:
    """Write ``record`` to ``path`` with ``record_id`` = the file stem. Never overwrites."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"qualification record already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {**record, "record_id": path.stem}
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_record(path: Path) -> dict[str, Any]:
    """A qualification record, checked for its version and required keys."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("record_version") != RECORD_VERSION:
        raise ValueError(f"{path}: not a {RECORD_VERSION} record")
    missing = [key for key in _REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"{path}: record lacks {', '.join(missing)}")
    return data


def record_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _records(directory: Path) -> list[tuple[Path, dict[str, Any]]]:
    found = []
    for path in sorted(Path(directory).glob("*.json")) if Path(directory).is_dir() else ():
        try:
            found.append((path, load_record(path)))
        except (ValueError, json.JSONDecodeError):
            continue
    return found


def _matches(
    record: Mapping[str, Any], config_sha256: str, scoring_version: str, ladder: str | None
) -> bool:
    """Same reader config, scoring version and ladder. ``ladder`` is the expected ladder
    sha256 (the preregistered seeds under the run's answer schema); a record made on other
    seeds, or with another L3 schema, does not match. None (a suite mixing schemas) matches
    nothing."""
    return (
        ladder is not None
        and record["reader_config_sha256"] == config_sha256
        and record["scoring_version"] == scoring_version
        and record["ladder_version"] == LADDER_VERSION
        and record.get("ladder_sha256") == ladder
    )


def find_record(
    directory: Path,
    config_sha256: str,
    scoring_version: str,
    answer_schema: int | None = DEFAULT_ANSWER_SCHEMA,
) -> tuple[Path, dict[str, Any]] | None:
    """The newest record for this reader config, scoring version and canonical ladder."""
    ladder = canonical_ladder_sha256(answer_schema) if answer_schema is not None else None
    matching = [
        (path, record)
        for path, record in _records(directory)
        if _matches(record, config_sha256, scoring_version, ladder)
    ]
    if not matching:
        return None
    return max(matching, key=lambda row: (str(row[1].get("created_at", "")), row[0].name))


def check_qualification(
    *,
    policy: str = DEFAULT_POLICY,
    operating_mode: str,
    model: str,
    config: Mapping[str, Any],
    scoring_version: str = SCORING_VERSION,
    directory: Path,
    record: Path | None = None,
    answer_schema: int | None = DEFAULT_ANSWER_SCHEMA,
) -> dict[str, Any]:
    """Whether the reader of a run has a passing qualification record.

    Callable on its own, so a campaign or a controls run can check once before spending.
    Status: ``not_checked`` (not natural mode), ``not_applicable`` (deterministic model),
    ``off``, ``passed``, ``failed``, ``mismatch`` (a record for this reader under another
    scoring version, ladder version, seed set or answer schema, or an explicit record for
    another reader) or ``missing``. ``answer_schema`` is the schema of the run's worlds
    (``suite_answer_schema``); None, a mixed suite, matches no record. Under ``require``
    anything but ``passed`` raises ``ReaderQualificationError``; under ``warn`` it prints a
    warning on stderr.
    """
    if policy not in QUALIFICATION_POLICIES:
        raise ValueError(f"unknown reader qualification policy: {policy}")
    config_sha = reader_config_sha256(config)
    result: dict[str, Any] = {
        "policy": policy,
        "status": None,
        "record": None,
        "record_sha256": None,
        "reader_config_sha256": config_sha,
        "answer_schema": answer_schema,
    }
    if operating_mode != "natural":
        result["status"] = "not_checked"
    elif model == DETERMINISTIC_MODEL:
        result["status"] = "not_applicable"
    elif policy == "off":
        result["status"] = "off"
    else:
        if record is not None:
            loaded = load_record(record)
            candidates = [(Path(record), loaded)]
            ladder = canonical_ladder_sha256(answer_schema) if answer_schema is not None else None
            exact = [
                row for row in candidates if _matches(row[1], config_sha, scoring_version, ladder)
            ]
            chosen = exact[0] if exact else None
            other = not exact
        else:
            chosen = find_record(directory, config_sha, scoring_version, answer_schema)
            other = chosen is None and any(
                row[1]["reader_config_sha256"] == config_sha for row in _records(directory)
            )
        if chosen is not None:
            path, data = chosen
            result.update(
                {
                    "status": "passed" if data.get("passed") is True else "failed",
                    "record": str(path),
                    "record_sha256": record_sha256(path),
                }
            )
        elif other:
            result["status"] = "mismatch"
            if record is not None:
                result.update({"record": str(record), "record_sha256": record_sha256(record)})
        else:
            result["status"] = "missing"
        if result["status"] != "passed":
            message = (
                f"reader qualification {result['status']} for model {model} "
                f"(reader config {config_sha[:12]}, scoring {scoring_version}, "
                f"answer schema {answer_schema if answer_schema is not None else 'mixed'}); "
                "see docs/READER_QUALIFICATION.md"
            )
            if policy == "require":
                raise ReaderQualificationError(message + "; nothing was run")
            print(f"warning: {message}", file=sys.stderr)
    # Not applicable is not "unqualified": a deterministic model has no reader to qualify.
    result["qualified"] = (
        None if result["status"] == "not_applicable" else result["status"] == "passed"
    )
    return result


# ── CLI glue (cli.py only registers) ─────────────────────────────────────────


def _seeds(text: str) -> tuple[int, ...]:
    return tuple(int(item) for item in text.split(",") if item.strip())


def add_qualify_reader_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "qualify-reader",
        help="check the full-context reader on a four-rung positive-control ladder",
    )
    parser.add_argument("--model", default=DETERMINISTIC_MODEL, help="profile in --model-config")
    parser.add_argument("--model-config", default="models.yaml")
    parser.add_argument("--provider-base-url")
    parser.add_argument("--scaffold", choices=sorted(SYSTEM_PROMPTS), default="canonical-v1")
    parser.add_argument("--observation-turns", choices=OBSERVATION_TURNS, default="silent")
    parser.add_argument("--scoring-version", choices=SCORING_VERSIONS, default=SCORING_VERSION)
    parser.add_argument(
        "--answer-schema", type=int, choices=ANSWER_SCHEMAS, default=DEFAULT_ANSWER_SCHEMA,
        help="decision-lineage answer schema of the L3 rung",
    )  # fmt: skip
    parser.add_argument("--seeds", type=_seeds, default=DEFAULT_SEEDS)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--write-ladder", type=Path, help="save the ladder worlds (JSONL)")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="ask the reader and write a record; without it nothing is called",
    )
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        help="required with --execute for a real model; must cover the estimate's upper bound",
    )
    parser.add_argument(
        "--judge-budget-usd",
        type=float,
        default=0.0,
        help="cap for judging L3 fields the deterministic rule refused for their wording; "
        "required above 0 with --execute for a real model; a verdict left unjudged fails L3",
    )
    parser.add_argument(
        "--directory",
        type=Path,
        default=ROOT / "results" / QUALIFICATION_DIR,
        help="where records (and traces/) are written; the run gate searches "
        "<results-root>/qualification, so match it when a run uses another --results-root",
    )
    parser.add_argument(
        "--output", type=Path, help="record path (default: <directory>/reader-<sha12>-<UTC>.json)"
    )
    parser.set_defaults(func=cmd_qualify_reader)


def cmd_qualify_reader(args: argparse.Namespace) -> int:
    from ..runners.cognitive_v2 import CognitiveV2Runner
    from ..runners.run import _repo_state

    runner = CognitiveV2Runner(
        model=args.model,
        model_config=args.model_config,
        provider_base_url=args.provider_base_url,
        scaffold_version=args.scaffold,
        observation_turns=args.observation_turns,
        operating_mode="natural",
        max_inference_cost_usd=args.max_cost_usd if args.execute else None,
        reader_qualification="off",
    )
    config = runner.reader_config()
    config_sha = reader_config_sha256(config)
    ladder = build_ladder(args.seeds, answer_schema=args.answer_schema)
    try:
        prices = profile_prices(args.model, runner.model_config)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    estimate = estimate_cost(ladder, config, repeats=args.repeats, prices=prices)
    judge_estimate = judge_cost_bound(ladder, repeats=args.repeats)
    if args.write_ladder:
        save_jsonl(args.write_ladder, [world for rung in RUNGS for world in ladder[rung]])
    summary = {
        "ladder_version": LADDER_VERSION,
        "ladder_sha256": ladder_sha256(ladder),
        "reader_config_sha256": config_sha,
        "reader_config": config,
        "scoring_version": args.scoring_version,
        "answer_schema": args.answer_schema,
        "estimate": estimate,
        "judge_estimate": judge_estimate,
        "executed": False,
    }
    if not args.execute:
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    if args.model != DETERMINISTIC_MODEL:
        if args.max_cost_usd is None:
            print("refused: --execute with a real model needs --max-cost-usd", file=sys.stderr)
            return 2
        if args.max_cost_usd < estimate["upper_bound_usd"]:
            print(
                f"refused: --max-cost-usd {args.max_cost_usd} is below the estimate's upper "
                f"bound {estimate['upper_bound_usd']}",
                file=sys.stderr,
            )
            return 2
        if args.judge_budget_usd <= 0:
            print(
                "refused: --execute with a real model needs --judge-budget-usd above 0 "
                f"(L3 is judged; up to {judge_estimate['max_calls']} calls, point estimate "
                f"${judge_estimate['point_usd']})",
                file=sys.stderr,
            )
            return 2
    if args.judge_budget_usd < 0:
        print("refused: --judge-budget-usd cannot be negative", file=sys.stderr)
        return 2
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = args.output or args.directory / f"reader-{config_sha[:12]}-{stamp}.json"
    if path.exists():
        print(f"refused: {path} exists", file=sys.stderr)
        return 2
    provider, provider_name = runner._provider()
    judge_provider = (
        build_judge_provider(load_judge_config()) if args.judge_budget_usd > 0 else None
    )
    record = run_ladder(
        ladder,
        provider,
        config,
        scoring_version=args.scoring_version,
        repeats=args.repeats,
        trace_path=args.directory / "traces" / f"{path.stem}.jsonl",
        judge_provider=judge_provider,
        judge_budget_usd=args.judge_budget_usd,
        verdicts_path=args.directory / "verdicts" / f"{path.stem}.jsonl",
    )
    record.update(
        {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "answer_schema": args.answer_schema,
            "seeds": list(args.seeds),
            "estimate": estimate,
            "judge_estimate": judge_estimate,
            "provider": provider_name,
            "spend": provider.report() if hasattr(provider, "report") else None,
            "repository_state": _repo_state(ROOT),
        }
    )
    written = write_record(record, path)
    print(
        json.dumps(
            {
                **summary,
                "executed": True,
                "record": str(written),
                "passed": record["passed"],
                "first_failed_rung": record["first_failed_rung"],
                "rung_means": {rung: record["rungs"][rung]["mean"] for rung in RUNGS},
                "l3_deterministic_mean": record["rungs"]["L3"]["deterministic_mean"],
                "judge_spent_usd": record["judge"]["spent_usd"],
                "judge_unjudged_pairs": record["judge"]["unjudged_pairs"],
                "parse_counts": record["parse_counts"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if record["passed"] else 1


def add_run_arguments(parser: argparse.ArgumentParser) -> None:
    """``run-cognitive-v2`` options owned by this package."""
    parser.add_argument(
        "--scoring-version",
        choices=SCORING_VERSIONS,
        default=SCORING_VERSION,
        help="scoring rules (docs/SCORING.md); the default is natural-v2; natural-v1 is frozen",
    )
    parser.add_argument(
        "--reader-qualification",
        choices=QUALIFICATION_POLICIES,
        default=DEFAULT_POLICY,
        help="natural mode with a real model: warn (default) or refuse to run without a "
        "passing qualification record for this reader config",
    )
    parser.add_argument(
        "--reader-qualification-record",
        type=Path,
        help="an explicit record (default: search <results-root>/qualification)",
    )


def run_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "scoring_version": getattr(args, "scoring_version", SCORING_VERSION),
        "reader_qualification": getattr(args, "reader_qualification", DEFAULT_POLICY),
        "reader_qualification_record": getattr(args, "reader_qualification_record", None),
    }
