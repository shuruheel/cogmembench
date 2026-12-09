"""Judged secondary: the primary statistic on answer_accuracy_judged (judge openai/gpt-5.5, prompt v1).
Usage: python3 judged_test.py <run dir> <judge ledger json> <output json>"""
import json, statistics, sys
from tdist import t_crit, t_two_sided_p
H, LEDGER, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
L = json.load(open(LEDGER))
assert L["ledger"]["unjudged_pairs"] == 0
jt = {t["trial_id"]: t["judged"] for t in L["trials"]}
vals, wlt, per = [], [0, 0, 0], {}
for g in ["ho1", "ho2", "ho3", "ho4"]:
    rows = {}
    for s in ("mg", "sm"):
        rows[s] = {}
        for line in open(f"{H}/{g}/{s}/evaluated/{g}-{s}-b1200-{s}.jsonl"):
            r = json.loads(line)
            if r["difficulty_tier"] in ("medium", "hard"):
                assert r["valid"]
                rows[s][r["scenario_public_hash"]] = jt[r["trial_id"]]["answer_accuracy_judged"]
    keys = sorted(rows["mg"])
    assert keys == sorted(rows["sm"]) and len(keys) == 8
    d = [rows["mg"][k] - rows["sm"][k] for k in keys]
    for z in d:
        wlt[0 if z > 1e-12 else 1 if z < -1e-12 else 2] += 1
    per[g] = {"mg": statistics.fmean(rows["mg"].values()), "sm": statistics.fmean(rows["sm"].values()),
              "value": statistics.fmean(d)}
    vals.append(per[g]["value"])
m, sd = statistics.fmean(vals), statistics.stdev(vals)
se = sd / len(vals) ** 0.5
t = m / se
tc = t_crit(len(vals) - 1)
res = {"metric": "answer_accuracy_judged", "per_group": per, "mean": m, "sd": sd, "t": t,
       "p_two_sided": t_two_sided_p(abs(t), len(vals) - 1), "ci95": [m - tc * se, m + tc * se],
       "world_win_loss_tie": wlt, "judge": {k: L["ledger"][k] for k in ("judge_model", "prompt_version", "spent_usd", "cap_usd", "calls", "unjudged_pairs")}}
open(OUT, "w").write(json.dumps(res, indent=2, sort_keys=True) + "\n")
print(json.dumps(res, indent=1))
