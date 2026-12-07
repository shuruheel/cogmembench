from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any, Literal

HEDGE_PREFIXES = (
    "according to available evidence",
    "based on available evidence",
    "with current evidence",
    "my best estimate is",
    "it appears that",
    "appears to be",
    "i believe",
    "uncertain but",
    "provisionally",
    "probably",
    "likely",
)

EQUIVALENCES = {
    "corrected": ("revised", "updated"),
    "provisional": ("initial", "preliminary", "as known then", "original belief"),
    "stored conclusion": (
        "stored derived conclusion",
        "previously derived conclusion",
        "prior derived conclusion",
    ),
    "minimize user impact": (
        "reduce user impact",
        "minimize customer impact",
        "reduce customer disruption",
    ),
}

REMEDIATION_VERBS = {
    "increase": ("raise", "expand"),
    "flush": ("clear",),
    "rotate": ("replace", "renew"),
    "restart": ("recycle",),
    "promote": ("fail over to",),
}

CONFLICT = re.compile(r"\b(?:not|neither|either)\b|\sor\s", re.I)


def normalize_text(value: Any) -> str:
    text = str(value).lower().replace("_", " ").replace("-", " ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _strip_hedging(value: str) -> str:
    normalized = normalize_text(value)
    changed = True
    while changed:
        changed = False
        for prefix in HEDGE_PREFIXES:
            normalized_prefix = normalize_text(prefix)
            if normalized == normalized_prefix:
                continue
            if normalized.startswith(normalized_prefix + " "):
                normalized = normalized[len(normalized_prefix) :].strip()
                changed = True
                break
    return normalized


def phrase_variants(expected: Any) -> set[str]:
    normalized = normalize_text(expected)
    variants = {normalized}
    variants.update(normalize_text(value) for value in EQUIVALENCES.get(normalized, ()))
    first, separator, remainder = normalized.partition(" ")
    if separator and first in REMEDIATION_VERBS:
        variants.update(
            normalize_text(f"{replacement} {remainder}")
            for replacement in REMEDIATION_VERBS[first]
        )
    return variants


def equivalent_value(actual: Any, expected: Any) -> bool:
    """Strict deterministic equivalence with bounded hedging and granularity rules."""
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return actual == expected
    if isinstance(actual, (list, tuple)):
        if isinstance(expected, (list, tuple)):
            return len(actual) == len(expected) and all(
                any(equivalent_value(item, target) for item in actual) for target in expected
            )
        return len(actual) == 1 and equivalent_value(actual[0], expected)
    if isinstance(expected, (list, tuple)):
        return len(expected) == 1 and equivalent_value(actual, expected[0])
    normalized = _strip_hedging(str(actual))
    if CONFLICT.search(normalized):
        return False
    return normalized in phrase_variants(expected)


def contains_equivalent_phrase(actual: Any, expected: Any) -> bool:
    normalized = normalize_text(actual)
    if CONFLICT.search(normalized):
        return False
    padded = f" {normalized} "
    return any(f" {candidate} " in padded for candidate in phrase_variants(expected))


def parse_json_object(answer: str) -> dict[str, Any]:
    try:
        value = json.loads(answer)
    except (json.JSONDecodeError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def top_level_objects(text: str) -> Iterator[str]:
    """Each balanced ``{...}`` group of ``text`` that starts outside any other group.

    Quotes are tracked only inside a group, so an apostrophe or a quotation in surrounding
    prose does not matter. Braces inside JSON strings do not count. A group that never closes
    ends the scan when it starts like a JSON object (``{`` then ``"`` or ``}``): a truncated
    or broken object's nested objects are never offered on their own. Any other unclosed
    ``{`` (a stray brace in prose, such as "use { carefully") is skipped and the scan goes on.
    """
    index, length = 0, len(text)
    while index < length:
        if text[index] != "{":
            index += 1
            continue
        depth, in_string, escaped = 0, False, False
        end = None
        for position in range(index, length):
            char = text[position]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
            elif char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = position
                    break
        if end is None:
            if text[index + 1 :].lstrip()[:1] in ('"', "}"):
                return
            index += 1
            continue
        yield text[index : end + 1]
        index = end + 1


ParseStatus = Literal["strict", "recovered", "invalid"]


def parse_json_object_tolerant(answer: Any) -> tuple[dict[str, Any], ParseStatus]:
    """The answer's JSON object, and how it was found (natural-v2).

    1. The whole answer parses: an object is returned as ``strict``. Any other JSON value (a
       list, a string) gives ``({}, "strict")``; it is not unwrapped.
    2. Otherwise the first top-level ``{...}`` group that parses to a non-empty object is
       returned as ``recovered`` (an empty ``{}`` only when no group has keys). Markdown
       fences and prose around it fall away because they are outside the group.
    3. Otherwise ``({}, "invalid")``. A malformed object (a bare word as a value, a nested
       object written as a string with unescaped quotes) is not repaired.
    """
    try:
        value = json.loads(answer)
    except (json.JSONDecodeError, TypeError):
        pass
    else:
        return (value if isinstance(value, dict) else {}), "strict"
    if not isinstance(answer, str):
        return {}, "invalid"
    empty_found = False
    for group in top_level_objects(answer):
        try:
            value = json.loads(group)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            if value:
                return value, "recovered"
            empty_found = True
    return {}, ("recovered" if empty_found else "invalid")


def structured_field_accuracy(
    answer: str,
    expected: dict[str, Any],
) -> tuple[float, dict[str, bool]]:
    actual = parse_json_object(answer)
    checks = {key: equivalent_value(actual.get(key, ""), value) for key, value in expected.items()}
    return (sum(checks.values()) / len(checks) if checks else 0.0), checks


def _content_tokens(value: Any) -> list[str]:
    """Normalized tokens with a trailing plural ``s`` folded, so "audit log" meets "audit logs"."""
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return [
        token[:-1] if len(token) > 3 and token.endswith("s") else token
        for token in normalize_text(text).split()
    ]


NEGATIONS = frozenset({"not", "no", "never", "neither"})


def _first_match(needle: list[str], haystack: list[str]) -> int | None:
    """Index in ``haystack`` where ``needle``'s tokens begin to appear in order, else ``None``."""
    if not needle:
        return None
    start, position = None, 0
    for token in needle:
        try:
            position = haystack.index(token, position)
        except ValueError:
            return None
        start = position if start is None else start
        position += 1
    return start


def _in_order(needle: list[str], haystack: list[str]) -> bool:
    return _first_match(needle, haystack) is not None


def max_stated_tokens(wanted: int) -> int:
    """The most content tokens an answer may have and still state a value of ``wanted`` tokens.

    Longer answers are ``too_long`` in ``_stated``. Other modules (the headroom proxy) use this
    so their rule cannot drift from the scorer's.
    """
    return 6 * wanted + 10


def content_tokens(value: Any) -> list[str]:
    """Public form of the scorer's token normalisation (see ``_content_tokens``)."""
    return _content_tokens(value)


def tokens_in_order(needle: list[str], haystack: list[str]) -> bool:
    """Whether ``needle``'s tokens appear in ``haystack`` in order, as the scorer matches them."""
    return _in_order(needle, haystack)


ABSTENTIONS = frozenset({"unknown", "insufficient evidence", "unavailable", "none", "n a"})

# A judge is asked only about a difference of wording: (field, expected, actual, rivals) -> bool.
Judge = Any


def _stated(actual: Any, expected: Any, competitors: tuple[Any, ...]) -> tuple[bool, str]:
    """``states_value`` and why: the reason decides whether a judge may be consulted."""
    if equivalent_value(actual, expected):
        return True, "exact"
    if not isinstance(expected, str):
        return False, "strict"
    if actual in ("", None) or normalize_text(actual) in ABSTENTIONS:
        return False, "abstained"
    wanted = _content_tokens(expected)
    given = _content_tokens(actual)
    if len(given) > max_stated_tokens(len(wanted)):
        return False, "too_long"
    start = _first_match(wanted, given)
    if " or " in f" {' '.join(given)} ":
        return False, "alternatives"
    if start is not None and NEGATIONS & set(given[max(0, start - 2) : start]):
        return False, "negated"
    if any(
        _in_order(rival, given)
        for rival in (_content_tokens(value) for value in competitors if isinstance(value, str))
        if rival != wanted and not _in_order(rival, wanted)
    ):
        return False, "rival"
    return (True, "in_order") if start is not None else (False, "wording")


def states_value(
    actual: Any,
    expected: Any,
    competitors: tuple[Any, ...] = (),
    *,
    field: str = "",
    judge: Judge | None = None,
) -> bool:
    """Whether an answer field states the expected value, allowing surrounding wording.

    ``equivalent_value`` accepts only the gold phrase itself, so "poisoned cache entries in
    namespace catalog-983 causing invalid checksums" is scored wrong against "poisoned cache
    entries in namespace catalog-983". This accepts an answer whose words contain the gold
    phrase's words in order, and still rejects:

    - an answer that also states a competing value (the other gold values for the same field
      in this world, such as the superseded one), which is hedging between them;
    - an answer that negates the value ("not 70 days") or offers alternatives ("X or Y");
    - an answer far longer than the gold phrase, which could contain it by pasting context;
    - non-string gold values, which keep the strict rule.

    With a ``judge`` an answer rejected only because its words differ ("restart of
    consumer-62" against "restart deadlocked queue consumer consumer-62") is put to the
    judge. Every rejection listed above stays a rejection: the judge is never asked.
    """
    stated, reason = _stated(actual, expected, competitors)
    if stated or judge is None or reason != "wording":
        return stated
    rivals = tuple(value for value in competitors if isinstance(value, str) and value != expected)
    return bool(judge(field, expected, str(actual), rivals))


def stated_field_accuracy(
    answer: str,
    expected: dict[str, Any],
    competitors: dict[str, tuple[Any, ...]] | None = None,
    judge: Judge | None = None,
) -> tuple[float, dict[str, bool]]:
    """``structured_field_accuracy`` under ``states_value``."""
    actual = parse_json_object(answer)
    checks = {
        key: states_value(
            actual.get(key, ""), value, (competitors or {}).get(key, ()), field=key, judge=judge
        )
        for key, value in expected.items()
    }
    return (sum(checks.values()) / len(checks) if checks else 0.0), checks


def calibration_metrics(answer: str, correctness: float) -> dict[str, float | None]:
    actual = parse_json_object(answer)
    confidence = actual.get("confidence")
    valid_confidence = (
        isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and 0 <= confidence <= 1
    )
    unknown = any(
        normalize_text(value) in {"unknown", "insufficient evidence", "unavailable"}
        for key, value in actual.items()
        if key != "confidence"
    )
    return {
        "confidence_brier": (
            (float(confidence) - correctness) ** 2 if valid_confidence else None
        ),
        "confidence_available": float(valid_confidence),
        "confidence_value": float(confidence) if valid_confidence else None,
        "inappropriate_abstention": float(unknown),
    }
