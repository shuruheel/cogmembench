"""Combine the three history groups: per-world answer_accuracy for MindGraph (mg) and
Supermemory (sm) and the controls, by budget. Deterministic scores from the evaluated trial rows.

Usage: extract the trial archive from the release (cogmembench-efficiency-supermemory-20261207-
trials.tar.zst) into a directory DIR, then run `python combine.py DIR`. The paths below are
relative to that directory (the bench host extracted them under /data)."""
import json, os, statistics, sys
from collections import defaultdict

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/data"
SRC = {
  "g00": {"mg": ROOT + "/cmb-eff-bedrock-2026-12-03/g00/evaluated/eff-dl-bedrock-g00-b{b}-{a}.jsonl",
          "sm": ROOT + "/cmb-eff-supermemory-2026-12-03/g00/results/evaluated/eff-dl-sm-g00-b{b}-{a}.jsonl"},
  "g01": {"mg": ROOT + "/cmb-eff-g01-2026-12-07/mg/evaluated/eff-dl-bedrock-g01-b{b}-{a}.jsonl",
          "sm": ROOT + "/cmb-eff-g01-2026-12-07/sm3/results/evaluated/eff-dl-sm-g01-b{b}-{a}.jsonl"},
  "g02": {"mg": ROOT + "/cmb-eff-bedrock-2026-12-03/g02/evaluated/eff-dl-bedrock-g02-b{b}-{a}.jsonl",
          "sm": ROOT + "/cmb-eff-supermemory-2026-12-03/g02/results/evaluated/eff-dl-sm-g02-b{b}-{a}.jsonl"},
}
BUDGETS = (300, 600, 1200, 2400)

def per_world(path):
    out = {}
    for line in open(path):
        r = json.loads(line)
        if not r.get("valid", True) or "evaluation" not in r:
            continue
        out[r.get("scenario_id") or r["scenario_public_hash"]] = float(r["evaluation"]["metrics"]["answer_accuracy"])
    return out

res = {}
for b in BUDGETS:
    rows = []
    for g, src in SRC.items():
        mg = per_world(src["mg"].format(b=b, a="mg"))
        sm = per_world(src["sm"].format(b=b, a="sm"))
        kw = per_world(src["mg"].format(b=b, a="bm25-content"))
        for w in sorted(set(mg) & set(sm)):
            rows.append((g, w, mg[w], sm[w], kw.get(w)))
    groups = {}
    for g in SRC:
        gr = [r for r in rows if r[0] == g]
        groups[g] = {"n": len(gr), "mg": statistics.fmean(r[2] for r in gr), "sm": statistics.fmean(r[3] for r in gr),
                     "kw": statistics.fmean(r[4] for r in gr if r[4] is not None)}
    w = sum(r[2] > r[3] for r in rows); l = sum(r[2] < r[3] for r in rows); t = len(rows) - w - l
    res[b] = {"worlds": len(rows),
              "mg": statistics.fmean(r[2] for r in rows), "sm": statistics.fmean(r[3] for r in rows),
              "kw": statistics.fmean(r[4] for r in rows if r[4] is not None),
              "wlt": [w, l, t], "groups": groups,
              "groups_mg_ahead": sum(groups[g]["mg"] > groups[g]["sm"] for g in groups)}
json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "combined-n3.json"), "w"), indent=2)
for b, r in res.items():
    gd = "  ".join(f"{g}:{v['mg']-v['sm']:+.3f}" for g, v in r["groups"].items())
    print(f"{b:>5}  worlds={r['worlds']}  mg={r['mg']:.4f}  sm={r['sm']:.4f}  kw={r['kw']:.4f}  mg-sm={r['mg']-r['sm']:+.4f}  W-L-T={r['wlt']}  groups mg ahead {r['groups_mg_ahead']}/3  [{gd}]")
