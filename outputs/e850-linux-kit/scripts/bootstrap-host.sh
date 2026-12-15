#!/usr/bin/env bash
# Ubuntu 22.04 / WSL build dependencies. No board access and no distribution upgrade.
set -euo pipefail
sudo apt-get update
sudo apt-get install -y build-essential git curl bc bison flex libssl-dev libelf-dev \
  gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu gcc-arm-linux-gnueabi \
  binutils-arm-linux-gnueabi device-tree-compiler dwarves python3 python3-venv \
  qemu-user-static binfmt-support debootstrap busybox-static kmod cpio pkg-config \
  libusb-1.0-0-dev android-sdk-libsparse-utils e2fsprogs zstd
mountpoint -q /proc/sys/fs/binfmt_misc || sudo mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc
sudo update-binfmts --import qemu-aarch64
sudo update-binfmts --enable qemu-aarch64
