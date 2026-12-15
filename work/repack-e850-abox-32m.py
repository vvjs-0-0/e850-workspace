#!/usr/bin/env python3
"""Pair a rebuilt ABOX module with its larger DT reservation in the test image."""

import argparse
import gzip
import hashlib
from pathlib import Path
import runpy
import struct


SUPPORT = runpy.run_path(str(Path(__file__).with_name("build-e850-abox-test.py")))
CHECKS = SUPPORT["CHECKS"]
BOOT = SUPPORT["BOOT"]
NEED = SUPPORT["NEED"]
ALIGNED = SUPPORT["aligned"]
PAD = SUPPORT["pad"]
SECTIONS = SUPPORT["boot_sections"]
ABOX_MODULE = "lib/modules/5.10.157-e850-prep/snd-soc-samsung-abox.ko"
STOCK_SIZE = 0x2000000
CURRENT_SIZE = 0x1400000


def module_info(data):
    NEED(data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", data, 18)[0] == 183,
         "Expected an ARM64 kernel module")
    table = struct.unpack_from("<Q", data, 40)[0]
    length, count, strings_index = struct.unpack_from("<3H", data, 58)
    headers = [struct.unpack_from("<IIQQQQIIQQ", data, table + n * length) for n in range(count)]
    strings_header = headers[strings_index]
    strings = data[strings_header[4]:strings_header[4] + strings_header[5]]
    sections = {}
    for header in headers:
        name_at, _, _, _, start, size, *_ = header
        name = strings[name_at:strings.index(0, name_at)].decode()
        if name in (".modinfo", "__versions"):
            sections[name] = data[start:start + size]
    metadata = dict(entry.split(b"=", 1) for entry in sections[".modinfo"].split(b"\0") if b"=" in entry)
    # modversion_info on this 64-bit kernel is an 8-byte CRC and a 56-byte name.
    versions = sections["__versions"]
    NEED(len(versions) % 64 == 0, "Unexpected module version table layout")
    imports = {name.split(b"\0", 1)[0]: crc for crc, name in struct.iter_unpack("<Q56s", versions)}
    return metadata, imports


def replace_module(archive, module):
    at = 0
    for name, data in CHECKS["cpio_entries"](archive):
        name_size = int(archive[at + 94:at + 102], 16)
        body_at = ALIGNED(at + 110 + name_size)
        next_at = ALIGNED(body_at + len(data))
        if name == ABOX_MODULE:
            old_metadata, old_imports = module_info(bytes(data))
            new_metadata, new_imports = module_info(module)
            for key in (b"name", b"vermagic"):
                NEED(old_metadata[key] == new_metadata[key], f"Module {key.decode()} differs")
            NEED(set(old_metadata[b"depends"].split(b",")) == set(new_metadata[b"depends"].split(b",")),
                 "Module dependencies differ")
            NEED(old_imports == new_imports, "Imported kernel symbol CRCs differ")
            NEED(bytes(data) != module, "Rebuilt module is identical to the baseline")
            updated = (archive[:at + 54] + f"{len(module):08x}".encode()
                       + archive[at + 62:body_at] + PAD(module) + archive[next_at:])
            old_files = dict(CHECKS["cpio_entries"](archive))
            old_files[name] = module
            NEED(dict(CHECKS["cpio_entries"](updated)) == old_files, "Unrelated ramdisk entries changed")
            return PAD(updated, 512)
        at = next_at
    raise ValueError("ABOX module missing from baseline")


def expand_abox_reservation(dtb):
    _, end, start, strings, *_ = struct.unpack_from(">10I", dtb)
    stack = []
    pos = start
    while pos < end:
        token = struct.unpack_from(">I", dtb, pos)[0]
        pos += 4
        if token == 1:
            delimiter = dtb.index(0, pos)
            stack.append(dtb[pos:delimiter].decode())
            pos = ALIGNED(delimiter + 1)
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, offset = struct.unpack_from(">II", dtb, pos)
            pos += 8
            offset += strings
            key = dtb[offset:dtb.index(0, offset)]
            if stack == ["", "reserved-memory", "abox-rmem"] and key == b"size":
                NEED(size == 4, "Unexpected ABOX reserved-memory size format")
                current = struct.unpack_from(">I", dtb, pos)[0]
                if current == STOCK_SIZE:
                    return dtb
                NEED(current == CURRENT_SIZE, "Unexpected ABOX reserved-memory size")
                return dtb[:pos] + struct.pack(">I", STOCK_SIZE) + dtb[pos + 4:]
            pos = ALIGNED(pos + size)
        elif token == 9:
            break
        else:
            NEED(token == 4, "Unexpected DTB token")
    raise ValueError("No ABOX reserved-memory size property")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("module", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    CHECKS["boot_report"](args.baseline)
    source = args.baseline.read_bytes()
    header = list(BOOT.unpack_from(source))
    kernel, ramdisk, dtb = SECTIONS(source, header)
    raw = replace_module(gzip.decompress(ramdisk), args.module.read_bytes())
    NEED(b"stage_abox_firmware_once" in dict(CHECKS["cpio_entries"](raw))["init"].tobytes(),
         "Expected the one-boot firmware staging hook")
    ramdisk = gzip.compress(raw, compresslevel=9, mtime=0)
    dtb = expand_abox_reservation(dtb)
    digest = hashlib.sha1()
    for blob in (kernel, ramdisk, b"", b"", dtb):
        digest.update(blob)
        digest.update(struct.pack("<I", len(blob)))
    header[3] = len(ramdisk)
    header[13] = digest.digest() + bytes(12)
    result = b"".join(PAD(blob, header[8]) for blob in (BOOT.pack(*header), kernel, ramdisk, dtb))
    NEED(len(result) <= 104857600, "Image exceeds 100 MiB boot partition")
    with args.output.open("xb") as out:
        out.write(result)
    report = CHECKS["boot_report"](args.output)
    NEED(report["android_restore_embedded"], "Recovery image missing")
    print(f"{args.output.name}: {report['bytes']} bytes, SHA-256 {report['sha256']}")


if __name__ == "__main__":
    main()
