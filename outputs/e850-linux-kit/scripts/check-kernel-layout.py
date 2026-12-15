#!/usr/bin/env python3
"""Check capture-tool ABI assumptions against the actual compiled ARM64 kernel modules."""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("out", type=Path)
a = ap.parse_args()
release = (a.out / "include/config/kernel.release").read_text().strip()
camera = a.out / "drivers/media/platform/exynos/camera/fimc-is.ko"
expected = (("camera2_shot_ext", "shot", 0xb38),
            ("camera2_shot_ext", "node_group", 0x58),
            ("camera2_shot", "magicNumber", 0xbc98),
            ("camera2_node_group", "capture", 0x30))
layouts = {}
for kind, member, offset in expected:
    if kind not in layouts:
        layouts[kind] = subprocess.check_output(["pahole", "-C", kind, str(camera)], text=True)
    pattern = r"\b" + re.escape(member) + r"(?:\[[^]]+\])?;\s*/\*\s*(\d+)\s+\d+"
    match = re.search(pattern, layouts[kind])
    if not match or int(match[1]) != offset:
        ap.error(f"Capture ABI mismatch: {kind}.{member}, expected {offset}")
node_layout = subprocess.check_output(["pahole", "-C", "camera2_node", str(camera)], text=True)
if not re.search(r"/\* size: 48,", node_layout):
    ap.error("Unexpected camera2_node size")
modules = list(a.out.rglob("*.ko"))
for module in modules:
    with module.open("rb") as f:
        header = f.read(20)
    if header[:4] != b"\x7fELF" or struct.unpack_from("<H", header, 18)[0] != 183:
        ap.error(f"Not an ARM64 module: {module}")
    # kmod may otherwise prefer the running WSL kernel's built-in metadata for names like fb.
    values = subprocess.check_output(["modinfo", "-k", release, "-F", "vermagic", str(module)], text=True).split()
    if not values:
        ap.error(f"Missing version metadata: {module}")
    vermagic = values[0]
    if vermagic != release:
        ap.error(f"Module release mismatch: {module}")
print(json.dumps({"kernel_release": release, "arm64_modules_checked": len(modules),
                  "capture_metadata_abi_matches": True,
                  "shot_offset": 0xb38, "magic_number_offset_within_shot": 0xbc98,
                  "node_group_offset": 0x58, "capture_offset_within_group": 0x30,
                  "node_bytes": 48}, indent=2))
