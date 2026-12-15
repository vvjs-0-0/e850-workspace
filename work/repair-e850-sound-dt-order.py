#!/usr/bin/env python3
"""Restore the positional ASoC link order in an E850-96 boot image."""

import argparse
import hashlib
from pathlib import Path
import runpy
import struct


SUPPORT = runpy.run_path(str(Path(__file__).with_name("build-e850-abox-test.py")))
CHECKS = SUPPORT["CHECKS"]
BOOT = SUPPORT["BOOT"]
NEED = SUPPORT["NEED"]
ALIGN = SUPPORT["aligned"]
PAD = SUPPORT["pad"]
SECTIONS = SUPPORT["boot_sections"]

# exynos3830_sound.c binds its static exynos_dai array to these OF children
# by position. This build has neither the VTS nor the DisplayPort links.
LINKS = (
    [f"rdma{i}" for i in range(12)]
    + [f"wdma{i}" for i in range(5)]
    + [f"dual{i}" for i in range(5)]
    + [f"ddma{i}" for i in range(6)]
    + ["uaif0", "uaif1", "uaif2", "spdy"]
    + [f"sifs{i}" for i in range(6)]
    + [f"nsrc{i}" for i in range(5)]
    + [f"rdma{i}_be" for i in range(12)]
    + [f"wdma{i}_be" for i in range(5)]
    + ["usb", "echo", "fwd"]
)


def sound_children(dtb):
    magic, total, start, _, _, _, _, _, _, size = struct.unpack_from(">10I", dtb)
    NEED(magic == 0xD00DFEED and start + size <= total <= len(dtb), "Invalid flattened Device Tree")
    stack = []
    children = {}
    pos = start
    while pos < start + size:
        token_at = pos
        token = struct.unpack_from(">I", dtb, pos)[0]
        pos += 4
        if token == 1:  # FDT_BEGIN_NODE
            nul = dtb.index(0, pos)
            name = dtb[pos:nul].decode()
            stack.append((name, token_at))
            pos = ALIGN(nul + 1)
        elif token == 2:  # FDT_END_NODE
            name, node_at = stack.pop()
            if [node[0] for node in stack] == ["", "sound"]:
                NEED(name not in children, f"Duplicate sound link: {name}")
                children[name] = (node_at, pos)
        elif token == 3:  # FDT_PROP
            length = struct.unpack_from(">I", dtb, pos)[0]
            pos = ALIGN(pos + 8 + length)
        elif token == 9:  # FDT_END
            NEED(not stack, "Unclosed Device Tree node")
            return children
        else:
            NEED(token == 4, f"Unexpected Device Tree token: {token}")
    raise ValueError("Device Tree has no end token")


def fix_dtb(dtb):
    children = sound_children(dtb)
    NEED(list(children) == LINKS[::-1], "Sound links do not match the known reversed E850 layout")
    blocks = list(children.values())
    NEED(all(prev[1] == following[0] for prev, following in zip(blocks, blocks[1:])),
         "Sound link blocks are not contiguous")
    reordered = b"".join(dtb[children[name][0]:children[name][1]] for name in LINKS)
    fixed = dtb[:blocks[0][0]] + reordered + dtb[blocks[-1][1]:]
    after = sound_children(fixed)
    NEED(len(fixed) == len(dtb) and list(after) == LINKS, "Unexpected corrected link layout")
    for name, (start, end) in after.items():
        old_start, old_end = children[name]
        NEED(fixed[start:end] == dtb[old_start:old_end], f"Device Tree contents changed for {name}")
    return fixed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    original = CHECKS["boot_report"](args.source)
    NEED(original["android_restore_embedded"], "Expected an image with Android recovery included")
    data = args.source.read_bytes()
    header = list(BOOT.unpack_from(data))
    kernel, ramdisk, dtb = SECTIONS(data, header)
    dtb = fix_dtb(dtb)
    digest = hashlib.sha1()
    for blob in (kernel, ramdisk, b"", b"", dtb):
        digest.update(blob)
        digest.update(struct.pack("<I", len(blob)))
    header[13] = digest.digest() + bytes(12)
    image = b"".join(PAD(section, header[8]) for section in (BOOT.pack(*header), kernel, ramdisk, dtb))
    NEED(len(image) == len(data), "Image size changed unexpectedly")
    with args.output.open("xb") as out:
        out.write(image)
    report = CHECKS["boot_report"](args.output)
    print(f"{args.output.name}: {report['bytes']} bytes, SHA-256 {report['sha256']}")


if __name__ == "__main__":
    main()
