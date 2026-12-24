"""Command line entry point."""
from __future__ import annotations

import argparse
import errno
import os
import sys

from . import __version__
from .model import SEVERITIES, SEV_RANK
from .report import render_json, render_markdown, render_text
from .scan import Scanner


def _windows_colour() -> bool:
    """Ask an older Windows console for colour. Without it, it prints the codes themselves."""
    try:
        import ctypes
        kernel, mode = ctypes.windll.kernel32, ctypes.c_ulong()
        out = kernel.GetStdHandle(-11)
        return bool(kernel.GetConsoleMode(out, ctypes.byref(mode)) and kernel.SetConsoleMode(out, mode.value | 4))
    except (ImportError, AttributeError, OSError):
        return False


def _wants_colour() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb" and (os.name != "nt" or _windows_colour())


def _show(text: str) -> None:
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError as e:
        # `... | head` has seen enough. Without this line, Python complains about it again when it ends.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        if e.errno not in (errno.EPIPE, errno.EINVAL):
            print(f"whatfires: cannot write the output: {e.strerror}", file=sys.stderr)
            raise SystemExit(2)


def main(argv=None) -> int:
    if sys.stdout is None:  # `whatfires >&-`
        sys.stdout = open(os.devnull, "w")
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("\nwhatfires: stopped", file=sys.stderr)
        return 130


def _main(argv) -> int:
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
    ap.add_argument("--no-color", action="store_true", help="no colour (also: set the variable NO_COLOR)")
    ap.add_argument("--color", action="store_true", help="force colour even when piped")
    ap.add_argument("--max-files", type=int, default=20000, metavar="N", help="stop after this many files, and say so (default: 20000)")
    ap.add_argument("--version", action="version", version=f"whatfires {__version__}")
    a = ap.parse_args(argv)
    try:
        report = Scanner(a.path, a.max_files, a.use_ignore_file).run()
    except NotADirectoryError:
        print(f"whatfires: not a folder: {a.path}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError) as e:  # the current folder was deleted, a name with 5,000 letters, a loop of links
        print(f"whatfires: cannot open {a.path[:200]}: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        # output sent to a file or pipe on Windows is often cp1252, and one name it cannot write would lose the whole report
        sys.stdout.reconfigure(**({"encoding": "utf-8"} if a.format == "json" else {"errors": "backslashreplace"}))
    if a.format == "json":
        text = render_json(report)
    elif a.format == "markdown":
        text = render_markdown(report, min_severity=a.min_sev)
    else:
        text = render_text(report, color=not a.no_color and (_wants_colour() or a.color), min_severity=a.min_sev)
    _show(text + "\n")
    if a.fail_on and any(SEV_RANK[f.severity] >= SEV_RANK[a.fail_on] for f in report.findings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
