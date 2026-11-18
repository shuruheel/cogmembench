Golden output of `compare-v2 --controls controls.jsonl --system system.jsonl` from the code at
9d2b531 (origin/main before p7). `tests/test_amortised_cost.py` checks that compare-v2 without
`--amortise` or `--sweep` still prints these bytes. In `expected.json` the input paths read
`<dir>`. The inputs are `_controls` and the Supermemory rows in that test.
