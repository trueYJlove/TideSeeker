"""Portable distribution checks using isolated, synthetic paths only."""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import build
import verify


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_corrupt_runtime_never_extracted(self):
        (self.root / "runtime.zip").write_bytes(b"incomplete")
        with self.assertRaisesRegex(ValueError, "Invalid cache"):
            build.checked_archive(self.root, "https://example.invalid/runtime.zip", "0" * 64)

    def test_only_git_sources_and_builtins_are_selected(self):
        build.copy_sources(self.root)
        scripts = self.root / "services"
        self.assertTrue((scripts / "quant-engine/src/quant_engine/main.py").is_file())
        self.assertTrue((scripts / "data-adapters/worker.py").is_file())
        builtins = self.root / "strategies/builtin"
        self.assertTrue(verify.STRATEGIES <= {p.stem for p in builtins.glob("*.yaml")})
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertIn(path.suffix, {".py", ".yaml", ".yml"})

    def test_missing_worker_and_contaminated_stage_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Missing package file"):
            build.inventory(self.root)
        for filename in ("workspace.db", ".env.local", "quotes.parquet", "engine.log"):
            bad = self.root / filename
            bad.touch()
            with self.assertRaisesRegex(ValueError, "Unexpected local file"):
                build.inventory(self.root)
            bad.unlink()

    def test_verification_never_reuses_source_workspace_or_keys(self):
        fixture = {
            "QUANT_WORKSPACE_DIR": "production", "TIDESEEKER_BETA_USE_WORKSPACE": "1",
            "TUSHARE_TOKEN": "not-a-token", "PYTHONPATH": "developer",
            "TIDESEEKER_ENGINE_OWNER": "old",
        }
        with patch.dict("os.environ", fixture):
            env = verify.clean_env(self.root)
        self.assertEqual(env["QUANT_WORKSPACE_DIR"], str(self.root))
        self.assertFalse((set(fixture) - {"QUANT_WORKSPACE_DIR"}) & env.keys())

    def test_zip_roundtrip_and_corruption(self):
        source = self.root / "程序 A"
        source.mkdir()
        (source / "dummy").write_bytes(b"test")
        files = {"dummy": hashlib.sha256(b"test").hexdigest()}
        (source / "FILES.json").write_text(json.dumps(files))
        archive = self.root / "pack.zip"
        build.write_zip(source, archive, ["dummy", "FILES.json"])
        with zipfile.ZipFile(archive) as packed:
            self.assertIsNone(packed.testzip())
            packed.extractall(self.root / "程序 B")
        fresh = self.root / "程序 B" / build.BETA
        verify.verify_files(fresh)
        (fresh / "dummy").write_bytes(b"tampered")
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            verify.verify_files(fresh)


if __name__ == "__main__":
    unittest.main()
