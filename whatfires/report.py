"""Render a Report as coloured terminal text, plain text, or JSON."""
from __future__ import annotations

import json
import textwrap

from .model import Report, WHEN_LABEL, WHEN_ORDER

COLORS = {"high": "\033[1;31m", "medium": "\033[1;33m", "info": "\033[2m", "reset": "\033[0m",
          "bold": "\033[1m", "green": "\033[1;32m", "dim": "\033[2m"}
TAG = {"high": "HIGH  ", "medium": "MEDIUM", "info": "info  "}


def render_json(report: Report) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_text(report: Report, color: bool = False, min_severity: str = "info") -> str:
    from .model import SEV_RANK

    def c(name, s):
        return f"{COLORS[name]}{s}{COLORS['reset']}" if color else s

    shown = [f for f in report.findings if SEV_RANK[f.severity] >= SEV_RANK[min_severity]]
    out = [c("bold", f"whatfires: {report.root}"), c("dim", f"{report.files_seen} files looked at, nothing was executed"), ""]
    if not shown:
        out.append(c("green", "Nothing in this folder runs by itself on open, install or build that this tool knows about."))
        out.append(c("dim", "That is not a guarantee: it only checks the places listed in docs/WHAT-IT-CHECKS.md."))
    for when in WHEN_ORDER:
        group = [f for f in shown if f.when == when]
        if not group:
            continue
        out.append(c("bold", f"Runs {WHEN_LABEL[when]}"))
        for f in group:
            loc = f"{f.path}:{f.line}" if f.line else f.path
            out.append(f"  {c(f.severity, TAG[f.severity])} {f.title}")
            out.append(f"         {c('dim', loc)}")
            if f.detail:
                for ln in textwrap.wrap(f.detail, 88):
                    out.append(f"         {ln}")
            if f.snippet:
                out.append(f"         {c('dim', '> ' + f.snippet[:86])}")
        out.append("")
    for n in report.notes:
        out.append(c("dim", f"note: {n}"))
    counts = {s: sum(1 for f in report.findings if f.severity == s) for s in ("high", "medium", "info")}
    verdict = f"{counts['high']} high, {counts['medium']} medium, {counts['info']} info"
    out.append(c("bold", "Result: ") + (c("high", verdict) if counts["high"] else c("medium", verdict) if counts["medium"] else verdict))
    return "\n".join(out)
