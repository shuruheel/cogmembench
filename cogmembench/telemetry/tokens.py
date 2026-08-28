from __future__ import annotations

import re

TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def count_tokens(text: str) -> int:
    """Stable fallback accounting; providers may supply authoritative counts."""
    return len(TOKEN_RE.findall(text or ""))


def truncate_tokens(text: str, limit: int) -> str:
    """Return the longest prefix containing at most ``limit`` fallback tokens."""
    if limit <= 0:
        return ""
    matches = list(TOKEN_RE.finditer(text or ""))
    if len(matches) <= limit:
        return text
    return text[: matches[limit - 1].end()].rstrip()


def count_messages(messages: list[dict[str, object]]) -> int:
    total = 0
    for message in messages:
        total += 4 + count_tokens(str(message.get("content", "")))
    return total + 2
