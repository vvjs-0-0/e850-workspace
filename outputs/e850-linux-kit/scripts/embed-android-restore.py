#!/usr/bin/env python3
"""Embed a verified board's stock boot backup into a Linux boot v2 initramfs.

Runs on Windows or Linux and writes a new regular file; never accesses the board.
"""
import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import struct

spec = importlib.util.spec_from_file_location("image_checks", Path(__file__).with_name("verify-images.py"))
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


def align(data, block=4):
    return data + bytes(-len(data) % block)


def entry(name, content, inode, mode):
    name = name.encode("utf-8") + b"\0"
    fields = (inode, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1,
              0, len(content), 0, 0, 0, 0, len(name), 0)
    header = b"070701" + b"".join(f"{value:08x}".encode() for value in fields)
    return align(header + name) + align(content)


def trailer(data):
    offset = 0
    max_inode = 0
    while offset < len(data):
        header = data[offset:offset + 110]
        checks.need(header[:6] == b"070701", "Invalid newc header")
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        name = data[offset + 110:offset + 110 + namesize - 1]
        if name == b"TRAILER!!!":
            return offset, max_inode
        max_inode = max(max_inode, fields[0])
        start = (offset + 110 + namesize + 3) & ~3
        checks.need(start + size <= len(data), "Truncated newc entry")
        offset = (start + size + 3) & ~3
    raise ValueError("Missing cpio trailer")


def embed(source, backup_dir, out, partition_bytes):
    source_report = checks.boot_report(source)
    checks.need(not source_report["android_restore_embedded"], "Source already contains a restore image")
    compressed = (backup_dir / "boot.img.gz").read_bytes()
    original = gzip.decompress(compressed)
    expected = (backup_dir / "boot.raw.sha256").read_text(encoding="ascii").strip()
    checks.need(hashlib.sha256(original).hexdigest() == expected, "Android boot backup SHA-256 mismatch")
    checks.need(len(original) == partition_bytes and original[:8] == b"ANDROID!", "Unexpected stock boot partition")
    data = source.read_bytes()
    header = list(checks.BOOT.unpack_from(data))
    page = header[8]
    offset = page
    blobs = []
    for size in (header[1], header[3], header[18]):
        blobs.append(data[offset:offset + size])
        offset += (size + page - 1) // page * page
    kernel, ramdisk, dtb = blobs
    old_cpio = gzip.decompress(ramdisk)
    old_files = dict(checks.cpio_entries(old_cpio))
    end, inode = trailer(old_cpio)
    checks.need("restore" not in old_files, "Unexpected existing restore directory")
    new_cpio = old_cpio[:end]
    new_cpio += entry("./restore", b"", inode + 1, stat.S_IFDIR | 0o755)
    new_cpio += entry("./restore/boot-android10.img.gz", compressed, inode + 2, stat.S_IFREG | 0o400)
    new_cpio += entry("TRAILER!!!", b"", 0, 0)
    new_cpio = align(new_cpio, 512)
    new_files = dict(checks.cpio_entries(new_cpio))
    checks.need(all(new_files[name] == body for name, body in old_files.items()), "Original initramfs content changed")
    restored = gzip.decompress(new_files["restore/boot-android10.img.gz"])
    checks.need(hashlib.sha256(restored).hexdigest() == expected, "Embedded restore content mismatch")
    new_ramdisk = gzip.compress(new_cpio, compresslevel=9, mtime=0)
    header[3] = len(new_ramdisk)
    digest = hashlib.sha1()
    for blob in (kernel, new_ramdisk, b"", b"", dtb):
        digest.update(blob)
        digest.update(struct.pack("<I", len(blob)))
    header[13] = digest.digest() + bytes(12)
    packed = align(checks.BOOT.pack(*header), page)
    packed += align(kernel, page) + align(new_ramdisk, page) + align(dtb, page)
    checks.need(len(packed) <= partition_bytes, "New boot image exceeds the board's boot partition")
    with out.open("xb") as output:
        output.write(packed)
    report = checks.boot_report(out)
    checks.need(report["android_restore_embedded"], "Restore image absent in final boot")
    report.update({"original_android_boot_sha256": expected,
                   "original_android_boot_bytes": len(original),
                   "original_initramfs_entries_preserved": True,
                   "kernel_and_dtb_preserved": True,
                   "partition_bytes": partition_bytes,
                   "backup_directory": str(backup_dir.resolve())})
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--backup-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--partition-bytes", type=int, required=True)
    a = ap.parse_args()
    print(json.dumps(embed(a.source, a.backup_dir, a.out, a.partition_bytes), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
