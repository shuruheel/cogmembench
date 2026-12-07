"""Aggregate RD1 replay outputs: aggregate.py <replay json>..."""
import json
import statistics
import sys
from collections import Counter, defaultdict

FAMILY = {"bitemporal": "Bitemporal", "recursive": "Recursive", "decision-lineage": "Decision lineage"}


def family(world):
    for key, name in FAMILY.items():
        if world.startswith(key):
            return name
    return world


def pct(values, q):
    values = sorted(values)
    if not values:
        return None
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


docs = [json.load(open(path)) for path in sys.argv[1:]]
scores = defaultdict(lambda: defaultdict(list))  # arm -> family -> scores
per_world = defaultdict(dict)
windows_1200 = defaultdict(list)  # arm -> windows in the final 1,200-token contexts
tokens_1200 = defaultdict(list)
outcomes = defaultdict(Counter)  # (arm, budget class) -> outcome counts (per distinct read)
lat = defaultdict(lambda: defaultdict(list))  # arm -> metric -> values (1,200-token reads only)
text_mismatch = 0
scored_variants = Counter()
cost = 0.0
for doc in docs:
    world = doc["world"]
    cost += (doc.get("agent_cost") or {}).get("spent_usd") or 0
    for arm, data in doc["arms"].items():
        values = [t["answer_accuracy"] for t in data["trials"]]
        scores[arm][family(world)].extend(values)
        scores[arm]["All"].extend(values)
        per_world[world][arm] = statistics.mean(values)
        for trial in data["trials"]:
            for cp, info in trial["checkpoints"].items():
                if info["budget_tokens"] >= 1000:
                    windows_1200[arm].append(info["transcript_windows"])
                    tokens_1200[arm].append(info["context_tokens"])
    for row in doc["latency_reads"]:
        body = row["body"]
        cls = "block" if body.get("node_limit") == 40 and body.get("graph_expansion_limit") == 9 else "item"
        cls = f"{cls}@{body['max_tokens']}" if cls == "block" else "item(100-token checkpoint)"
        scored_variants[row["scored_text_variants"]] += 1
        for rep in row["repeats"]:
            outcomes[(row["arm"], cls)][(rep.get("source_default") or {}).get("outcome")] += 1
            text_mismatch += not rep["text_equals_scored"]
            if cls.startswith("block"):
                lat[row["arm"]]["wall_ms"].append(rep["wall_ms"])
                phases = rep.get("phase_latencies_ms") or {}
                if "total" in phases:
                    lat[row["arm"]]["server_total_ms"].append(phases["total"])
                    lat[row["arm"]]["server_total_minus_query_embedding_ms"].append(
                        phases["total"] - phases.get("query_embedding", 0))
                for name, value in phases.items():
                    lat[row["arm"]][f"phase:{name}"].append(value)
                lat[row["arm"]]["windows"].append(rep["transcript_windows"])
                lat[row["arm"]]["rendered_tokens"].append(rep["rendered_tokens"])

print("## Scores (mean answer_accuracy; n = worlds x trials)")
for arm in ("omitted", "zero", "five"):
    row = {fam: (round(statistics.mean(v), 3), len(v)) for fam, v in scores[arm].items()}
    print(arm, json.dumps(row))
print("\n## Per world (mean of trials)")
for world in sorted(per_world):
    print(world, {arm: round(v, 3) for arm, v in per_world[world].items()})
print("\n## Windows in final contexts of >=1,000-token checkpoints (scored reads)")
for arm, values in windows_1200.items():
    print(arm, "n", len(values), "min", min(values), "max", max(values), "mean", round(statistics.mean(values), 2), Counter(values))
for arm, values in tokens_1200.items():
    print(arm, "context tokens min", min(values), "max", max(values), "mean", round(statistics.mean(values)))
print("\n## source_default.outcome (latency repeats, per distinct read x repeats)")
for key, counter in sorted(outcomes.items()):
    print(key, dict(counter))
print("text differs from the scored read in", text_mismatch, "repeats; scored text variants per distinct read:", dict(scored_variants))
print("\n## Latency of block reads (ms)")
for arm in ("omitted", "zero", "five"):
    for metric in sorted(lat[arm]):
        values = lat[arm][metric]
        print(arm, metric, "n", len(values), "p50", round(pct(values, 0.5), 1), "p95", round(pct(values, 0.95), 1))
print("\nagent cost $", round(cost, 4))
