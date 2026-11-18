"""One durable place for benchmark artifacts (saved graphs, campaign output), outside every worktree.

Graphs kept in a scratch directory or a git worktree have been lost before, so the default root
is under the home directory and never inside the repository. ``$COGMEMBENCH_ARTIFACTS_DIR``
overrides it.
"""

from __future__ import annotations

import os
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ARTIFACTS_ENV = "COGMEMBENCH_ARTIFACTS_DIR"


class InsufficientDisk(RuntimeError):
    """Writing would leave less free space than allowed."""


def default_artifacts_root() -> Path:
    """``$COGMEMBENCH_ARTIFACTS_DIR``, else ``~/.local/share/cogmembench``."""
    value = os.environ.get(ARTIFACTS_ENV, "").strip()
    return Path(value).expanduser() if value else Path.home() / ".local" / "share" / "cogmembench"


def graphs_root(root: Path) -> Path:
    """Where saved graphs live under an artifacts root."""
    return Path(root) / "graphs"


def check_free_space(
    path: Path | str,
    *,
    needed_bytes: int = 0,
    min_free_bytes: int = 1 << 30,
    disk_usage: Callable[[Any], Any] = shutil.disk_usage,
) -> None:
    """Raise ``InsufficientDisk`` when writing ``needed_bytes`` under ``path`` would leave less
    than ``min_free_bytes`` free. ``path`` is measured at its nearest existing ancestor."""
    target = Path(path)
    while not target.exists() and target != target.parent:
        target = target.parent
    free = int(disk_usage(target).free)
    if free - needed_bytes < min_free_bytes:
        raise InsufficientDisk(
            f"writing {needed_bytes} bytes would leave {free - needed_bytes} bytes free under "
            f"{path}; at least {min_free_bytes} must stay free"
        )


def wait_for_health(
    base_url: str,
    *,
    timeout: float,
    poll: float = 0.5,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    """Poll ``{base_url}/health`` until it answers 2xx; raise ``TimeoutError`` after ``timeout``
    seconds."""
    url = base_url.rstrip("/") + "/health"
    deadline = monotonic() + timeout
    while True:
        try:
            with opener(url, timeout=min(2.0, max(timeout, 0.1))) as response:
                if 200 <= getattr(response, "status", 200) < 300:
                    return
        except (urllib.error.URLError, OSError, ValueError):
            pass
        if monotonic() >= deadline:
            raise TimeoutError(f"{url} did not answer healthy within {timeout} seconds")
        sleep(poll)
