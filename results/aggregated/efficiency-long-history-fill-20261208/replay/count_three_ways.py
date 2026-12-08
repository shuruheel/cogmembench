"""Count stored read contexts three ways. Usage: count_three_ways.py contexts.json

contexts.json: [{"arm", "budget", "context"}, ...], the ``retrievals.audit.context`` of raw rows.
Needs ``tiktoken``. Prints, per arm and budget, the benchmark's count (``count_tokens``), the
o200k_base count (the reader's tokenizer family) and each as a share of the budget.
"""
import collections
import json
import re
import statistics
import sys

import tiktoken

TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)  # cogmembench.telemetry.tokens
encoding = tiktoken.get_encoding("o200k_base")
groups = collections.defaultdict(list)
for row in json.load(open(sys.argv[1])):
    groups[(row["arm"], row["budget"])].append(row["context"])
for (arm, budget), texts in sorted(groups.items()):
    bench = statistics.mean(len(TOKEN_RE.findall(text)) for text in texts)
    real = statistics.mean(len(encoding.encode_ordinary(text)) for text in texts)
    print(f"{arm:12}{budget:>6}{len(texts):>4}{bench:>7.0f}{real:>7.0f}"
          f"{100 * bench / budget:>6.0f}%{100 * real / budget:>6.0f}%")
