#!/usr/bin/env python3
"""Measure exact renderer wrappers on development inputs; never a primary read."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cogmembench.experiments.subject_resolution import (
    DEVELOPMENT_SEEDS,
    SERVER_REQUEST,
    generate_world,
    count_tokens,
    digest,
)
from cogmembench.experiments.subject_runner import write_new, target_renderer_fixture
from cogmembench.experiments import subject_resolution

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--snapshot-binary", type=Path, required=True)
parser.add_argument("--directory", type=Path, required=True)
args = parser.parse_args()
args.directory.mkdir(parents=True, exist_ok=False)
rows = []
for seed in DEVELOPMENT_SEEDS:
    world = generate_world(seed)
    fixture = target_renderer_fixture(world)
    chunks = fixture["chunks"]

    def render(name, value):
        path = args.directory / (name + ".json")
        write_new(path, value)
        output = json.loads(
            subprocess.check_output(
                [str(args.snapshot_binary), "render-fixture", str(path)], text=True
            )
        )
        write_new(args.directory / (name + "-rendered.json"), output)
        return output

    actual = render(str(seed), fixture)
    units = []
    for i, chunk in enumerate(chunks):
        text = render(f"{seed}-single-{i}", dict(fixture, chunks=[chunk]))["context_text"]
        assert chunk["content"] in text
        start = text.index("[transcript")
        end = text.index(chunk["content"]) + len(chunk["content"])
        units.append(text[start:end])
        prefix = text[:start]
        suffix = text[end:]
    # Measure full units with one actual shared header/footer. This composition is
    # a construction-envelope diagnostic; it is never used as an arm context.
    envelope = prefix + "\n".join(units) + suffix
    target = sum(count_tokens(c["content"].removeprefix("User: ")) for c in chunks)
    row = {
        "seed": seed,
        "target_tokens": target,
        "measured_wrapper_tokens": count_tokens(envelope) - target,
        "all_source_envelope_tokens": count_tokens(envelope),
        "envelope_fits": count_tokens(envelope) <= 1200,
        "actual_rendered_tokens": count_tokens(actual["context_text"]),
        "actual_complete_sources": sum(c["content"] in actual["context_text"] for c in chunks),
        "actual_omitted": actual["omitted"],
        "actual_sha256": digest(actual["context_text"].encode()),
    }
    rows.append(row)
    assert row["envelope_fits"] and row["measured_wrapper_tokens"] <= 330
    assert row["actual_complete_sources"] == 5 and row["actual_rendered_tokens"] <= 1200
    row["requested_max_tokens"] = SERVER_REQUEST
write_new(
    args.directory / "audit.json",
    dict(
        rows=rows,
        snapshot_sha256=digest(args.snapshot_binary.read_bytes()),
        generator_sha256=digest(Path(subject_resolution.__file__).read_bytes()),
    ),
)
print(json.dumps(rows, indent=2))
