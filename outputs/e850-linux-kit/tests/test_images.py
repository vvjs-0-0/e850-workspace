import hashlib
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("image_checks", Path(__file__).resolve().parents[1] / "scripts/verify-images.py")
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class SparseTests(unittest.TestCase):
    def write(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "rootfs.simg"
        path.write_bytes(data)
        return path

    def header(self, blocks, chunks):
        return struct.pack("<IHHHHIIII", 0xed26ff3a, 1, 0, 28, 12, 4096, blocks, chunks, 0)

    def test_raw_fill_and_dont_care_content(self):
        raw = b"A" * 4096
        word = bytes((1, 2, 3, 4))
        data = self.header(4, 3) + struct.pack("<HHII", 0xcac1, 0, 1, 4108) + raw
        data += struct.pack("<HHII", 0xcac2, 0, 2, 16) + word
        data += struct.pack("<HHII", 0xcac3, 0, 1, 12)
        report = checks.sparse_report(self.write(data))
        self.assertEqual(report["expanded_sha256_with_zero_dont_care"], hashlib.sha256(raw + word * 2048 + bytes(4096)).hexdigest())
        self.assertTrue(report["lk_fill_limit_ok"])

    def test_truncated_raw_is_rejected(self):
        data = self.header(1, 1) + struct.pack("<HHII", 0xcac1, 0, 1, 4108) + b"short"
        with self.assertRaises(ValueError):
            checks.sparse_report(self.write(data))

    def test_block_count_mismatch_is_rejected(self):
        data = self.header(2, 1) + struct.pack("<HHII", 0xcac3, 0, 1, 12)
        with self.assertRaises(ValueError):
            checks.sparse_report(self.write(data))

    def test_large_fill_is_flagged_for_old_lk(self):
        blocks = 32 * 1024 * 1024 // 4096 + 1
        data = self.header(blocks, 1) + struct.pack("<HHII", 0xcac2, 0, blocks, 16) + bytes(4)
        self.assertFalse(checks.sparse_report(self.write(data))["lk_fill_limit_ok"])


if __name__ == "__main__":
    unittest.main()
