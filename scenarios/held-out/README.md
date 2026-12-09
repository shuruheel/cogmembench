# Held-out commitments

A file here, `<name>.commitment.json`, is the public commitment to a held-out world set. It holds
each held-out world's sha256 and public hash, its family and difficulty tier, the generate recipe,
the generator commit, the open seeds, and a sha256 over the held-out seeds and a secret nonce. It
holds no held-out seed, no scenario id and no event text.

The held-out worlds and their seeds are not in this repository. `split-worlds` writes them to
`<artifacts root>/held-out/<name>/`, outside the git tree. A test fails if any JSONL file under
`scenarios/` or `results/` holds a committed held-out world or a raw row for one. See
`docs/HELD_OUT.md`.

A `<name>.reveal.json` beside a commitment is its private manifest, published at reveal: the
held-out seeds and the nonce. A revealed set is open. See "Reveal" in `docs/HELD_OUT.md`.
