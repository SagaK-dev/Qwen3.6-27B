import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_release_mirror.py"
DEVSTRAL = "license_notice_present" in SCRIPT.read_text()


class MirrorMetadataTests(unittest.TestCase):
    def run_fixture(self, change=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [{"path": "a", "size": 2}, {"path": "b", "size": 2}]
            if not DEVSTRAL:
                files.append({"path": "LICENSE", "size": 1})
            meta = {"model_id": "test", "revision": "fixed", "files": files}
            manifest = {"model_id": "test", "revision": "fixed", "files": [
                {"path": x, "size": 2, "parts": [{"name": x + ".part", "size": 2}]}
                for x in ("a", "b")
            ]}
            assets = [("a.part", 2), ("b.part", 2), ("upstream-metadata.json", 1),
                      ("LICENSE", 1), ("UPSTREAM_LICENSE_NOTICE.txt", 1)]
            if change:
                change(meta, manifest, assets)
            (root / "metadata.json").write_text(json.dumps(meta))
            (root / "manifest-1.json").write_text(json.dumps(manifest))
            (root / "assets.tsv").write_text("".join(f"{n}\t{s}\n" for n, s in assets))
            out = root / "out.json"
            proc = subprocess.run([sys.executable, str(SCRIPT),
                "--upstream-metadata", str(root / "metadata.json"),
                "--assets-tsv", str(root / "assets.tsv"), "--manifests-dir", str(root),
                "--output", str(out)], capture_output=True, text=True)
            return proc.returncode, json.loads(out.read_text()) if out.exists() else None

    def assert_rejected(self, change):
        status, report = self.run_fixture(change)
        self.assertNotEqual(status, 0)
        self.assertIsNone(report)

    def test_valid_metadata_only(self):
        status, report = self.run_fixture()
        self.assertEqual(status, 0)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["verification_scope"], "METADATA_ONLY")
        self.assertFalse(report["verification"]["release_asset_content_sha256_recomputed"])

    def test_reused_part_between_files(self):
        self.assert_rejected(lambda m, f, a: f["files"][1]["parts"][0].update(name="a.part"))

    def test_repeated_part_within_file(self):
        def change(m, f, a):
            m["files"][0]["size"] = 4
            f["files"][0]["size"] = 4
            f["files"][0]["parts"].append({"name": "a.part", "size": 2})
        self.assert_rejected(change)

    def test_duplicate_asset_row(self):
        self.assert_rejected(lambda m, f, a: a.append(("a.part", 2)))

    def test_duplicate_upstream_path(self):
        self.assert_rejected(lambda m, f, a: m["files"].append(dict(m["files"][0])))

    def test_metadata_asset_cannot_be_a_part(self):
        def change(m, f, a):
            m["files"][0]["size"] = 1
            f["files"][0]["size"] = 1
            f["files"][0]["parts"][0].update(name="upstream-metadata.json", size=1)
        self.assert_rejected(change)
