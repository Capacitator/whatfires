"""Command line entry point."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .model import SEVERITIES, SEV_RANK
from .report import render_json, render_markdown, render_text
from .scan import Scanner


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="whatfires",
        description="Show what a repo will run when you open, install or build it. Never executes anything from the repo.")
    ap.add_argument("path", nargs="?", default=".", help="folder to inspect (default: current folder)")
    output = ap.add_mutually_exclusive_group()
    output.add_argument("--format", choices=("text", "json", "markdown"), default="text",
                        help="output format (default: text); markdown is for issues and chats")
    output.add_argument("--json", dest="format", action="store_const", const="json", help="alias for --format json")
    ap.add_argument("--min", choices=SEVERITIES, default="info", dest="min_sev", help="hide findings below this level")
    ap.add_argument("--fail-on", choices=SEVERITIES, help="exit 1 if any finding is at or above this level")
    ap.add_argument("--use-ignore-file", action="store_true",
                    help="leave out findings listed in .whatfires-ignore; only for repos you trust")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--color", action="store_true", help="force colour even when piped")
    ap.add_argument("--max-files", type=int, default=20000)
    ap.add_argument("--version", action="version", version=f"whatfires {__version__}")
    a = ap.parse_args(argv)
    try:
        report = Scanner(a.path, a.max_files, a.use_ignore_file).run()
    except NotADirectoryError:
        print(f"whatfires: not a folder: {a.path}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        # output sent to a file or pipe on Windows is often cp1252, and one name it cannot write would lose the whole report
        sys.stdout.reconfigure(**({"encoding": "utf-8"} if a.format == "json" else {"errors": "backslashreplace"}))
    if a.format == "json":
        print(render_json(report))
    elif a.format == "markdown":
        print(render_markdown(report, min_severity=a.min_sev))
    else:
        print(render_text(report, color=(a.color or sys.stdout.isatty()) and not a.no_color, min_severity=a.min_sev))
    if a.fail_on and any(SEV_RANK[f.severity] >= SEV_RANK[a.fail_on] for f in report.findings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
