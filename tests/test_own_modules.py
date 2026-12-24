import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OURS = ("argparse", "json", "shlex", "tempfile", "textwrap", "tomllib")
# with -m, some versions of Python read these from the current folder before any code of ours runs
PYTHONS = ("dataclasses", "re", "runpy", "shutil", "stat", "subprocess", "time", "types", "typing")


class OwnModules(unittest.TestCase):
    def test_does_not_import_from_the_folder_it_looks_at(self):
        """A json.py in the folder to look at must not run, not even when that is the current folder."""
        for args, names in (([os.path.join(ROOT, "whatfires")], OURS + PYTHONS), (["-m", "whatfires"], OURS)):
            with self.subTest(args), tempfile.TemporaryDirectory() as d:
                for name in names:
                    with open(os.path.join(d, name + ".py"), "w") as f:
                        f.write("raise SystemExit('ran ' + __file__)\n")
                p = subprocess.run([sys.executable, *args, "."], cwd=d, env=dict(os.environ, PYTHONPATH=ROOT),
                                   capture_output=True, text=True)
                self.assertNotIn("ran ", p.stderr)
                self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
