"""World recipes: how a world was built, read from the world itself.

The headroom gate measures worlds by stratum (family, tier, recipe). A release may use a
stratum only if that exact stratum passed, so the recipe must name every option that can change
what search finds: the world schema, background history, how the subject is referred to,
lexical traps, session length, the recursive variant, aggregation, read budgets and the answer
schema. Committed worlds get a recipe without regeneration.
"""

from __future__ import annotations

from typing import Any

from .schema import Scenario

SCHEMA_KEYS = ("cognitive_world_schema", "recursive_world_schema", "decision_world_schema")


def _schema(hidden: dict[str, Any]) -> int | None:
    for key in SCHEMA_KEYS:
        if hidden.get(key) is not None:
            return int(hidden[key])
    return None


def _references(hidden: dict[str, Any]) -> str:
    if hidden.get("subject_references"):
        return "disjoint"
    if hidden.get("subject_alias"):
        return "alias"
    return "identifier"


def _session_turns(hidden: dict[str, Any]) -> int | None:
    turns = hidden.get("session_turns")
    if isinstance(turns, dict) and turns.get("turns") is not None:
        return int(turns["turns"])
    return None


def _read_budgets(hidden: dict[str, Any]) -> list[int]:
    budgets = hidden.get("checkpoint_read_budgets") or {}
    return sorted({int(value) for value in budgets.values()})


def world_recipe(scenario: Scenario) -> dict[str, Any]:
    """The options a world was built with. The release key and holdout preface are not part."""
    hidden = scenario.hidden_world
    tier = hidden.get("difficulty_tier")
    return {
        "family": scenario.public.family,
        "tier": str(tier) if tier is not None else "untiered",
        "schema": _schema(hidden),
        "answer_schema": int(hidden.get("answer_schema") or 1),
        "recursive_variant": str(hidden.get("recursive_variant") or "classic"),
        "aggregation": bool(hidden.get("aggregation")),
        "read_budgets": _read_budgets(hidden),
        "background": "background_history" in hidden,
        "references": _references(hidden),
        "lexical_traps": "lexical_trap" in hidden,
        "session_turns": _session_turns(hidden),
    }


def recipe_label(scenario: Scenario) -> str:
    """A short label, e.g. ``v2+background+alias`` or ``v3+background+disjoint+traps+turns5``."""
    recipe = world_recipe(scenario)
    parts = [f"v{recipe['schema']}" if recipe["schema"] is not None else "v?"]
    if recipe["answer_schema"] != 1:
        parts.append(f"schema{recipe['answer_schema']}")
    if recipe["recursive_variant"] != "classic":
        parts.append(recipe["recursive_variant"])
    if recipe["aggregation"]:
        parts.append("agg")
    if recipe["read_budgets"]:
        parts.append("b" + "-".join(str(value) for value in recipe["read_budgets"]))
    if recipe["background"]:
        parts.append("background")
    if recipe["references"] != "identifier":
        parts.append(recipe["references"])
    if recipe["lexical_traps"]:
        parts.append("traps")
    if recipe["session_turns"] is not None:
        parts.append(f"turns{recipe['session_turns']}")
    return "+".join(parts)


def stratum_of(scenario: Scenario) -> str:
    """The gate stratum: ``family/tier/recipe``."""
    recipe = world_recipe(scenario)
    return f"{recipe['family']}/{recipe['tier']}/{recipe_label(scenario)}"
