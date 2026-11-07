"""`python -m report results/<run_id>` — regenerate REPORT.md and charts from raw data."""

import sys
from pathlib import Path

from report.build import build

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m report <run_dir>")
    print(build(Path(sys.argv[1])))
