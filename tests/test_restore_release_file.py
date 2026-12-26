import hashlib
import json
import subprocess
import sys
import runpy
from unittest.mock import patch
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
            self.assertEqual(list(output.rglob(".restore-*")), [])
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

    def test_overlap_does_not_replace_an_asset(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a").write_bytes(b"ab")
            (root / "b").write_bytes(b"cd")
            manifest = root / "manifest.json"
            # The selected file's destination also names a different entry's
            # release part. Neither asset may be altered.
            manifest.write_text(json.dumps({"files": [
                {"path": "a", "size": 2, "parts": [{"name": "b", "size": 2}]},
                {"path": "other.bin", "size": 2, "parts": [{"name": "a", "size": 2}]},
            ]}))
            proc = subprocess.run([sys.executable, str(SCRIPT), "--manifest", str(manifest),
                                   "--file", "a", "--asset-dir", str(root), "--output-dir", str(root)],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual((root / "a").read_bytes(), b"ab")
            self.assertEqual((root / "b").read_bytes(), b"cd")

    def test_manifest_alias_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a").write_bytes(b"ab")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [{"path": "manifest.json", "size": 2,
                                                        "parts": [{"name": "a", "size": 2}]}]}))
            expected = manifest.read_bytes()
            proc = subprocess.run([sys.executable, str(SCRIPT), "--manifest", str(manifest),
                                   "--file", "manifest.json", "--asset-dir", str(root), "--output-dir", str(root)],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(manifest.read_bytes(), expected)

    def test_long_valid_filename(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            assets = root / "assets"
            assets.mkdir()
            (assets / "part").write_bytes(b"ab")
            output = root / "out"
            output.mkdir()
            filename = "a" * 240 + ".bin"
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [{"path": filename, "size": 2,
                                                        "parts": [{"name": "part", "size": 2}]}]}))
            proc = subprocess.run([sys.executable, str(SCRIPT), "--manifest", str(manifest),
                                   "--file", filename, "--asset-dir", str(assets), "--output-dir", str(output)],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((output / filename).read_bytes(), b"ab")

    def test_interrupted_before_replace_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            assets = root / "assets"
            assets.mkdir()
            (assets / "a").write_bytes(b"ab")
            output = root / "out"
            output.mkdir()
            target = output / "model.bin"
            target.write_bytes(b"ORIGINAL")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [{"path": "model.bin", "size": 2,
                                                        "parts": [{"name": "a", "size": 2}]}]}))
            args = [str(SCRIPT), "--manifest", str(manifest), "--file", "model.bin",
                    "--asset-dir", str(assets), "--output-dir", str(output)]
            with patch.object(sys, "argv", args), patch("os.replace", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    runpy.run_path(str(SCRIPT), run_name="__main__")
            self.assertEqual(target.read_bytes(), b"ORIGINAL")
            self.assertEqual(list(output.iterdir()), [target])

    def test_output_symlink_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            assets = root / "assets"
            assets.mkdir()
            (assets / "a").write_bytes(b"ab")
            output = root / "out"
            output.mkdir()
            real = output / "real.bin"
            real.write_bytes(b"ORIGINAL")
            target = output / "model.bin"
            try:
                target.symlink_to(real)
            except (NotImplementedError, OSError):
                self.skipTest("symbolic link creation unavailable")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [{"path": "model.bin", "size": 2,
                                                        "parts": [{"name": "a", "size": 2}]}]}))
            proc = subprocess.run([sys.executable, str(SCRIPT), "--manifest", str(manifest),
                                   "--file", "model.bin", "--asset-dir", str(assets), "--output-dir", str(output)],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(target.is_symlink())
            self.assertEqual(real.read_bytes(), b"ORIGINAL")


if __name__ == "__main__":
    unittest.main()
