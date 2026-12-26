import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class UiJs(unittest.TestCase):
    def run_suite(self, folder):
        # files, not the folder: Node 22 takes a folder for a module name
        files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / folder).glob("*.test.mjs"))
        self.assertTrue(files)
        result = subprocess.run(["node", "--test", *files], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_node_suite(self):
        self.run_suite("tests/ui")

    def test_lh_plugin(self):
        self.run_suite("tests/lh_plugin")
