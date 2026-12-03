"""Judging a run's pending pairs under a dollar cap. The only module here that can spend.

Every pair a run still needs judged is collected without a model (``judge_ledger``). Pairs
with a recorded verdict cost nothing. The rest are judged in schedule order until the next
call's cost bound would cross the cap; what is left is recorded as unjudged, and the trials
that needed it are reported as incomplete, never scored as if refused.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ROOT, _minimal_yaml
from ..providers.base import ModelProvider, ProviderResponse
from ..scenarios.schema import Scenario
from .judge_ledger import (
    NATURAL_FAMILIES,
    JudgeRequest,
    judge_requests,
    judged_score,
    load_verdicts,
    match_scenarios,
)
from .judged import (
    JUDGE_MODEL,
    MAX_OUTPUT_TOKENS,
    PROMPT_VERSION,
    SYSTEM,
    EquivalenceJudge,
    _user,
)
from .outcome_v2 import SCORING_VERSION

JUDGE_CONFIG = ROOT / "configs" / "judge.yaml"

# Added to the UTF-8 byte count of the prompt for chat framing tokens.
FRAMING_TOKENS = 64


def _read_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ImportError:
        return _minimal_yaml(text)


def load_judge_config(path: Path | None = None) -> dict[str, Any]:
    """``configs/judge.yaml``, checked against the judge natural-v1 freezes."""
    config = _read_yaml(path or JUDGE_CONFIG)
    judge = config.get("judge") or {}
    model, version = judge.get("model"), str(judge.get("prompt_version"))
    if model != JUDGE_MODEL or version != PROMPT_VERSION:
        raise ValueError(
            f"configs/judge.yaml names judge {model}/{version}, but natural-v1 freezes "
            f"{JUDGE_MODEL}/{PROMPT_VERSION}; a judge change is a rule change (docs/SCORING.md)"
        )
    for name in (
        "input_cost_per_million",
        "output_cost_per_million",
        "observed_cost_per_call_usd",
        "max_output_tokens",
    ):
        value = judge.get(name)
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not number or value <= 0:
            raise ValueError(f"configs/judge.yaml judge.{name} must be a positive number")
    if judge["max_output_tokens"] != MAX_OUTPUT_TOKENS:
        raise ValueError(
            f"configs/judge.yaml judge.max_output_tokens is {judge['max_output_tokens']}, but "
            f"every judge call sends {MAX_OUTPUT_TOKENS}; the cost bound would not hold"
        )
    missing = [name for name in ("labels", "acceptance") if not isinstance(config.get(name), dict)]
    if missing:
        raise ValueError(f"configs/judge.yaml needs sections: {', '.join(missing)}")
    return config


def judge_config_sha256(path: Path | None = None) -> str:
    return hashlib.sha256((path or JUDGE_CONFIG).read_bytes()).hexdigest()


def preregistration_sha256(config: Mapping[str, Any]) -> str:
    """sha256 of the labels and acceptance sections, as recorded in a label packet."""
    material = {"labels": config.get("labels"), "acceptance": config.get("acceptance")}
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _prices(config: Mapping[str, Any]) -> dict[str, float]:
    judge = config["judge"]
    return {
        "input_cost_per_million": float(judge["input_cost_per_million"]),
        "output_cost_per_million": float(judge["output_cost_per_million"]),
        "observed_cost_per_call_usd": float(judge["observed_cost_per_call_usd"]),
        "max_output_tokens": int(judge["max_output_tokens"]),
    }


def request_cost_bound(request: JudgeRequest, config: Mapping[str, Any]) -> float:
    """USD upper bound for one call at the config's cap prices.

    Input tokens are at most the UTF-8 bytes of the system and user prompts plus framing;
    output tokens are at most ``judge.max_output_tokens``.
    """
    prices = _prices(config)
    prompt = SYSTEM + _user(request.field, request.expected, request.actual, request.rivals)
    input_tokens = len(prompt.encode("utf-8")) + FRAMING_TOKENS
    return (
        input_tokens * prices["input_cost_per_million"]
        + prices["max_output_tokens"] * prices["output_cost_per_million"]
    ) / 1_000_000


def estimate(pending: list[JudgeRequest], config: Mapping[str, Any]) -> dict[str, Any]:
    prices = _prices(config)
    return {
        "pending_pairs": len(pending),
        "point_usd": round(len(pending) * prices["observed_cost_per_call_usd"], 6),
        "upper_usd": round(sum(request_cost_bound(row, config) for row in pending), 6),
        "prices": prices,
    }


@dataclass
class JudgeLedger:
    """What one judge step estimated, spent, judged and left unjudged."""

    cap_usd: float | None
    estimate: dict[str, Any]
    spent_usd: float = 0.0
    calls: int = 0
    cached: int = 0
    cost_source: Counter = field(default_factory=Counter)
    stopped: str | None = None
    judged: list[str] = field(default_factory=list)
    unjudged: list[dict[str, Any]] = field(default_factory=list)
    pairs_needing_verdict: int = 0
    trials_complete: int = 0
    trials_incomplete: int = 0

    def reason_for(self, key: str) -> str | None:
        for row in self.unjudged:
            if row["key"] == key:
                return str(row["reason"])
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "judge_model": JUDGE_MODEL,
            "prompt_version": PROMPT_VERSION,
            "cap_usd": self.cap_usd,
            "estimate": self.estimate,
            "pairs_needing_verdict": self.pairs_needing_verdict,
            "spent_usd": round(self.spent_usd, 6),
            "calls": self.calls,
            "cached": self.cached,
            "cost_source": dict(sorted(self.cost_source.items())),
            "stopped": self.stopped,
            "judged": list(self.judged),
            "unjudged": list(self.unjudged),
            "unjudged_pairs": len(self.unjudged),
            "trials_complete": self.trials_complete,
            "trials_incomplete": self.trials_incomplete,
        }


class _Recorder:
    """Passes calls to a provider and keeps the last response, for spend accounting."""

    def __init__(self, provider: ModelProvider):
        self.provider = provider
        self.model_id = provider.model_id
        self.last: ProviderResponse | None = None

    def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> ProviderResponse:
        self.last = None
        response = self.provider.complete(messages, **kwargs)
        self.last = response
        return response


def _spend(
    response: ProviderResponse | None, bound: float, config: Mapping[str, Any]
) -> tuple[float, str]:
    if response is not None and isinstance(response.cost_usd, (int, float)):
        return float(response.cost_usd), "provider"
    if (
        response is not None
        and isinstance(response.input_tokens, int)
        and isinstance(response.output_tokens, int)
    ):
        prices = _prices(config)
        return (
            response.input_tokens * prices["input_cost_per_million"]
            + response.output_tokens * prices["output_cost_per_million"]
        ) / 1_000_000, "tokens"
    return bound, "bound"


def judge_pending(
    pending: list[JudgeRequest],
    *,
    provider: ModelProvider | None,
    cap_usd: float,
    cache_path: Path | None,
    config: Mapping[str, Any],
    trial_ids: Mapping[str, list[str]] | None = None,
) -> tuple[dict[str, bool], JudgeLedger]:
    """Judge pending pairs in order until the next call's bound would cross the cap.

    Each call goes through ``EquivalenceJudge`` with ``cache_path``, so verdict rows are
    appended in the committed format. Spend is the provider's reported cost, else its tokens
    at cap prices, else the bound. A provider error stops judging cleanly; nothing propagates.
    ``cap_usd == 0`` makes no call and needs no provider.
    """
    if cap_usd < 0:
        raise ValueError("a judge budget cannot be negative")
    ids = trial_ids or {}
    ledger = JudgeLedger(cap_usd=cap_usd, estimate=estimate(pending, config))

    def unjudged(rows: list[JudgeRequest], reason: str) -> None:
        ledger.unjudged.extend(
            {**row.as_dict(), "trial_ids": list(ids.get(row.key, [])), "reason": reason}
            for row in rows
        )

    if not pending:
        return {}, ledger
    if cap_usd == 0:
        unjudged(pending, "no_budget")
        return {}, ledger
    if provider is None or cache_path is None:
        raise ValueError("a judge budget above 0 needs a judge provider and a verdict cache")
    if provider.model_id != JUDGE_MODEL:
        raise ValueError(
            f"the judge provider is {provider.model_id}, but natural-v1 verdicts are keyed "
            f"to {JUDGE_MODEL}"
        )
    cached = load_verdicts([cache_path]) if cache_path.exists() else {}
    recorder = _Recorder(provider)
    judge = EquivalenceJudge(recorder, cache_path)
    verdicts: dict[str, bool] = {}
    for index, request in enumerate(pending):
        if request.key in cached:
            verdicts[request.key] = bool(cached[request.key])
            ledger.cached += 1
            continue
        bound = request_cost_bound(request, config)
        if ledger.spent_usd + bound > cap_usd:
            ledger.stopped = "budget"
            unjudged(pending[index:], "budget")
            break
        try:
            states = judge(request.field, request.expected, request.actual, request.rivals)
        except Exception as exc:  # noqa: BLE001 - a judge failure stops judging, not the run
            ledger.stopped = f"error: {type(exc).__name__}: {exc}"
            if recorder.last is not None:
                # The provider answered (and billed) before the error: count the call.
                cost, source = _spend(recorder.last, bound, config)
                ledger.spent_usd += cost
                ledger.cost_source[source] += 1
                ledger.calls += 1
            unjudged(pending[index:], "error")
            break
        cost, source = _spend(recorder.last, bound, config)
        ledger.spent_usd += cost
        ledger.cost_source[source] += 1
        ledger.calls += 1
        ledger.judged.append(request.key)
        verdicts[request.key] = bool(states)
    return verdicts, ledger


def _judgeable(row: dict[str, Any]) -> bool:
    """A valid natural-family row scored by ``evaluate_outcome_v2``, or a raw trial.

    Oracle rows are scored by the family evaluators, which carry no scoring version and
    never ask the judge; they are left as they are.
    """
    if not row.get("valid", True) or row.get("family") not in NATURAL_FAMILIES:
        return False
    evaluation = row.get("evaluation")
    return evaluation is None or "scoring_version" in evaluation


def _row_scoring_version(row: dict[str, Any], default: str) -> str:
    """The version an evaluated row was scored under; a raw trial is scored under ``default``."""
    return str((row.get("evaluation") or {}).get("scoring_version") or default)


def recorded_scoring_version(rows: list[dict[str, Any]]) -> str:
    """The one version the judgeable evaluated rows were scored under, else the default.

    Raw trials carry no version and take the default. Two versions raise ``ValueError``.
    """
    versions = {
        str(row["evaluation"]["scoring_version"])
        for row in rows
        if _judgeable(row) and row.get("evaluation") is not None
    }
    if len(versions) > 1:
        raise ValueError(f"rows were scored under {sorted(versions)}; judge one version at a time")
    return next(iter(versions), SCORING_VERSION)


def judge_rows(
    rows: list[dict[str, Any]],
    scenarios: list[Scenario],
    *,
    verdict_paths: list[Path],
    cap_usd: float,
    provider: ModelProvider | None,
    cache_path: Path | None,
    config: Mapping[str, Any],
    scoring_version: str = SCORING_VERSION,
) -> tuple[list[dict[str, Any]], JudgeLedger]:
    """Judge what the rows still need, then add ``evaluation["judged"]`` to every row it can.

    Rows that are invalid or not a natural-v1 family are returned unchanged. Rows scored
    under another scoring version are refused: one table never mixes versions.
    ``metrics["answer_accuracy_judged"]`` is set only for a complete trial.
    """
    eligible = [index for index, row in enumerate(rows) if _judgeable(row)]
    versions = {_row_scoring_version(rows[index], scoring_version) for index in eligible}
    if versions - {scoring_version}:
        raise ValueError(
            f"rows were scored under {sorted(versions)}; judging uses {scoring_version} only"
        )
    paths = [Path(path) for path in verdict_paths]
    if cache_path is not None and cache_path.exists() and cache_path not in paths:
        paths.append(cache_path)
    recorded = load_verdicts(paths)
    matched = match_scenarios([rows[index] for index in eligible], scenarios)
    requests: dict[str, JudgeRequest] = {}
    trial_ids: dict[str, list[str]] = {}
    for trial, scenario in matched:
        for request in judge_requests(trial, scenario, scoring_version=scoring_version):
            requests.setdefault(request.key, request)
            trial_ids.setdefault(request.key, []).append(str(trial.get("trial_id")))
    pending = [request for key, request in requests.items() if key not in recorded]
    new, ledger = judge_pending(
        pending,
        provider=provider,
        cap_usd=cap_usd,
        cache_path=cache_path,
        config=config,
        trial_ids=trial_ids,
    )
    ledger.pairs_needing_verdict = len(requests)
    ledger.cached += len(requests) - len(pending)
    verdicts = {**recorded, **new}
    output = list(rows)
    for index, (trial, scenario) in zip(eligible, matched):
        score = judged_score(trial, scenario, verdicts, scoring_version=scoring_version)
        reasons = {ledger.reason_for(request.key) for request in score.unjudged} - {None}
        evaluation = dict(trial.get("evaluation") or {})
        metrics = dict(evaluation.get("metrics") or {})
        metrics.setdefault("answer_accuracy", score.answer_accuracy)
        if score.complete:
            metrics["answer_accuracy_judged"] = score.answer_accuracy_judged
            ledger.trials_complete += 1
        else:
            metrics.pop("answer_accuracy_judged", None)
            ledger.trials_incomplete += 1
        evaluation["metrics"] = metrics
        evaluation["judged"] = score.block(reason=",".join(sorted(reasons)) or None)
        output[index] = {**trial, "evaluation": evaluation}
    return output, ledger


def build_judge_provider(config: Mapping[str, Any]) -> ModelProvider:
    """Build the judge provider (Bedrock Converse when configured/routed, else OpenRouter)."""
    from ..providers.bedrock import (
        BedrockConverseProvider,
        resolve_bedrock_api_key,
        resolve_model_route,
    )
    from ..providers.openai_compatible import OpenAICompatibleProvider

    judge = config["judge"]
    model = str(judge["model"])
    provider_name = str(judge.get("provider") or "").strip().lower()
    route = resolve_model_route(
        model,
        prefer_bedrock=(False if provider_name == "openrouter" else None),
    )
    if provider_name == "bedrock" or route.platform == "bedrock":
        key = resolve_bedrock_api_key()
        if not key:
            raise RuntimeError(
                "judging on Bedrock with a budget above 0 needs "
                "MINDGRAPH_BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK"
            )
        return BedrockConverseProvider(
            model,
            api_key=key,
            region=judge.get("region"),
            base_url=judge.get("base_url") if str(judge.get("base_url", "")).strip() else None,
            omit_temperature=True,
            input_cost_per_million=judge.get("input_cost_per_million"),
            output_cost_per_million=judge.get("output_cost_per_million"),
        )

    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise RuntimeError("judging with a budget above 0 needs OPENROUTER_API_KEY")
    return OpenAICompatibleProvider(
        route.platform_model, str(judge["base_url"]), key, omit_temperature=True
    )
