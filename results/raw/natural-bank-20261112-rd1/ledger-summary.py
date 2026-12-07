"""Sum usage-ledger lines by kind and by layer: ledger-summary.py <ledger.jsonl>..."""
import json, sys
from collections import defaultdict
tot = defaultdict(lambda: defaultdict(float))
keys = ("prompt_tokens", "completion_tokens", "cached_prompt_tokens", "provider_cost_usd")
bad = 0
per_file = {}
for path in sys.argv[1:]:
    n = 0
    for line in open(path):
        try:
            row = json.loads(line)
        except Exception:
            bad += 1
            continue
        n += 1
        groups = [("kind", row.get("kind")), ("layer", row.get("layer") if row.get("kind") == "extraction_pass" else f"(n/a:{row.get('kind')})"), ("model", row.get("model")), ("all", "all"), ("ok", row.get("ok"))]
        for g, v in groups:
            t = tot[(g, str(v))]
            t["requests"] += 1
            for k in keys:
                if isinstance(row.get(k), (int, float)):
                    t[k] += row[k]
        if row.get("kind") == "extraction_pass" and not row.get("layer"):
            tot[("missing_layer", "extraction_pass")]["requests"] += 1
        if row.get("usage_reported") is False:
            tot[("usage_unreported", str(row.get("kind")))]["requests"] += 1
        if row.get("fallback"):
            tot[("fallback", str(row.get("model")))]["requests"] += 1
    per_file[path] = n
out = {"lines_per_file": per_file, "unparseable": bad,
       "groups": {f"{g}={v}": {k: round(x, 6) for k, x in t.items()} for (g, v), t in sorted(tot.items())}}
print(json.dumps(out, indent=1))
