#!/usr/bin/env python3
"""Add the RPS program to a staged Debian rootfs; never installs on the host OS."""
import argparse
import hashlib
from pathlib import Path
import shutil
import zipfile

KIT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--root", type=Path, required=True)
a = ap.parse_args()
root = a.root.resolve(strict=True)
if root == Path("/") or not (root / "etc/debian_version").exists():
    ap.error("Expected a staged Debian rootfs, not the running system")
model = KIT / "rps/RPS_PreTrained_DenseNet.tflite"
expected = "cb82776a4f8fdadb9b40bfbac5e90e62756dde1d19a065bd60dae0da29b8dee7"
if hashlib.sha256(model.read_bytes()).hexdigest() != expected:
    ap.error("Model SHA-256 mismatch")
wheel = KIT / "wheels/tflite_runtime-2.14.0-cp311-cp311-manylinux_2_34_aarch64.whl"
if hashlib.sha256(wheel.read_bytes()).hexdigest() != "ce9fa5d770a9725c746dcbf6f59f3178233b3759f09982e8b2db8d2234c333b0":
    ap.error("ARM64 runtime SHA-256 mismatch")
dst = root / "opt/e850-rps"
(dst / "vendor").mkdir(parents=True, exist_ok=True)
for source in (model, KIT / "rps/rps.py"):
    shutil.copy2(source, dst / source.name)
with zipfile.ZipFile(wheel) as archive:
    for name in archive.namelist():
        if name.startswith("/") or ".." in Path(name).parts:
            ap.error("Unsafe wheel path")
    archive.extractall(dst / "vendor")
launcher = root / "usr/local/bin/e850-rps"
launcher.write_text('#!/bin/sh\nexec /usr/bin/python3 /opt/e850-rps/rps.py "$@"\n', newline="\n")
launcher.chmod(0o755)
print(dst)
