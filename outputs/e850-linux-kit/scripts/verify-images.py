#!/usr/bin/env python3
"""Inspect generated E850 boot v2 and Android sparse images without flashing."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct

BOOT = struct.Struct("<8s10I16s512s32s1024sIQIIQ")
SPARSE = struct.Struct("<IHHHHIIII")
CHUNK = struct.Struct("<HHII")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def cpio_entries(data):
    offset = 0
    while offset < len(data):
        header = data[offset:offset + 110]
        need(header[:6] == b"070701", "Expected newc initramfs")
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        start = offset + 110
        name = data[start:start + namesize - 1].decode()
        start = (start + namesize + 3) & ~3
        need(start + size <= len(data), "Truncated initramfs entry")
        if name == "TRAILER!!!":
            return
        yield name.removeprefix("./"), memoryview(data)[start:start + size]
        offset = (start + size + 3) & ~3
    raise ValueError("No initramfs trailer")


def fdt_bootargs(data):
    fields = struct.unpack_from(">10I", data)
    need(fields[0] == 0xd00dfeed and fields[1] <= len(data), "Invalid DTB")
    offset, strings = fields[2], fields[3]
    stack = []
    while offset < fields[1]:
        token = struct.unpack_from(">I", data, offset)[0]
        offset += 4
        if token == 1:
            end = data.index(0, offset)
            stack.append(data[offset:end].decode())
            offset = (end + 4) & ~3
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, nameoff = struct.unpack_from(">II", data, offset)
            offset += 8
            nameend = data.index(0, strings + nameoff)
            name = data[strings + nameoff:nameend].decode()
            value = data[offset:offset + size]
            if stack == ["", "chosen"] and name == "bootargs":
                return value.rstrip(b"\0").decode()
            offset = (offset + size + 3) & ~3
        elif token == 9:
            break
        else:
            need(token == 4, "Unknown DTB token")
    raise ValueError("DTB has no /chosen/bootargs")


def boot_report(path):
    data = path.read_bytes()
    h = BOOT.unpack_from(data)
    need(h[0] == b"ANDROID!" and h[9] == 2 and h[17] == BOOT.size, "Expected Android boot header v2")
    need(h[8] == 2048 and h[5] == 0 and h[15] == 0, "Unexpected page size or extra boot sections")
    page = h[8]
    offset = page
    blobs = []
    for size in (h[1], h[3], h[18]):
        need(offset + size <= len(data), "Boot section exceeds file length")
        blobs.append(data[offset:offset + size])
        offset += (size + page - 1) // page * page
    need(offset == len(data), "Unexpected boot trailing data")
    kernel, ramdisk, dtb = blobs
    need(kernel[56:60] == b"ARM\x64", "Kernel is not an uncompressed ARM64 Image")
    sha = hashlib.sha1()
    for blob in (kernel, ramdisk, b"", b"", dtb):
        sha.update(blob)
        sha.update(struct.pack("<I", len(blob)))
    need(h[13][:20] == sha.digest(), "Boot header SHA-1 does not match its sections")
    files = dict(cpio_entries(gzip.decompress(ramdisk)))
    busybox = files["bin/busybox"]
    need(bytes(busybox[:4]) == b"\x7fELF" and struct.unpack_from("<H", busybox, 18)[0] == 183,
         "Initramfs busybox is not ARM64")
    loadfiles = {name: bytes(value).decode() for name, value in files.items()
                 if name.endswith(("/modules.load", "/modules.stage1"))}
    need(len(loadfiles) == 2, "Missing module load lists")
    for text in loadfiles.values():
        for line in text.splitlines():
            if line and not line.startswith("#"):
                need(not any(x in line for x in ("exynos_mct", "hardlockup-watchdog", "exynos-ecc-handler")),
                     "Known problematic timer/lockup module is auto-loaded")
    need(any(name.endswith("/e850-vbus.ko") for name in files), "Missing USB VBUS helper")
    cmdline = fdt_bootargs(dtb)
    need("cpuidle.off=1" in cmdline and "maxcpus=1" not in cmdline, "Unexpected CPU bootargs")
    return {"file": path.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "header_version": h[9], "kernel_bytes": len(kernel), "ramdisk_bytes": len(ramdisk),
            "dtb_bytes": len(dtb), "bootargs": cmdline,
            "arm64_busybox": True, "initramfs_modules": sum(n.endswith(".ko") for n in files),
            "android_restore_embedded": "restore/boot-android10.img.gz" in files,
            "structural_check_only": True, "physical_boot_tested": False}


def sparse_report(path):
    sha = hashlib.sha256()
    total_blocks = max_fill = 0
    with path.open("rb") as f:
        h = SPARSE.unpack(f.read(SPARSE.size))
        magic, major, minor, fhs, chs, block, expected, chunks, crc = h
        need(magic == 0xed26ff3a and major == 1 and fhs == SPARSE.size and chs == CHUNK.size,
             "Unsupported sparse header")
        need(block > 0 and block % 4 == 0, "Invalid sparse block size")
        for _ in range(chunks):
            kind, reserved, blocks, total = CHUNK.unpack(f.read(CHUNK.size))
            size = blocks * block
            if kind == 0xcac1:
                need(total == CHUNK.size + size, "Invalid RAW chunk")
                remain = size
                while remain:
                    part = f.read(min(remain, 4 * 1024 * 1024))
                    need(part, "Truncated RAW chunk")
                    sha.update(part)
                    remain -= len(part)
            elif kind in (0xcac2, 0xcac3):
                need(total == CHUNK.size + (4 if kind == 0xcac2 else 0), "Invalid FILL/DONT_CARE chunk")
                word = f.read(4) if kind == 0xcac2 else bytes(4)
                need(len(word) == 4, "Truncated FILL value")
                if kind == 0xcac2:
                    max_fill = max(max_fill, size)
                part = word * (1024 * 1024 // 4)
                remain = size
                while remain:
                    take = min(remain, len(part))
                    sha.update(part[:take])
                    remain -= take
            elif kind == 0xcac4:
                need(blocks == 0 and total == CHUNK.size + 4, "Invalid CRC chunk")
                need(len(f.read(4)) == 4, "Truncated CRC")
            else:
                raise ValueError(f"Unknown sparse chunk {kind:x}")
            total_blocks += blocks
        need(total_blocks == expected and f.read(1) == b"", "Sparse block count or length mismatch")
    return {"file": path.name, "expanded_bytes": expected * block, "chunks": chunks,
            "maximum_fill_bytes": max_fill, "lk_fill_limit_ok": max_fill <= 32 * 1024 * 1024,
            "expanded_sha256_with_zero_dont_care": sha.hexdigest()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--boot", type=Path)
    ap.add_argument("--sparse", type=Path, nargs="*")
    a = ap.parse_args()
    if not a.boot and not a.sparse:
        ap.error("Specify --boot and/or --sparse")
    result = {}
    if a.boot:
        result["boot"] = boot_report(a.boot)
    if a.sparse:
        reports = [sparse_report(p) for p in a.sparse]
        need(len({r["expanded_sha256_with_zero_dont_care"] for r in reports}) == 1,
             "Sparse images expand to different content")
        result["sparse"] = reports
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
