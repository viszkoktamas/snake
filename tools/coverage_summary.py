"""Report function and class coverage, which the terminal report leaves out.

Usage: ``coverage json`` followed by ``python tools/coverage_summary.py``.
A function counts as covered only when all its lines and branches are; a class
when all its methods are. The exit code is 1 unless everything is covered.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(report: Path = Path("coverage.json")) -> int:
    """Print the summary and return the exit code."""
    files = json.loads(report.read_text(encoding="utf-8"))["files"]
    incomplete = False
    for kind in ("functions", "classes"):
        # The unnamed region holds the module-level code.
        regions = {
            f"{path}: {name}": region["summary"]["percent_covered"]
            for path, details in files.items()
            for name, region in details[kind].items()
            if name
        }
        missing = [name for name, percent in regions.items() if percent < 100]
        print(f"{kind.capitalize()}: {len(regions) - len(missing)}/{len(regions)} covered")
        for name in missing:
            print(f"  incomplete: {name}")
        incomplete = incomplete or bool(missing)
    return int(incomplete)


if __name__ == "__main__":
    sys.exit(main())
