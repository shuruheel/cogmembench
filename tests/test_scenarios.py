from __future__ import annotations

import json

from cogmembench.scenarios.generators import generate_suite
from cogmembench.scenarios.schema import model_view


def test_generation_is_deterministic():
    a = generate_suite("smoke", 42, 2, [42], 8)
    b = generate_suite("smoke", 42, 2, [42], 8)
    assert [row.to_dict() for row in a] == [row.to_dict() for row in b]
    assert len(a) == 8


def test_public_model_view_excludes_hidden_state():
    scenario = generate_suite("smoke", 42, 1, [42], 8)[0]
    encoded = json.dumps(model_view(scenario.public))
    assert "hidden_world" not in encoded
    assert "expected_answer" not in encoded
    assert "durable" not in encoded


def test_development_has_ten_variants_per_family_and_three_seeds():
    rows = generate_suite("development", 42, 10, [41, 42, 43], 8)
    assert len(rows) == 120
    counts = {}
    for row in rows:
        counts[row.public.family] = counts.get(row.public.family, 0) + 1
    assert set(counts.values()) == {30}

