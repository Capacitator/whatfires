import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from whatfires.cli import main
from whatfires.model import Finding, Report
from whatfires.report import render_json, render_markdown, render_text


class MarkdownTests(unittest.TestCase):
    def setUp(self):
        self.report = Report("repo", [
            Finding("info", "build", "a", "build step", "Makefile"),
            Finding("high", "open", "b", "open step", "a|b", 3, "detail",
                    "echo ``` | cat\n\n# heading\n<img src=x>"),
        ], files_seen=2, notes=["check `this`"])

    def test_group_order_and_literal_content(self):
        md = render_markdown(self.report)
        self.assertLess(md.index("OPEN"), md.index("BUILD"))
        self.assertIn("    HIGH  open step\n    a|b:3\n    detail", md)
        self.assertIn("    echo ``` | cat\n\n    # heading\n    <img src=x>", md)
        self.assertIn("    Makefile\n", md)
        self.assertIn("    check `this`", md)
        self.assertNotIn("INSTALL", md)

    def test_empty_and_filtered_reports_differ(self):
        report = Report("repo")
        self.assertIn("No known triggers", render_markdown(report))
        report.findings.append(self.report.findings[0])
        md = render_markdown(report, "high")
        self.assertIn("No findings at or above high", md)
        self.assertNotIn("No known triggers", md)
        self.assertIn("1 info", md)

    def run_cli(self, *args):
        with patch("whatfires.cli.Scanner") as scanner, redirect_stdout(io.StringIO()) as out:
            scanner.return_value.run.return_value = self.report
            code = main(list(args))
        return code, out.getvalue()

    def test_cli_markdown(self):
        self.report.root = "\x1b[31mrepo"
        code, md = self.run_cli("--format", "markdown", "--color", "--min", "high", "--fail-on", "high")
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", md)
        self.assertNotIn("build step", md)
        self.assertIn("**All findings:** 1 high, 0 medium, 1 info", md)

    def test_hidden_finding_still_affects_exit_code(self):
        self.report.findings = [Finding("medium", "build", "a", "hidden step", "Makefile")]
        code, md = self.run_cli("--format", "markdown", "--min", "high", "--fail-on", "medium")
        self.assertEqual(code, 1)
        self.assertNotIn("hidden step", md)
        self.assertIn("1 medium", md)

    def test_conflicting_formats(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.run_cli("--json", "--format", "markdown")
        self.assertEqual(error.exception.code, 2)

    def test_existing_formats(self):
        for args in [(), ("--format", "text")]:
            self.assertEqual(self.run_cli(*args), (0, render_text(self.report) + "\n"))
        for args in [("--json",), ("--format", "json")]:
            self.assertEqual(self.run_cli(*args), (0, render_json(self.report) + "\n"))
