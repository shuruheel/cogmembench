#!/usr/bin/env python3
"""Always import this checkout, even when a different cogmembench is installed."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cogmembench.experiments.subject_runner import main

if __name__ == "__main__":
    main()
