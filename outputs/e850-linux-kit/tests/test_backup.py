import gzip
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).resolve().parents[1] / "scripts/verify-backup.py"


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = b"ANDROID!" + bytes(range(256)) * 16
        for name, data in (("boot", self.original), ("super", b"test-super" * 1024)):
            (self.root / f"{name}.img.gz").write_bytes(gzip.compress(data))
            (self.root / f"{name}.raw.sha256").write_text(hashlib.sha256(data).hexdigest())

    def run_check(self, *args):
        return subprocess.run([sys.executable, str(CHECK), str(self.root), *map(str, args)],
                              capture_output=True, text=True)

    def test_verified_backup_can_export_original_boot(self):
        output = self.root / "restored.img"
        result = self.run_check("--export-boot", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_bytes(), self.original)

    def test_hash_mismatch_prevents_export(self):
        (self.root / "super.raw.sha256").write_text("0" * 64)
        output = self.root / "restored.img"
        self.assertNotEqual(self.run_check("--export-boot", output).returncode, 0)
        self.assertFalse(output.exists())

    def test_existing_export_file_is_never_overwritten(self):
        output = self.root / "existing.img"
        output.write_bytes(b"keep-existing")
        self.assertNotEqual(self.run_check("--export-boot", output).returncode, 0)
        self.assertEqual(output.read_bytes(), b"keep-existing")


if __name__ == "__main__":
    unittest.main()
