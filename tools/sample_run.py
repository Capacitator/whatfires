"""Run whatfires over many repos and print how noisy it is.

    python3 tools/sample_run.py ~/code/*/        # your own clones, read-only
"""
import collections
import json
import subprocess
import sys

worst = collections.Counter()
highs = []
for d in sys.argv[1:]:
    out = subprocess.run([sys.executable, "-m", "whatfires", d, "--json"], capture_output=True, text=True).stdout
    try:
        r = json.loads(out)
    except ValueError:
        continue
    worst[r["worst"]] += 1
    if r["worst"] == "high":
        highs.append((d, [(f["rule"], f["path"]) for f in r["findings"] if f["severity"] == "high"][:3]))
total = sum(worst.values())
print(f"{total} folders: high={worst['high']} medium={worst['medium']} info/none={worst['none'] + worst['info']}")
for d, h in highs:
    print("HIGH in", d, h)
