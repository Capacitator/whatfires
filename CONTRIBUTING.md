# Contributing

Small, boring, well-tested changes are the best kind.

## Setup

```bash
git clone https://github.com/Capacitator/whatfires && cd whatfires
python3 -m unittest discover -s tests -v     # no dependencies, Python 3.10+
python3 -m whatfires examples/fake-interview-repo
```

## Adding a detector (the most useful contribution)

1. Write a method in `whatfires/scan.py` named after the place it looks at (`def vscode_tasks`, `def mcp`...)
   and wire it into the `run()` dispatch.
2. Report with `self.add(severity, when, rule, title, path, line, detail, snippet)`.
   `when` is one of `open`, `install`, `build`, `commit`, `shell`, `ci`: *when does this thing run?*
3. Add tests to `tests/test_scan.py`: one that **must** be flagged, and one **look-alike that must stay quiet**.
   A detector without a "stays quiet" test will not be merged.
4. Document it in `docs/WHAT-IT-CHECKS.md`.

## Rules of the project

- **Never execute, import or `eval` anything from the scanned folder.** Read files as text only.
- **Standard library only.** No dependencies, no network calls.
- **False positives are bugs.** Severity `high` must mean "a normal project would not do this".
  Run the tool on a few well-known repos before sending a PR and say what it printed.
- Keep wording plain. People reading the output are often students or job seekers, not security staff.
