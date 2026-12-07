"""Registration of the hosted natural-mode vendor adapters (``mem0-natural``, ``zep-natural``).

``cli.py`` and the cognitive-v2 runner each need one branch for both adapters: the name list
and a builder that reads the key and settings from the environment.
"""

from __future__ import annotations

import os

from . import mem0_natural, zep_natural
from .mem0_natural import Mem0NaturalAdapter
from .zep_natural import ZepNaturalAdapter

NATURAL_VENDOR_ADAPTERS = ("mem0-natural", "zep-natural")
_MODULES = {"mem0-natural": mem0_natural, "zep-natural": zep_natural}


def api_key_env(name: str) -> str:
    """The environment variable that holds the adapter's API key."""
    return _MODULES[name].API_KEY_ENV


def build_natural_vendor_adapter(
    name: str, base_url: str | None = None
) -> Mem0NaturalAdapter | ZepNaturalAdapter:
    """The named adapter from the environment; ``RuntimeError`` names the key when it is empty."""
    if name == "mem0-natural":
        return Mem0NaturalAdapter.from_env(base_url)
    if name == "zep-natural":
        return ZepNaturalAdapter.from_env(base_url)
    raise ValueError(f"unknown natural vendor adapter: {name}")


def build_validation_adapter(
    name: str, base_url: str | None, *, live: bool
) -> Mem0NaturalAdapter | ZepNaturalAdapter:
    """The adapter for ``validate-adapter-v2``, which makes live, possibly billed calls.

    Validation ingests one event and reads it back on the real service, so it is refused
    unless the operator passes ``--live`` and the key is set.
    """
    if not live:
        raise SystemExit(
            f"{name} validation calls the hosted service and may be billed; pass --live to run it"
        )
    key_env = api_key_env(name)
    if not os.getenv(key_env, "").strip():
        raise SystemExit(f"{name} validation requires {key_env}")
    return build_natural_vendor_adapter(name, base_url)
