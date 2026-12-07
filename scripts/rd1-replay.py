"""Saved-graph replay for roadmap row RD1 (source text by default, rs #171).

Reads one world's saved MindGraph graph three ways and scores the tested agent on each:

    omitted   ``chunk_limit`` not sent: the server's default decides
              (``MINDGRAPH_CONTEXT_SOURCE_DEFAULT=on`` gives a 1,200-token read five windows)
    zero      ``chunk_limit: 0``, what every MindGraph client sent before RD1
    five      ``chunk_limit: 5``, the explicit request the bank runs measured

Everything else is the live run's: the same executor, prompts, budgets, ``as_of`` dates and
``natural-v1`` scoring. Two things differ, both by design: nothing is ingested (the adapter's
write path is a no-op) and nothing is cleared (``reset`` never calls ``POST /clear``; the
saved graph is the point). The saved graph also holds what the live run wrote after each
checkpoint, including the live agent's own answers, as in every earlier bank replay.

After the scored trials, every distinct read the trials made is sent again ``--repeats`` times
with ``explain: true``, interleaved across arms, to record ``source_default.outcome``, the
windows shown, the rendered token count, the server's phase timings and wall-clock latency.
Each repeat's text is compared with the text the scored read got.

Run on the machine that holds the saved graph, against a server started on it:

    python scripts/rd1-replay.py --scenario <world>.jsonl --base-url http://127.0.0.1:18811 \\
        --output replay/<world>.json --trials 3 --repeats 5 --max-agent-usd 0.15
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cogmembench.agents import CognitiveAgentTrialExecutor  # noqa: E402
from cogmembench.evaluators import evaluate_outcome_v2  # noqa: E402
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION  # noqa: E402
from cogmembench.runners import CognitiveV2Runner  # noqa: E402
from cogmembench.scenarios.schema import load_jsonl  # noqa: E402
from cogmembench.substrate import (  # noqa: E402
    COGNITIVE_V2_CONDITIONS,
    MindGraphNaturalAdapter,
    NaturalSettings,
)
from cogmembench.substrate.vendors import HTTPJSONTransport  # noqa: E402
from cogmembench.telemetry import EventLog  # noqa: E402
from cogmembench.telemetry.tokens import count_tokens  # noqa: E402

ARMS: dict[str, int | None] = {"omitted": None, "zero": 0, "five": 5}
# The live runs' settings (rows of bank4 and bank5), except chunk_limit, which is the arm.
LIVE_SETTINGS = {"node_limit": 40, "graph_expansion_limit": 9, "article_limit": 0,
                 "evidence_max_tokens": 1200, "session_window": 4, "base_date": "2030-01-01"}


class RecordingTransport:
    """Passes requests through and keeps every ``/retrieve/context`` request and response."""

    def __init__(self, inner: HTTPJSONTransport) -> None:
        self.inner = inner
        self.reads: list[dict[str, Any]] = []

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        if path == "/clear" or path.startswith("/ingest"):
            raise AssertionError(f"the replay must not call {path}")
        started = time.perf_counter()
        result = self.inner.request(method, path, body, allow_not_found=allow_not_found)
        wall_ms = (time.perf_counter() - started) * 1000
        if path == "/retrieve/context":
            self.reads.append({"body": copy.deepcopy(body), "wall_ms": wall_ms,
                               "context_text": result.get("context_text")})
        return result


class SavedGraphAdapter(MindGraphNaturalAdapter):
    """The natural adapter on a saved graph: reads only, no ``/clear``, no ingestion."""

    def reset(self, namespace: str) -> None:
        self._namespace = namespace
        self._start_trial()

    def _submit(self, session_id: str, events: list) -> None:  # noqa: ARG002
        return None


def transcript_windows(text: str) -> int:
    return sum(1 for line in text.split("\n") if line.startswith("[transcript "))


def run_trials(args: argparse.Namespace, scenario, provider, model_config, trace) -> dict:
    executor_kwargs = dict(
        retrieval_k=8,
        retrieval_tokens=1200,
        transcript_tokens=1200,
        temperature=float(model_config.get("temperature", 0)),
        max_output_tokens=int(model_config.get("max_output_tokens", 1024)),
        scaffold_version="canonical-v1",
        recursive_lifecycle_policy="baseline",
        recursive_selection_policy="adapter-default",
        observation_turns="silent",
    )
    arms: dict[str, dict[str, Any]] = {arm: {"trials": [], "reads": []} for arm in ARMS}
    order = list(ARMS)
    for trial_index in range(args.trials):
        rotated = order[trial_index % len(order):] + order[: trial_index % len(order)]
        for arm in rotated:
            transport = RecordingTransport(HTTPJSONTransport(args.base_url, timeout=120))
            settings = NaturalSettings(**LIVE_SETTINGS, chunk_limit=ARMS[arm])
            adapter = SavedGraphAdapter(args.base_url, dedicated=True, settings=settings,
                                        transport=transport)
            trial = CognitiveAgentTrialExecutor(
                provider, COGNITIVE_V2_CONDITIONS["automatic-passive"], trace, adapter=adapter,
                **executor_kwargs,
            ).run(scenario)
            evaluation = evaluate_outcome_v2(trial, scenario)
            if evaluation.get("scoring_version", SCORING_VERSION) != "natural-v1":
                raise RuntimeError(f"scoring version {evaluation.get('scoring_version')}")
            arms[arm]["trials"].append({
                "trial": trial_index,
                "answer_accuracy": evaluation["metrics"]["answer_accuracy"],
                "metrics": evaluation["metrics"],
                "answers": trial.get("answers"),
                "checkpoints": {
                    checkpoint: {
                        "budget_tokens": retrieval["budget_tokens"],
                        "context_tokens": retrieval["context_tokens"],
                        "transcript_windows": transcript_windows(retrieval["context"]),
                        "context": retrieval["context"],
                    }
                    for checkpoint, retrieval in (trial.get("retrievals") or {}).items()
                },
                "agent_metrics": trial.get("metrics"),
                "settings": settings.to_manifest(),
            })
            arms[arm]["reads"].extend(transport.reads)
    return arms


def latency_pass(args: argparse.Namespace, arms: dict) -> list[dict[str, Any]]:
    transport = HTTPJSONTransport(args.base_url, timeout=120)
    distinct: dict[str, dict[str, Any]] = {}
    for arm, data in arms.items():
        for read in data["reads"]:
            key = json.dumps(read["body"], sort_keys=True)
            entry = distinct.setdefault(key, {"arm": arm, "body": read["body"],
                                              "scored_texts": set(), "scored_wall_ms": []})
            entry["scored_texts"].add(read["context_text"])
            entry["scored_wall_ms"].append(read["wall_ms"])
    rows = []
    for entry in distinct.values():
        rows.append({"arm": entry["arm"], "body": entry["body"],
                     "scored_wall_ms": entry["scored_wall_ms"],
                     "scored_text_variants": len(entry["scored_texts"]),
                     "repeats": [], "_texts": entry["scored_texts"]})
    for _ in range(args.repeats):
        for row in rows:
            body = {**row["body"], "explain": True}
            started = time.perf_counter()
            result = transport.request("POST", "/retrieve/context", body)
            wall_ms = (time.perf_counter() - started) * 1000
            text = result.get("context_text") or ""
            row["repeats"].append({
                "wall_ms": wall_ms,
                "phase_latencies_ms": result.get("phase_latencies_ms"),
                "source_default": result.get("source_default"),
                "chunks_returned": len(result.get("chunks") or []),
                "transcript_windows": transcript_windows(text),
                "rendered_tokens": count_tokens(text),
                "truncated": result.get("truncated"),
                "text_equals_scored": text in row["_texts"],
            })
    for row in rows:
        del row["_texts"]
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--max-agent-usd", type=float, default=0.15)
    parser.add_argument("--model", default="strong-model",
                        help="deterministic-v1 checks the plumbing without a model call")
    args = parser.parse_args()
    if SCORING_VERSION != "natural-v1":
        raise RuntimeError(f"this replay is registered against natural-v1, not {SCORING_VERSION}")

    (scenario,) = load_jsonl(Path(args.scenario))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    real_model = args.model != "deterministic-v1"
    runner = CognitiveV2Runner(model=args.model, adapter="mindgraph-natural",
                               operating_mode="natural",
                               max_inference_cost_usd=args.max_agent_usd if real_model else None,
                               results_root=output.parent, capture_repository_state=False)
    provider, provider_name = runner._provider()
    trace = EventLog(output.with_suffix(".trace.jsonl"))
    started = time.time()
    arms = run_trials(args, scenario, provider, runner.model_config, trace)
    reads = latency_pass(args, arms)
    for data in arms.values():
        for read in data["reads"]:
            read.pop("context_text", None)
    document = {
        "world": scenario.public.scenario_id,
        "scenario_public_hash": scenario.public_hash(),
        "scoring_version": SCORING_VERSION,
        "model": args.model,
        "provider_model_id": getattr(provider, "model_id", None),
        "provider": provider_name,
        "base_url": args.base_url,
        "server_source_sha": os.getenv("MINDGRAPH_SERVER_SOURCE_SHA"),
        "server_binary_sha256": os.getenv("MINDGRAPH_SERVER_BINARY_SHA256"),
        "source_default_setting": os.getenv("MINDGRAPH_CONTEXT_SOURCE_DEFAULT"),
        "trials_per_arm": args.trials,
        "latency_repeats": args.repeats,
        "arms": arms,
        "latency_reads": reads,
        "agent_cost": runner._inference_cost_guard.report() if runner._inference_cost_guard else None,
        "elapsed_seconds": time.time() - started,
    }
    output.write_text(json.dumps(document, indent=1, sort_keys=True, default=str) + "\n")
    summary = {arm: [t["answer_accuracy"] for t in data["trials"]] for arm, data in arms.items()}
    print(json.dumps({"world": document["world"], "scores": summary,
                      "agent_cost": document["agent_cost"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
