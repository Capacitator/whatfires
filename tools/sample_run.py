"""Run whatfires over many repos and print how noisy it is.

    python3 tools/sample_run.py ~/code/*/        # your own clones, read-only
"""
import collections
import json
import os
import subprocess
import sys

WHATFIRES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "whatfires")
worst = collections.Counter()
highs, failed = [], []
for d in sys.argv[1:]:
    p = subprocess.run([sys.executable, WHATFIRES, d, "--json"], capture_output=True, text=True)
    try:
        r = json.loads(p.stdout)
    except ValueError:
        failed.append((d, p.stderr.strip()[-300:]))
        continue
    worst[r["worst"]] += 1
    if r["worst"] == "high":
        highs.append((d, [(f["rule"], f["path"]) for f in r["findings"] if f["severity"] == "high"][:3]))
total = sum(worst.values())
print(f"{total} folders: high={worst['high']} medium={worst['medium']} info/none={worst['none'] + worst['info']}")
for d, h in highs:
    print("HIGH in", d, h)
for d, why in failed:
    print("FAILED on", d, why, file=sys.stderr)
sys.exit(1 if failed or not total else 0)
