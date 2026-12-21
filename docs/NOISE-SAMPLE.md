# Noise sample (how often does it cry wolf?)

Run on 21 Dec 2026, version 0.1.0, macOS, Python 3.11, over **168 folders**: well-known open-source projects
(Python libraries, CLI tools, web and desktop apps) that were already cloned on one developer's laptop.
Nothing was installed, built or executed.

```bash
python3 tools/sample_run.py ~/path/to/clones/*/
# 168 folders: high=1 medium=38 info/none=129
```

| highest finding | repos | what it was |
|---|---|---|
| high | 1 | two `.woff2` "font" files that contain a saved HTTP 404 error message instead of a font (a real bug in that repo, so a correct catch) |
| medium | 38 | mostly git/URL dependencies, custom npm registries, `build-backend` paths inside the repo, devcontainer commands, Claude hooks, minified-looking blobs in non-minified files, a few very large files in auto-run places |
| info / nothing | 129 | |

## Limits of this number

- It is one person's collection, not a random sample of GitHub. It leans towards well-maintained projects, so
  messy hobby repos would probably look worse.
- It measures false alarms only. It says nothing about detection rate: no real malware was used.
- The folder list is not published. Run the command above on your own clones to get your own number, and open
  an issue for any `high` that looks wrong.
- The rules were tuned after a first run on this same collection (minified libraries, signing scripts and test fixtures
  were being flagged), so the numbers are friendlier than a fresh set would give.
