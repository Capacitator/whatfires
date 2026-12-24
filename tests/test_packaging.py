import re
import unittest
from pathlib import Path

README = Path(__file__).resolve().parent.parent / "README.md"


class Packaging(unittest.TestCase):
    def test_readme_links_work_on_pypi(self):
        """PyPI shows the README on its own page, where a relative link or picture leads nowhere."""
        text = re.sub(r"```.*?```", "", README.read_text(encoding="utf-8"), flags=re.S)
        links = re.findall(r"\]\(([^)\s]+)", text)
        self.assertGreater(len(links), 5)
        self.assertEqual([link for link in links if not link.startswith(("https://", "#"))], [])


if __name__ == "__main__":
    unittest.main()
