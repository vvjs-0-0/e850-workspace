#!/usr/bin/env python3
"""Adapt pinned upstream packaging scripts for an amd64 WSL host, ARM64 target."""
from pathlib import Path
import os
import re

root = Path(os.environ.get("PREP_ROOT", str(Path.home() / "e850-linux-prep"))).resolve()
kit = Path(__file__).resolve().parents[1]
src = root / "bringup/tools/linux510"
dst = root / "scripts"
dst.mkdir(exist_ok=True)
for name in ("build-rootfs.sh", "build-bootimg.sh"):
    s = (src / name).read_text().replace("\r\n", "\n")
    mounts = {"o": str(root / "out"), "t": str(src),
              "out": str(root / "images"), "b": str(root / "backup")}
    s = re.sub(r"/(out|o|t|b)(?=/|\b)", lambda m: mounts[m[1]], s)
    s = s.replace("strip --strip-debug", "aarch64-linux-gnu-strip --strip-debug")
    if name == "build-rootfs.sh":
        s = s.replace("R=/tmp/rootfs", f"R={root}/rootfs")
        s = s.replace("debootstrap --arch=arm64", "debootstrap --foreign --arch=arm64")
        s = s.replace("python3-numpy,ca-certificates", "python3-numpy,python3-pil,busybox-static,ca-certificates")
        s = s.replace("bookworm $R http://deb.debian.org/debian", "bookworm $R https://deb.debian.org/debian\n"
            "install -m 755 /usr/bin/qemu-aarch64-static $R/usr/bin/qemu-aarch64-static\n"
            "chroot $R /debootstrap/debootstrap --second-stage")
        s = s.replace("# Kernel modules (stripped)",
            f"while [ ! -f {root}/out/.kernel-complete ]; do sleep 5; done\n"
            f'python3 "{kit}/scripts/install-rps.py" --root "$R"\n# Kernel modules (stripped)')
        # A raw ext4 image is useful for host-side fsck; keep it as well as the sparse image.
        s = s.replace(f"rm {root}/images/rootfs.ext4", "# retain rootfs.ext4 for e2fsck verification")
        final = "#!/bin/sh\nset -eu\nSIZE=${SIZE:-3G}\n" + f"R={root}/rootfs\n"
        final += s[s.index(f"while [ ! -f {root}/out/.kernel-complete ]"):]
        (dst / "finalize-rootfs.sh").write_text(final, newline="\n")
    else:
        s = s.replace("IRD=/tmp/initramfs", f"IRD={root}/initramfs")
        s = s.replace("cp /bin/busybox $IRD/bin/busybox", f"cp {root}/rootfs/bin/busybox $IRD/bin/busybox")
    target = dst / name
    target.write_text(s, newline="\n")
    target.chmod(0o755)
    print(target)
