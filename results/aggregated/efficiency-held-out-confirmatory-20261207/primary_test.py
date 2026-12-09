"""Confirmatory held-out analysis, exactly as registered in
results/aggregated/efficiency-held-out-confirmatory-20261207-protocol.md (cogmembench 94a2d45).

Primary: MindGraph minus Supermemory, deterministic answer_accuracy, 1,200 tokens, medium+hard
worlds; one value per history group (mean over its primary worlds of mg - sm); one-sample t-test
on the q group values, df q-1, two-sided alpha 0.05 (Ibragimov & Mueller 2010).
A world with an invalid trial in either system is left out of both; a group with more than 25%
of its primary worlds left out is reported but not counted; fewer than three groups: not measured.
Sensitivity: left-out worlds scored 0 for the system whose trial was invalid.

Usage: python3 primary_test.py <run dir> <output json>. Output names groups ho1..ho4 only.
"""
import json
import math
import statistics
import sys
from pathlib import Path

H = Path(sys.argv[1])
OUT = Path(sys.argv[2])
GROUPS = ["ho1", "ho2", "ho3", "ho4"]
PRIMARY_TIERS = {"medium", "hard"}
ALL_TIERS = {"easy", "medium", "hard"}


# ---- Student t distribution without scipy --------------------------------------------------
def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_two_sided_p(t, df):
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def t_crit(df, alpha=0.05):
    lo, hi = 0.0, 1000.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_two_sided_p(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


assert abs(t_crit(3) - 3.182446) < 1e-4, t_crit(3)
assert abs(t_crit(2) - 4.302653) < 1e-4, t_crit(2)


# ---- rows -----------------------------------------------------------------------------------
def rows(path, adapter=None, condition=None):
    out = {}
    if not path.exists():
        return None
    for line in path.open():
        r = json.loads(line)
        cap = r.get("capabilities") or {}
        if adapter is not None and cap.get("adapter_name") != adapter:
            continue
        if condition is not None and r.get("condition") != condition:
            continue
        key = r["scenario_public_hash"]
        assert key not in out, f"duplicate world in {path.name}"
        acc = ((r.get("evaluation") or {}).get("metrics") or {}).get("answer_accuracy")
        out[key] = {"tier": r["difficulty_tier"], "valid": bool(r.get("valid")) and acc is not None,
                    "acc": acc}
    return out


def system_rows(g, budget):
    mg = rows(H / g / "mg" / "evaluated" / f"{g}-mg-b{budget}-mg.jsonl", adapter="mindgraph-natural")
    sm = rows(H / g / "sm" / "evaluated" / f"{g}-sm-b{budget}-sm.jsonl", adapter="supermemory-natural")
    return mg, sm


def group_value(a, b, tiers):
    """Mean over the group's in-scope worlds of a - b, invalid-in-either worlds left out.
    Also the sensitivity value (invalid trial scored 0 for that system)."""
    keys = sorted(k for k in a if a[k]["tier"] in tiers)
    assert sorted(k for k in b if b[k]["tier"] in tiers) == keys, "world sets differ"
    diffs, sens, left_out, wlt = [], [], 0, [0, 0, 0]
    for k in keys:
        va = a[k]["acc"] if a[k]["valid"] else 0.0
        vb = b[k]["acc"] if b[k]["valid"] else 0.0
        sens.append(va - vb)
        if not (a[k]["valid"] and b[k]["valid"]):
            left_out += 1
            continue
        d = a[k]["acc"] - b[k]["acc"]
        diffs.append(d)
        wlt[0 if d > 1e-12 else 1 if d < -1e-12 else 2] += 1
    n = len(keys)
    return {
        "worlds": n,
        "left_out": left_out,
        "counted": n > 0 and left_out <= 0.25 * n and bool(diffs),
        "value": statistics.fmean(diffs) if diffs else None,
        "sensitivity_value": statistics.fmean(sens) if sens else None,
        "a_mean": statistics.fmean(a[k]["acc"] for k in keys if a[k]["valid"] and b[k]["valid"]) if diffs else None,
        "b_mean": statistics.fmean(b[k]["acc"] for k in keys if a[k]["valid"] and b[k]["valid"]) if diffs else None,
        "win_loss_tie": wlt,
    }


def t_test(values):
    q = len(values)
    if q < 3:
        return {"status": "not measured", "groups": q}
    m = statistics.fmean(values)
    sd = statistics.stdev(values)
    se = sd / math.sqrt(q)
    df = q - 1
    tc = t_crit(df)
    if se == 0:
        t, p = (math.inf if m > 0 else -math.inf if m < 0 else 0.0), (0.0 if m != 0 else 1.0)
    else:
        t = m / se
        p = t_two_sided_p(abs(t), df)
    return {"status": "measured", "groups": q, "mean": m, "sd": sd, "se": se, "df": df,
            "t": t, "t_crit": tc, "p_two_sided": p, "ci95": [m - tc * se, m + tc * se],
            "rejects": p < 0.05}


def compare(label, pairs, tiers):
    per_group, vals, sens_vals, wlt = {}, [], [], [0, 0, 0]
    for g, (a, b) in pairs.items():
        if a is None or b is None:
            per_group[g] = {"status": "not measured (missing rows)"}
            continue
        gv = group_value(a, b, tiers)
        per_group[g] = gv
        if gv["counted"]:
            vals.append(gv["value"])
            wlt = [x + y for x, y in zip(wlt, gv["win_loss_tie"])]
        if gv["sensitivity_value"] is not None:
            sens_vals.append(gv["sensitivity_value"])
    return {"label": label, "per_group": per_group, "test": t_test(vals),
            "sensitivity_test": t_test(sens_vals), "world_win_loss_tie": wlt}


result = {"protocol": "efficiency-held-out-confirmatory-20261207", "metric": "answer_accuracy"}

# Primary.
primary_pairs = {g: system_rows(g, 1200) for g in GROUPS}
result["primary"] = compare("MindGraph - Supermemory, 1,200 tokens, medium+hard", primary_pairs, PRIMARY_TIERS)

# Secondary: other budgets, all tiers at 1,200.
sec = {}
for b in (300, 600, 2400):
    sec[f"b{b}_medium_hard"] = compare(f"MindGraph - Supermemory, {b} tokens, medium+hard",
                                        {g: system_rows(g, b) for g in GROUPS}, PRIMARY_TIERS)
sec["b1200_all_tiers"] = compare("MindGraph - Supermemory, 1,200 tokens, all tiers (replication of 0.42)",
                                 primary_pairs, ALL_TIERS)
sec["b1200_easy"] = compare("MindGraph - Supermemory, 1,200 tokens, easy (diagnostic)", primary_pairs, {"easy"})

# Secondary: MindGraph against controls (controls from the MindGraph sweep, same job).
ctrl = {}
for g in GROUPS:
    mg = primary_pairs[g][0]
    ev = H / g / "mg" / "evaluated"
    ctrl[g] = {
        "bm25": rows(ev / f"{g}-mg-b1200-bm25-content.jsonl", adapter="bm25-content"),
        "dense": rows(ev / f"{g}-mg-b1200-dense-content.jsonl", adapter="dense-content"),
        "transcript_cut": rows(ev / f"{g}-mg-b1200-bm25-content.jsonl", condition="transcript"),
        "transcript_full": rows(ev / f"{g}-mg-free-bm25-content.jsonl", condition="transcript-full"),
        "no_memory": rows(ev / f"{g}-mg-free-bm25-content.jsonl", condition="stateless"),
    }


def better_search(g):
    """Per group, the better of keyword and dense on the primary worlds (valid trials)."""
    best, best_mean = None, -1.0
    for name in ("bm25", "dense"):
        r = ctrl[g][name]
        v = [x["acc"] for x in r.values() if x["tier"] in PRIMARY_TIERS and x["valid"]]
        m = statistics.fmean(v) if v else -1.0
        if m > best_mean:
            best, best_mean = name, m
    return best


sec["mg_minus_better_search"] = compare(
    "MindGraph - better of keyword and dense (per group), 1,200 tokens, medium+hard",
    {g: (primary_pairs[g][0], ctrl[g][better_search(g)]) for g in GROUPS}, PRIMARY_TIERS)
sec["mg_minus_better_search"]["better_search_by_group"] = {g: better_search(g) for g in GROUPS}
sec["mg_minus_transcript_full"] = compare(
    "MindGraph @1,200 - whole transcript, medium+hard",
    {g: (primary_pairs[g][0], ctrl[g]["transcript_full"]) for g in GROUPS}, PRIMARY_TIERS)

# Secondary: Supermemory search_limit 64 replay.
sl64 = {}
for g in GROUPS:
    d = H / g / "sm" / "sl64" / "evaluated"
    f = sorted(d.glob("*.jsonl")) if d.exists() else []
    sl64[g] = rows(f[0], adapter="supermemory-natural") if f else None
sec["mg_minus_sm_sl64"] = compare("MindGraph - Supermemory search_limit 64, 1,200 tokens, medium+hard",
                                  {g: (primary_pairs[g][0], sl64[g]) for g in GROUPS}, PRIMARY_TIERS)
sec["sm_sl64_minus_sm_default"] = compare("Supermemory search_limit 64 - default 10, 1,200 tokens, medium+hard",
                                          {g: (sl64[g], primary_pairs[g][1]) for g in GROUPS}, PRIMARY_TIERS)
result["secondary"] = sec

# Means per arm on the primary worlds (valid trials only), per group.
arms = {}
for g in GROUPS:
    mg, sm = primary_pairs[g]
    a = {"mindgraph": mg, "supermemory": sm, "supermemory_sl64": sl64[g], **ctrl[g]}
    arms[g] = {}
    for name, r in a.items():
        if r is None:
            continue
        v = [x["acc"] for x in r.values() if x["tier"] in PRIMARY_TIERS and x["valid"]]
        arms[g][name] = {"mean": statistics.fmean(v) if v else None, "valid": len(v),
                         "invalid": sum(1 for x in r.values() if x["tier"] in PRIMARY_TIERS and not x["valid"])}
result["arm_means_primary_worlds"] = arms

OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
p = result["primary"]
print(json.dumps({"primary_test": p["test"], "per_group": {g: {k: v.get(k) for k in ("value", "left_out", "counted", "win_loss_tie")} for g, v in p["per_group"].items()}, "world_wlt": p["world_win_loss_tie"], "sensitivity": p["sensitivity_test"]}, indent=1))
