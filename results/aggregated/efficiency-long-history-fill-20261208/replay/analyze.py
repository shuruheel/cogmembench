"""Analysis fixed by GATE.md. Usage: analyze.py replay.jsonl"""
import collections, itertools, json, statistics as st, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
valid = [r for r in rows if r.get("valid")]
print(f"rows {len(rows)}, invalid {len(rows)-len(valid)}, cost ${sum(r.get('cost_usd') or 0 for r in rows):.4f}, models {sorted({r.get('served_model') for r in valid})}")
by = collections.defaultdict(lambda: collections.defaultdict(dict))
for r in valid:
    by[r["arm"]][r["world"]][r["trial"]] = r["answer_accuracy"]
world_mean = {a: {w: st.mean(t.values()) for w, t in ws.items() if len(t) >= 3} for a, ws in by.items()}
print("\narm     mean   one-trial group means (5)              sd     range   mean within-world sd")
for a in ("n1200", "c2400", "f2400", "c3456", "f4800", "f9600"):
    per_trial = [st.mean(by[a][w][k] for w in by[a] if k in by[a][w]) for k in range(5)]
    wsd = st.mean(st.pstdev(t.values()) for t in by[a].values())
    print(f"{a:7} {st.mean(world_mean[a].values()):.3f}  {' '.join(f'{x:.3f}' for x in per_trial)}   {st.stdev(per_trial):.3f}  {max(per_trial)-min(per_trial):.3f}   {wsd:.3f}")
def signflip(d):
    obs = abs(sum(d)); n = len(d)
    return sum(abs(sum(s*x for s, x in zip(sg, d))) >= obs - 1e-12 for sg in itertools.product((1, -1), repeat=n)) / 2**n
print("\ncomparison        base   cand   diff    W-L-T    sign-flip p   worlds")
for cand, base in (("f2400", "c2400"), ("f4800", "c3456"), ("f9600", "c3456"), ("f9600", "f4800")):
    ws = sorted(set(world_mean[cand]) & set(world_mean[base]))
    d = [world_mean[cand][w] - world_mean[base][w] for w in ws]
    w_ = sum(x > 1e-9 for x in d); l_ = sum(x < -1e-9 for x in d)
    tag = "" if (cand, base) != ("f9600", "f4800") else "  (not in the gate; descriptive)"
    print(f"{cand}-{base:6}  {st.mean(world_mean[base][w] for w in ws):.3f}  {st.mean(world_mean[cand][w] for w in ws):.3f}  {st.mean(d):+.3f}   {w_}-{l_}-{len(d)-w_-l_}     {signflip(d):.3f}        {len(ws)}{tag}")
print("\nper-world diffs f4800-c3456:", " ".join(f"{world_mean['f4800'][w]-world_mean['c3456'][w]:+.2f}" for w in sorted(world_mean['f4800'])))
print("per-world diffs f9600-c3456:", " ".join(f"{world_mean['f9600'][w]-world_mean['c3456'][w]:+.2f}" for w in sorted(world_mean['f9600'])))
