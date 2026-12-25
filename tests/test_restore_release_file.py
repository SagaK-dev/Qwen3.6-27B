import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "restore_release_file.py"


class RestoreTests(unittest.TestCase):
    def run_fixture(self, *, path="nested/model.bin", parts=None, digest=None, size=4, existing=True, link=False):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            assets = root / "assets"
            assets.mkdir()
            (assets / "a").write_bytes(b"ab")
            (assets / "b").write_bytes(b"cd")
            (root / "outside").write_bytes(b"safe")
            output = root / "out"
            (output / "nested").mkdir(parents=True)
            target = output / "nested/model.bin"
            if existing:
                target.write_bytes(b"ORIGINAL")
            if link:
                (assets / "link").symlink_to(root / "outside")
            entry = {"path": path, "size": size, "sha256": digest,
                     "parts": parts if parts is not None else [{"name": "a", "size": 2}, {"name": "b", "size": 2}]}
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [entry]}))
            proc = subprocess.run([sys.executable, str(SCRIPT), "--manifest", str(manifest),
                                   "--file", path, "--asset-dir", str(assets), "--output-dir", str(output)],
                                  capture_output=True)
            self.assertEqual((root / "outside").read_bytes(), b"safe")
            self.assertEqual(list(output.rglob("*.restore-*")), [])
            return proc.returncode, target.read_bytes() if target.exists() else None

    def test_missing_part_preserves_file(self):
        self.assertEqual(self.run_fixture(parts=[{"name": "a"}, {"name": "missing"}]), (1, b"ORIGINAL"))

    def test_bad_digest_preserves_file(self):
        self.assertEqual(self.run_fixture(digest="0" * 64), (1, b"ORIGINAL"))

    def test_bad_size_leaves_no_partial(self):
        self.assertEqual(self.run_fixture(size=99, existing=False), (1, None))

    def test_part_size_mismatch(self):
        self.assertEqual(self.run_fixture(parts=[{"name": "a", "size": 4}, {"name": "b", "size": 0}]), (1, b"ORIGINAL"))

    def test_valid_restores(self):
        self.assertEqual(self.run_fixture(digest=hashlib.sha256(b"abcd").hexdigest()), (0, b"abcd"))

    def test_output_path_escape(self):
        self.assertEqual(self.run_fixture(path="../outside"), (1, b"ORIGINAL"))

    def test_asset_path_escape(self):
        self.assertEqual(self.run_fixture(parts=[{"name": "../outside"}]), (1, b"ORIGINAL"))

    def test_symlink_asset_escape(self):
        self.assertEqual(self.run_fixture(parts=[{"name": "link"}], link=True), (1, b"ORIGINAL"))


if __name__ == "__main__":
    unittest.main()
