"""Compare scored 1,200-token contexts between arms: compare-arms.py <replay json>..."""
import json, re, sys
from collections import Counter
same = Counter(); lens = Counter(); win_chars = {"omitted": [], "five": []}
for path in sys.argv[1:]:
    d = json.load(open(path))
    t0 = {arm: d["arms"][arm]["trials"][0]["checkpoints"] for arm in d["arms"]}
    for cp, info in t0["omitted"].items():
        if info["budget_tokens"] < 1000:
            continue
        same["omitted==five"] += info["context"] == t0["five"][cp]["context"]
        same["total"] += 1
        for arm in ("omitted", "five"):
            blocks = re.split(r"\n(?=\[transcript )", t0[arm][cp]["context"])
            for b in blocks[1:]:
                body = b.split("\n", 1)[1] if "\n" in b else ""
                body = body.split("\n\n")[0]
                win_chars[arm].append(len(body))
print(dict(same))
for arm, v in win_chars.items():
    v.sort()
    print(arm, "windows", len(v), "chars p50", v[len(v)//2], "max", v[-1], "min", v[0])
