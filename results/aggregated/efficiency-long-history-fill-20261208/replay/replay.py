"""Reader replay on stored contexts (see GATE.md). Usage: replay.py check|run OUT_DIR"""

from __future__ import annotations

import copy
import json
import os
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers.openai_compatible import OpenAICompatibleProvider
from cogmembench.scenarios.schema import load_jsonl

ROOT = Path("/mnt/HC_Volume_107580393/benchmark-artifacts")
ORIG = ROOT / "cmb-long-2026-12-07/mg/results"
FILL_A2 = ROOT / "cmb-long-fill-2026-12-08/mg/results.attempt2-b1200-b2400-valid"
FILL_A3 = ROOT / "cmb-long-fill-2026-12-08/mg/results"
WORLDS = ROOT / "cmb-long-fill-2026-12-08/inputs/long-g00-worlds.jsonl"
ARMS = {
    "n1200": (ORIG, 1200),
    "c2400": (ORIG, 2400),
    "f2400": (FILL_A2, 2400),
    "c3456": (ORIG, 4800),
    "f4800": (FILL_A3, 4800),
    "f9600": (FILL_A3, 9600),
}
TRIALS = 5
SEED = 20261208
STOP_USD = 1.95
IN_PER_M, OUT_PER_M = 0.75, 4.50
SCORING = "natural-v3"


def load_arm(base: Path, budget: int) -> dict[str, dict]:
    run = f"long-dl-mg-g00-b{budget}-mg"
    rows = {}
    for line in (base / "evaluated" / f"{run}.jsonl").open():
        row = json.loads(line)
        rows[row["scenario_id"]] = {"row": row}
    for line in (base / "traces" / f"{run}.jsonl").open():
        event = json.loads(line)
        if event["event_type"] == "cognitive_model_call":
            rows[event["scenario_id"]]["messages"] = event["payload"]["messages"]
            rows[event["scenario_id"]]["checkpoint"] = event["payload"]["checkpoint_id"]
    assert len(rows) == 12 and all("messages" in item for item in rows.values()), run
    return rows


def score(row: dict, scenario, answer: str | None = None, checkpoint: str | None = None) -> float:
    trial = {key: value for key, value in row.items() if key != "evaluation"}
    if answer is not None:
        trial = copy.deepcopy(trial)
        trial["answer"] = answer
        trial["answers"] = {checkpoint: answer}
    evaluation = evaluate_outcome_v2(trial, scenario, scoring_version=SCORING)
    return float(evaluation["metrics"]["answer_accuracy"])


def main() -> int:
    mode, out_dir = sys.argv[1], Path(sys.argv[2])
    scenarios = {s.public.scenario_id: s for s in load_jsonl(WORLDS)}
    arms = {name: load_arm(base, budget) for name, (base, budget) in ARMS.items()}
    bad = 0
    for name, worlds in arms.items():
        for world, item in worlds.items():
            stored = item["row"]["evaluation"]["metrics"]["answer_accuracy"]
            again = score(item["row"], scenarios[world])
            if abs(stored - again) > 1e-9:
                bad += 1
                print(f"control mismatch {name} {world}: stored {stored} rescored {again}")
    print(f"positive control: {sum(len(w) for w in arms.values())} stored rows, {bad} mismatches")
    if bad:
        return 2
    if mode == "check":
        return 0
    key = os.environ.get("OPENROUTER_API_KEY") or os.environ["MINDGRAPH_LLM_API_KEY"]
    provider = OpenAICompatibleProvider(
        "openai/gpt-5.4-mini",
        "https://openrouter.ai/api/v1",
        key,
        timeout=180,
        provider_preferences={"only": ["openai"], "allow_fallbacks": False, "require_parameters": True},
        omit_temperature=True,
    )
    jobs = [(name, world, k) for name in arms for world in arms[name] for k in range(TRIALS)]
    random.Random(SEED).shuffle(jobs)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = (out_dir / "replay.jsonl").open("a")
    lock = threading.Lock()
    spent = [0.0]
    skipped = [0]

    def one(job):
        name, world, k = job
        with lock:
            if spent[0] >= STOP_USD:
                skipped[0] += 1
                return
        item = arms[name][world]
        record = {"arm": name, "world": world, "trial": k}
        try:
            response = provider.complete(item["messages"], tools=None, temperature=0, max_output_tokens=1024)
            cost = response.cost_usd
            if cost is None:
                cost = ((response.input_tokens or 0) * IN_PER_M + (response.output_tokens or 0) * OUT_PER_M) / 1e6
            record.update(
                answer=response.content,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cost_usd=cost,
                served_model=response.model,
                valid=bool(response.content.strip()),
            )
            if record["valid"]:
                record["answer_accuracy"] = score(
                    item["row"], scenarios[world], response.content, item["checkpoint"]
                )
        except Exception as exc:  # noqa: BLE001 - an invalid row is recorded, not retried
            cost = 0.0
            record.update(valid=False, error=f"{type(exc).__name__}: {exc}"[:300])
        with lock:
            spent[0] += cost
            out.write(json.dumps(record, sort_keys=True) + "\n")
            out.flush()

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(one, jobs))
    print(f"jobs {len(jobs)}, not sent (spend stop) {skipped[0]}, recorded cost ${spent[0]:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
