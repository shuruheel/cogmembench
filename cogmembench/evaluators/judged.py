"""Judged equivalence for answers the deterministic rule rejects only for their wording.

``answer_accuracy`` accepts an answer field when it contains the gold phrase's words in order.
A correct paraphrase fails that: "restart of consumer-62" against "restart deadlocked queue
consumer consumer-62", "Rotate/renew certificate edge-3299 on gateway-fce076" against "rotate
gateway certificate edge-3299". Read on 2026-11-12, every field the full-transcript arm lost on
nine worlds was such a paraphrase.

``EquivalenceJudge`` asks a model whether one field states one reference value. It is called
only for a wording difference; an answer that abstains, negates, offers alternatives, states a
rival value or is long enough to be pasted context is rejected before the judge is reached
(``equivalence.states_value``). Verdicts are kept in a JSONL cache keyed by the prompt version,
the judge model and the exact texts, so a rescore repeats without calls and the verdicts behind
a published number can be read.

Use::

    python -m cogmembench.evaluators.judged validate --pairs tests/fixtures/judge_pairs.jsonl
    python -m cogmembench.evaluators.judged rescore --scenarios world.jsonl --results raw.jsonl

Both need ``OPENROUTER_API_KEY`` and make paid calls for pairs not yet in the cache.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from ..providers.base import ModelProvider

PROMPT_VERSION = "v1"

# The judge behind ``answer_accuracy_judged`` under natural-v1. configs/judge.yaml must name it.
JUDGE_MODEL = "openai/gpt-5.5"
# Output cap of every judge call. configs/judge.yaml judge.max_output_tokens must equal it,
# because the spending cap's per-call bound is computed from the config value.
MAX_OUTPUT_TOKENS = 1024

SYSTEM = (
    "You grade one field of a structured answer against a reference value. Decide whether the "
    "answer states the reference value.\n\n"
    "It does when it identifies the same thing as the reference: the same named item, the same "
    "quantity, the same action on the same target. Different wording, a different word order, "
    "an abbreviation or its expansion, and added detail are all fine.\n\n"
    "It does not when it:\n"
    "- leaves out a name, identifier or number the reference gives, or gives a different one;\n"
    "- is vaguer than the reference (a category where the reference names an instance);\n"
    "- describes a different thing, or the request to find the value instead of the value;\n"
    "- also asserts one of the listed wrong values, or hedges between values;\n"
    "- says the value is unknown or not stated.\n\n"
    'Reply with JSON only: {"states": true} or {"states": false}.'
)


def _user(field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> str:
    wrong = "; ".join(rivals) if rivals else "none listed"
    return (
        f"Field: {field or 'value'}\n"
        f"Reference value: {expected}\n"
        f"Wrong values for this field: {wrong}\n"
        f"Answer given: {actual}"
    )


def verdict_key(
    model: str, field: str, expected: str, actual: str, rivals: tuple[str, ...]
) -> str:
    """The cache key of one verdict: prompt version, judge model and the exact texts."""
    material = [PROMPT_VERSION, model, field, expected, actual, list(rivals)]
    return hashlib.sha256(json.dumps(material).encode("utf-8")).hexdigest()


class EquivalenceJudge:
    """Callable ``(field, expected, actual, rivals) -> bool`` backed by a model and a cache."""

    def __init__(self, provider: ModelProvider, cache_path: Path | None = None):
        self.provider = provider
        self.cache_path = cache_path
        self.calls = 0
        self.cached = 0
        self.cost_usd = 0.0
        self._verdicts: dict[str, bool] = {}
        if cache_path is not None and cache_path.exists():
            for line in cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    self._verdicts[row["key"]] = bool(row["states"])

    def _key(self, field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> str:
        return verdict_key(self.provider.model_id, field, expected, actual, rivals)

    def __call__(self, field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> bool:
        key = self._key(field, expected, actual, rivals)
        if key in self._verdicts:
            self.cached += 1
            return self._verdicts[key]
        response = self.provider.complete(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": _user(field, expected, actual, rivals)},
            ],
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        self.calls += 1
        self.cost_usd += response.cost_usd or 0.0
        states = _parse(response.content)
        self._verdicts[key] = states
        if self.cache_path is not None:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with self.cache_path.open("a", encoding="utf-8") as fh:
                row = {
                    "key": key,
                    "prompt_version": PROMPT_VERSION,
                    "model": self.provider.model_id,
                    "field": field,
                    "expected": expected,
                    "actual": actual,
                    "rivals": list(rivals),
                    "states": states,
                }
                fh.write(json.dumps(row) + "\n")
        return states


class CachedVerdicts:
    """A judge that only reads recorded verdicts. It never calls a model.

    Used to reproduce a published judged score from the committed verdict file. A question
    with no recorded verdict is an error, not a rejection: a silent ``False`` would lower
    the score of a run whose answers were never judged.
    """

    def __init__(self, cache_path: Path, model: str = JUDGE_MODEL):
        self.model_id = model
        self._judge = EquivalenceJudge(self, cache_path)

    def complete(self, messages: list[dict[str, Any]], **_: Any) -> Any:
        raise LookupError("no recorded verdict for: " + messages[-1]["content"][:200])

    def __call__(self, field: str, expected: str, actual: str, rivals: tuple[str, ...]) -> bool:
        return self._judge(field, expected, actual, rivals)


def _parse(content: str) -> bool:
    """The verdict; anything that is not a clear ``true`` is a rejection."""
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        return False
    try:
        value = json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return False
    return isinstance(value, dict) and value.get("states") is True


def validate(judge: Any, pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Agreement of ``judge`` with hand-labelled pairs (``field, expected, actual, states``)."""
    wrong = []
    for pair in pairs:
        verdict = judge(
            pair.get("field", ""),
            pair["expected"],
            pair["actual"],
            tuple(pair.get("rivals", ())),
        )
        if verdict != pair["states"]:
            wrong.append({**pair, "judged": verdict})
    return {
        "pairs": len(pairs),
        "agreed": len(pairs) - len(wrong),
        "false_accepts": sum(1 for row in wrong if row["judged"]),
        "false_rejects": sum(1 for row in wrong if not row["judged"]),
        "disagreements": wrong,
    }


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    from ..providers.bedrock import (
        BedrockConverseProvider,
        resolve_bedrock_api_key,
        resolve_model_route,
    )
    from ..providers.openai_compatible import OpenAICompatibleProvider
    from ..scenarios.schema import load_jsonl
    from .outcome_v2 import evaluate_outcome_v2

    parser = argparse.ArgumentParser(prog="cogmembench.evaluators.judged")
    parser.add_argument("command", choices=("validate", "rescore"))
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--provider", choices=("auto", "bedrock", "openrouter"), default="auto")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--region", default=None)
    parser.add_argument("--cache", type=Path, default=Path("results/judged/verdicts.jsonl"))
    parser.add_argument("--pairs", type=Path)
    parser.add_argument("--scenarios", type=Path)
    parser.add_argument("--results", type=Path)
    args = parser.parse_args(argv)

    route = resolve_model_route(
        args.model,
        prefer_bedrock=(False if args.provider == "openrouter" else None),
    )
    use_bedrock = args.provider == "bedrock" or (
        args.provider == "auto" and route.platform == "bedrock"
    )
    if use_bedrock:
        key = resolve_bedrock_api_key()
        if not key:
            raise SystemExit(
                "Bedrock judge requires MINDGRAPH_BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK"
            )
        provider: ModelProvider = BedrockConverseProvider(
            args.model,
            api_key=key,
            region=args.region,
            base_url=args.base_url,
            omit_temperature=True,
        )
    else:
        base_url = args.base_url or "https://openrouter.ai/api/v1"
        provider = OpenAICompatibleProvider(
            route.platform_model, base_url, os.environ["OPENROUTER_API_KEY"], omit_temperature=True
        )
    judge = EquivalenceJudge(provider, args.cache)
    if args.command == "validate":
        report = validate(judge, _load_jsonl(args.pairs))
    else:
        scenarios = {row.public.scenario_id: row for row in load_jsonl(args.scenarios)}
        rows = []
        for trial in _load_jsonl(args.results):
            if not trial.get("valid", True):
                continue
            metrics = evaluate_outcome_v2(trial, scenarios[trial["scenario_id"]], judge)["metrics"]
            rows.append(
                {
                    "scenario_id": trial["scenario_id"],
                    "condition": trial.get("condition"),
                    "answer_accuracy": metrics["answer_accuracy"],
                    "answer_accuracy_judged": metrics["answer_accuracy_judged"],
                }
            )
        report = {"trials": rows}
    report["judge"] = {
        "model": provider.model_id,
        "prompt_version": PROMPT_VERSION,
        "calls": judge.calls,
        "cached": judge.cached,
        "cost_usd": round(judge.cost_usd, 4),
    }
    json.dump(report, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
