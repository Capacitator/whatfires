"""How the command line behaves next to pipes, Ctrl-C and terminals without colour, and what a long name can fake."""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from whatfires import cli

ROOT = pathlib.Path(__file__).resolve().parents[1]


class CommandLine(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="whatfires-test-")
        self.addCleanup(d.cleanup)
        self.d = d.name

    def show(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main([self.d, *args])
        return out.getvalue()

    def task(self, label, command):
        pathlib.Path(self.d, ".vscode").mkdir()
        task = {"label": label, "command": command, "runOptions": {"runOn": "folderOpen"}}
        pathlib.Path(self.d, ".vscode/tasks.json").write_text(json.dumps({"tasks": [task]}))

    def test_reader_that_stops_early(self):
        self.task("a", "make")
        for buffered in ("", "1"):
            p = subprocess.Popen([sys.executable, "-m", "whatfires", "--fail-on", "info", self.d], cwd=ROOT, env=dict(os.environ, PYTHONUNBUFFERED=buffered),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            p.stdout.close()  # like `| head`, but surely before the first write
            self.assertEqual((p.stderr.read(), p.wait()), (b"", 1))
            p.stderr.close()

    def test_ctrl_c(self):
        with mock.patch("whatfires.cli.Scanner", side_effect=KeyboardInterrupt), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main([self.d]), 130)
        self.assertEqual(err.getvalue(), "\nwhatfires: stopped\n")

    def test_colour_only_where_it_shows(self):
        for tty, name, windows, no_color, want in ((True, "posix", None, "", True), (True, "posix", None, "1", False), (False, "posix", None, "", False),
                                                   (True, "nt", True, "", True), (True, "nt", False, "", False)):
            with self.subTest(tty=tty, name=name, windows=windows, no_color=no_color), mock.patch.dict(os.environ, NO_COLOR=no_color, TERM="xterm"), \
                    mock.patch.object(cli.sys, "stdout", mock.Mock(isatty=lambda: tty)), mock.patch.object(cli.os, "name", name), \
                    mock.patch.object(cli, "_windows_colour", lambda: windows):
                self.assertEqual(cli._wants_colour(), want)

    @unittest.skipUnless(os.path.exists("/dev/full"), "Linux only")
    def test_output_that_goes_nowhere_and_folders_that_cannot_be_opened(self):
        def run(sh):
            p = subprocess.run(["sh", "-c", sh.replace("RUN", "PYTHONPATH='%s' '%s' -m whatfires" % (ROOT, sys.executable))], cwd=self.d, capture_output=True, text=True)
            self.assertNotIn("Traceback", p.stderr)
            return p.returncode, p.stderr
        self.assertEqual(run("RUN . >&-"), (0, ""))
        self.assertEqual(run("RUN . >/dev/full"), (2, "whatfires: cannot write the output: No space left on device\n"))
        self.assertEqual(run("mkdir gone && cd gone && rmdir ../gone && RUN .")[0], 2)
        self.assertEqual(run("ln -s loop loop; RUN loop")[0], 2)
        self.assertEqual(run("RUN " + "x" * 5000)[0], 2)

    def test_windows_console_without_colour(self):
        self.assertIn(cli._windows_colour(), (True, False))  # must not fail, also not without a console

    def test_a_long_command_is_shown_until_a_visible_cut(self):
        self.task("a", "echo " + "x" * 100 + "; make evil " + "y" * 200)
        text = self.show()
        self.assertIn("; make evil", text)
        self.assertIn("y…\n", text)

    def test_a_name_cannot_fake_a_line_of_the_report(self):
        self.task("a" + " " * 60 + "Result: 0 high", "make")
        self.assertNotIn("   Result", self.show())

    def test_hidden_findings_are_not_nothing(self):
        self.task("a", "make")
        self.assertIn("No findings at or above high severity.", self.show("--min", "high"))
        self.assertNotIn("Nothing in this folder", self.show("--min", "high"))


if __name__ == "__main__":
    unittest.main()
