#!/usr/bin/env bash
# Rebuild the ABOX module in the existing E850 kernel build tree.
set -euo pipefail

workspace=$(cd -- "$(dirname -- "$0")/.." && pwd)
prep=${E850_PREP_ROOT:-"$HOME/e850-linux-prep"}
source_dir=$prep/kernel
build_dir=$prep/out
toolchain=$prep/clang-r450784e/bin
session=$workspace/outputs/e850-board-session
output=$session/boot-linux510-abox-32m.img
base_image=$session/boot-linux510-abox-once-usb-hub.img
abox_source=$source_dir/sound/soc/samsung/abox
case "${1:-}" in
    '') ;;
    --core-order) output=$session/boot-linux510-abox-core-order.img ;;
    --ipc-queues)
        base_image=$session/boot-linux510-abox-sound-links.img
        output=$session/boot-linux510-abox-ipc-queues.img
        ;;
    --hold-dsp)
        base_image=$session/boot-linux510-abox-ipc-queues.img
        output=$session/boot-linux510-abox-hold-dsp.img
        ;;
    *) echo "Usage: $0 [--core-order|--ipc-queues|--hold-dsp]" >&2; exit 2 ;;
esac

[[ -x "$toolchain/clang" && -r "$build_dir/Module.symvers" && -r "$build_dir/.config" ]] || {
    echo 'The original E850 WSL kernel build tree is required.' >&2
    exit 1
}
grep -Fxq 'CONFIG_SND_SOC_SAMSUNG_ABOX_DRAM_SIZE=0x1400000' "$build_dir/.config"
grep -Fxq '5.10.157-e850-prep' "$build_dir/include/config/kernel.release"
[[ -r "$base_image" ]] || { echo "Missing base boot image at $base_image" >&2; exit 1; }
[[ ! -e "$output" ]] || { echo "Image already exists at $output" >&2; exit 1; }
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cat > "$scratch/abox-memory.h" <<'EOF'
#include <generated/autoconf.h>
#undef CONFIG_SND_SOC_SAMSUNG_ABOX_DRAM_SIZE
#define CONFIG_SND_SOC_SAMSUNG_ABOX_DRAM_SIZE 0x2000000
EOF

# External modpost reads the complete, existing Module.symvers. Keep the
# original component lists, but link only the module that uses the new size.
cp -- "$abox_source/"*.c "$abox_source/"*.h "$scratch/"
sed '/^obj-/d' "$abox_source/Makefile" > "$scratch/Kbuild"
printf '\nobj-m += snd-soc-samsung-abox.o\n' >> "$scratch/Kbuild"
if [[ -n ${1:-} ]]; then
    patch --batch --forward --fuzz=0 -d "$scratch" -p1 < "$workspace/work/abox-core-before-runtime-pm.patch"
fi
if [[ ${1:-} == --ipc-queues || ${1:-} == --hold-dsp ]]; then
    patch --batch --forward --fuzz=0 -d "$scratch" -p1 < "$workspace/work/abox-restore-ipc-queue-lengths.patch"
fi
if [[ ${1:-} == --hold-dsp ]]; then
    patch --batch --forward --fuzz=0 -d "$scratch" -p1 < "$workspace/work/abox-hold-dsp-at-boot.patch"
fi

export PATH="$toolchain:$PATH"
export ARCH=arm64 LLVM=1 LLVM_IAS=1 TARGET_SOC=s5e3830
export CROSS_COMPILE=aarch64-linux-gnu- CROSS_COMPILE_COMPAT=arm-linux-gnueabi-
make -C "$source_dir" O="$build_dir" M="$scratch" PYTHON=python3 -j"${JOBS:-6}" \
    KCFLAGS="-D__ANDROID_COMMON_KERNEL__ -include $scratch/abox-memory.h" modules
aarch64-linux-gnu-strip --strip-debug -o "$scratch/abox.ko" "$scratch/snd-soc-samsung-abox.ko"
python3 "$workspace/work/repack-e850-abox-32m.py" \
    "$base_image" "$scratch/abox.ko" "$output"
