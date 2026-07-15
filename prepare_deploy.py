#!/usr/bin/env python3
"""Snapshot the OneDrive source workbooks into ./data/ for deployment.

The cloud can't read your OneDrive paths, so this copies the three Excel
files into the repo. Re-run it (then commit + push) whenever the source
data refreshes — that's the deploy-time data refresh workflow.
"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spend_processor import WORKSHEET, WORKSHEET2, WORKSHEET_CV  # noqa: E402

DATA = Path(__file__).parent / "data"
DATA.mkdir(exist_ok=True)

copied = 0
for src in (WORKSHEET, WORKSHEET2, WORKSHEET_CV):
    if not src.exists():
        print(f"✗ missing source: {src}")
        continue
    dest = DATA / src.name
    shutil.copy2(src, dest)
    print(f"✓ {src.name}  ({dest.stat().st_size // 1024} KB)")
    copied += 1

print(f"\n{copied}/3 workbooks snapshotted into {DATA}/")
print("Next: git add data/ && git commit && git push  →  the host redeploys with fresh data.")
