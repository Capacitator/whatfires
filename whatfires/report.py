"""Render a Report as terminal text, Markdown, or JSON."""
from __future__ import annotations

import json
import re
import textwrap

from .model import Report, SEV_RANK, WHEN_LABEL, WHEN_ORDER

COLORS = {"high": "\033[1;31m", "medium": "\033[1;33m", "info": "\033[2m", "reset": "\033[0m",
          "bold": "\033[1m", "green": "\033[1;32m", "dim": "\033[2m"}
TAG = {"high": "HIGH  ", "medium": "MEDIUM", "info": "info  "}


def render_json(report: Report) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def _one_line(text: str) -> str:
    """Without long gaps: with 60 spaces in a name, the rest of it is on the next line of the terminal, like a line of ours."""
    return re.sub(r"\s{3,}", " [...] ", text)


def _verdict(report: Report) -> str:
    return ", ".join(f"{sum(f.severity == s for f in report.findings)} {s}" for s in ("high", "medium", "info"))


def render_markdown(report: Report, min_severity: str = "info") -> str:
    # Keep repository-controlled text inside indented code blocks, even across newlines.
    def block(value):
        return textwrap.indent(value.replace("\x1b", ""), "    ")

    shown = [f for f in report.findings if SEV_RANK[f.severity] >= SEV_RANK[min_severity]]
    out = ["## whatfires", "", block(report.root), "",
           f"{report.files_seen} files looked at, nothing was executed.", "",
           f"**All findings:** {_verdict(report)}"]
    if not report.findings and report.ignored:
        out.extend(["", "Every finding is listed in .whatfires-ignore."])
    elif not report.findings:
        out.extend(["", "No known triggers found. This does not guarantee the folder is safe."])
    elif not shown:
        out.extend(["", f"No findings at or above {min_severity} severity."])
    for when in WHEN_ORDER:
        group = [f for f in shown if f.when == when]
        if not group:
            continue
        out.extend(["", f"### Runs {WHEN_LABEL[when]}"])
        for f in group:
            loc = f"{f.path}:{f.line}" if f.line else f.path
            lines = [f"{f.severity.upper()}  {f.title}", loc, f.detail, f.snippet]
            out.extend(["", block("\n".join(line for line in lines if line))])
    if report.notes:
        out.extend(["", "### Notes", "", block("\n".join(report.notes))])
    return "\n".join(out)


def render_text(report: Report, color: bool = False, min_severity: str = "info") -> str:
    def c(name, s):
        return f"{COLORS[name]}{s}{COLORS['reset']}" if color else s

    shown = [f for f in report.findings if SEV_RANK[f.severity] >= SEV_RANK[min_severity]]
    out = [c("bold", f"whatfires: {report.root}"), c("dim", f"{report.files_seen} files looked at, nothing was executed"), ""]
    if not report.findings and report.ignored:
        out.append("Every finding is listed in .whatfires-ignore.")
    elif not shown and report.ignored:
        out.append(f"Nothing else at or above {min_severity} severity; some findings were left out by .whatfires-ignore.")
    elif not shown and report.findings:
        out.append(f"No findings at or above {min_severity} severity.")
    elif not shown:
        out.append(c("green", "Nothing that this tool knows about runs by itself on open or install, and no build or test command looked risky."))
        out.append(c("dim", "Ordinary build and test commands are not listed. And it is not a guarantee: only the places in docs/WHAT-IT-CHECKS.md are checked."))
    for when in WHEN_ORDER:
        group = [f for f in shown if f.when == when]
        if not group:
            continue
        out.append(c("bold", f"Runs {WHEN_LABEL[when]}"))
        for f in group:
            loc = _one_line(f"{f.path}:{f.line}" if f.line else f.path)
            out.append(f"  {c(f.severity, TAG[f.severity])} {_one_line(f.title)}")
            out.append(f"         {c('dim', loc)}")
            if f.detail:
                for ln in textwrap.wrap(f.detail, 88):
                    out.append(f"         {ln}")
            if f.snippet:
                for i in range(0, len(f.snippet), 86):
                    out.append(f"         {c('dim', ('  ' if i else '> ') + f.snippet[i:i + 86])}")
        out.append("")
    for n in report.notes:
        out.append(c("dim", f"note: {n}"))
    verdict = _verdict(report)
    worst = report.worst()
    out.append(c("bold", "Result: ") + (c(worst, verdict) if worst in ("high", "medium") else verdict))
    return "\n".join(out)
