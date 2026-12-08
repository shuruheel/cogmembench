"""Token counts.

Two things are counted here, and they are kept apart:

- **Read budgets**: what a checkpoint may show the agent (a memory read, a transcript window,
  a control's search results). ``count_tokens`` and ``truncate_tokens`` use the run's *budget
  counter*, the same for every arm.
- **World sizes and estimates**: how long a generated history is, the tier's ratio rules, cost
  estimates. ``count_words`` and ``truncate_words`` always use the word counter, so worlds and
  their checks do not change with the budget counter.

Budget counters:

- ``words`` (default): one token per word or punctuation mark. Every result up to 2026-12-08
  used it. On the long-history tier's read contexts it gives 14 to 19% fewer tokens than
  o200k_base (results/aggregated/efficiency-long-history-replay-20261208.md), so an arm that
  fills a ``words`` budget shows the agent more than that many model tokens.
- ``o200k``: tiktoken's ``o200k_base`` encoding (the GPT-4o and GPT-5 family's). Needs the
  ``tiktoken`` package (``pip install -e ".[o200k]"``).

The counter is process-wide: ``COGMEMBENCH_BUDGET_COUNTER`` sets it at start, ``use_counter``
changes it, ``using_counter`` changes it for a block. A run records the counter it used.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)

BUDGET_COUNTER_ENV = "COGMEMBENCH_BUDGET_COUNTER"
DEFAULT_COUNTER = "words"


def count_words(text: str) -> int:
    """The word counter: one token per word or punctuation mark. Never changes with the run."""
    return len(TOKEN_RE.findall(text or ""))


def truncate_words(text: str, limit: int) -> str:
    """The longest prefix of at most ``limit`` word-counter tokens."""
    if limit <= 0:
        return ""
    matches = list(TOKEN_RE.finditer(text or ""))
    if len(matches) <= limit:
        return text
    return text[: matches[limit - 1].end()].rstrip()


@cache
def _o200k():
    try:
        import tiktoken
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise RuntimeError(
            'the o200k budget counter needs tiktoken: pip install -e ".[o200k]"'
        ) from exc
    return tiktoken.get_encoding("o200k_base")


def _count_o200k(text: str) -> int:
    return len(_o200k().encode_ordinary(text or ""))


def _truncate_o200k(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    encoding = _o200k()
    tokens = encoding.encode_ordinary(text or "")
    if len(tokens) <= limit:
        return text
    # A token prefix can end inside a character; drop what does not decode, then make sure the
    # prefix is one of ``text`` and still fits when counted again.
    prefix = encoding.decode(tokens[:limit]).rstrip("�")
    while prefix and (not text.startswith(prefix) or _count_o200k(prefix.rstrip()) > limit):
        prefix = prefix[:-1]
    return prefix.rstrip()


@dataclass(frozen=True)
class Counter:
    name: str
    count: Callable[[str], int]
    truncate: Callable[[str, int], str]
    # What a report prints after "counted in".
    label: str


COUNTERS: dict[str, Counter] = {
    "words": Counter("words", count_words, truncate_words, "words and punctuation marks"),
    "o200k": Counter("o200k", _count_o200k, _truncate_o200k, "o200k_base tokens"),
}


def _named(name: str) -> Counter:
    try:
        return COUNTERS[name]
    except KeyError:
        raise ValueError(
            f"unknown budget counter {name!r}; expected one of {sorted(COUNTERS)}"
        ) from None


_active: Counter = COUNTERS[DEFAULT_COUNTER]


def active_counter() -> str:
    """The name of the budget counter in use."""
    return _active.name


def counter_label(name: str | None = None) -> str:
    return (_named(name) if name else _active).label


def use_counter(name: str) -> None:
    """Set the budget counter for the process. ``o200k`` loads its encoding here, so a missing
    package or encoding fails before anything runs."""
    global _active
    counter = _named(name)
    counter.count("")
    _active = counter


@contextmanager
def using_counter(name: str) -> Iterator[None]:
    """Use a budget counter for a block, then restore the one before."""
    previous = _active.name
    use_counter(name)
    try:
        yield
    finally:
        use_counter(previous)


def count_tokens(text: str) -> int:
    """Tokens of ``text`` by the run's budget counter."""
    return _active.count(text)


def joined_tokens(used: int, kept: Sequence[str], text: str) -> int:
    """Tokens of ``kept`` and ``text`` joined by newlines, where ``used`` is that count for
    ``kept`` alone. A read is counted as the agent is shown it: its items joined by newlines.
    A newline is no token to the word counter, so there the items simply add up; to another
    counter it can be one, so the joined text is counted."""
    if _active.name == DEFAULT_COUNTER:
        return used + count_words(text)
    return _active.count("\n".join((*kept, text)))


def truncate_joined(used: int, kept: Sequence[str], text: str, budget: int) -> str:
    """The longest prefix of ``text`` that, joined after ``kept``, stays within ``budget``."""
    limit = budget - used
    cut = truncate_tokens(text, limit)
    while cut and joined_tokens(used, kept, cut) > budget:
        limit -= 1
        cut = truncate_tokens(text, limit)
    return cut


def truncate_tokens(text: str, limit: int) -> str:
    """The longest prefix of at most ``limit`` tokens by the run's budget counter."""
    return _active.truncate(text, limit)


def count_messages(messages: list[dict[str, object]]) -> int:
    total = 0
    for message in messages:
        total += 4 + count_tokens(str(message.get("content", "")))
    return total + 2


# A counter named in the environment is set here, at import: its encoding loads now, so a
# missing package fails before a run has ingested anything.
if _requested := os.environ.get(BUDGET_COUNTER_ENV, "").strip():
    try:
        use_counter(_requested)
    except ValueError as exc:
        raise ValueError(f"{BUDGET_COUNTER_ENV}: {exc}") from None
