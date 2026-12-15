#!/usr/bin/env python3
"""Verify Android partition gzip backups on the PC. Never opens a block device."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("directory", type=Path)
ap.add_argument("--export-boot", type=Path, help="Write verified decompressed Android boot to a NEW file")
a = ap.parse_args()
root = a.directory.resolve(strict=True)
report = {"directory": str(root), "partitions": {}, "scope": "no userdata, no boot0/boot1"}
for required in ("boot", "super"):
    if not (root / f"{required}.img.gz").is_file():
        ap.error(f"Missing required backup: {required}.img.gz")
for src in sorted(root.glob("*.img.gz")):
    name = src.name.removesuffix(".img.gz")
    want = (root / f"{name}.raw.sha256").read_text().strip().lower()
    if len(want) != 64 or any(c not in "0123456789abcdef" for c in want):
        ap.error(f"Invalid hash file for {name}")
    sha = hashlib.sha256()
    size = 0
    with gzip.open(src, "rb") as stream:
        while block := stream.read(4 * 1024 * 1024):
            sha.update(block)
            size += len(block)
    if sha.hexdigest() != want:
        ap.error(f"SHA-256 mismatch: {name}")
    report["partitions"][name] = {"uncompressed_bytes": size, "sha256": want}
if a.export_boot:
    # Exclusive create: never overwrite an existing image or device path.
    with gzip.open(root / "boot.img.gz", "rb") as source, a.export_boot.open("xb") as output:
        while block := source.read(4 * 1024 * 1024):
            output.write(block)
    report["exported_boot"] = str(a.export_boot.resolve())
print(json.dumps(report, ensure_ascii=False, indent=2))
