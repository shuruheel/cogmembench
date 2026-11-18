"""Entry point for one campaign unit, run in its own process by ``SubprocessUnitExecutor``.

    python -m cogmembench.runners.campaign_unit --spec <unit_dir>/unit.json --results-root <dir>

Reads ``unit.json``, runs the unit's world file through ``CognitiveV2Runner`` and prints the
run manifest as one JSON line on stdout. Adapter settings arrive through the environment.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .campaign import UnitSpec, build_unit_runner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cogmembench.runners.campaign_unit")
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--results-root", type=Path, required=True)
    args = parser.parse_args(argv)
    unit = UnitSpec.from_dict(json.loads(args.spec.read_text(encoding="utf-8")))
    runner = build_unit_runner(unit, args.results_root)
    manifest = runner.run(Path(unit.world.path))
    sys.stdout.write(json.dumps(manifest, sort_keys=True, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
