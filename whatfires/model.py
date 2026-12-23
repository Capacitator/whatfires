"""Data model shared by the detectors and the reporters."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

SEVERITIES = ("info", "medium", "high")
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}

# When does the thing run? Ordered the way a person meets a repo.
WHEN_ORDER = ("open", "install", "build", "commit", "shell", "ci")
WHEN_LABEL = {
    "open": "when you OPEN the folder in an editor or AI coding tool",
    "install": "when you INSTALL dependencies (npm/pip/yarn ...)",
    "build": "when you BUILD, TEST or RUN the project",
    "commit": "when you COMMIT",
    "shell": "when your SHELL enters the folder, or the folder is copied around",
    "ci": "on GITHUB ACTIONS (not on your machine)",
}


@dataclass
class Finding:
    severity: str
    when: str
    rule: str
    title: str
    path: str
    line: int = 0
    detail: str = ""
    snippet: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Report:
    root: str
    findings: list = field(default_factory=list)
    files_seen: int = 0
    notes: list = field(default_factory=list)
    ignored: int = 0  # findings left out by .whatfires-ignore

    def worst(self) -> str:
        if not self.findings:
            return "none"
        return max((f.severity for f in self.findings), key=SEV_RANK.get)

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "worst": self.worst(),
            "files_seen": self.files_seen,
            "notes": self.notes,
            "ignored": self.ignored,
            "findings": [f.to_dict() for f in self.findings],
        }
