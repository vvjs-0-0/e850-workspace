#!/usr/bin/env bash
# Run in Ubuntu/WSL. Builds files only; never contacts the board.
set -euo pipefail
PREP_ROOT=${PREP_ROOT:-"$HOME/e850-linux-prep"}
K="$PREP_ROOT/kernel"
R="$PREP_ROOT/bringup"
O="$PREP_ROOT/out"
TC="$PREP_ROOT/clang-r450784e/bin"
JOBS=${JOBS:-6}
[[ -x "$TC/clang" ]] || { echo "Missing Android clang-r450784e in $TC" >&2; exit 1; }
export PATH="$TC:$PATH"
mkdir -p "$O" "$PREP_ROOT/logs"
rm -f "$O/.kernel-complete"
exec > >(tee "$PREP_ROOT/logs/build-kernel.log") 2>&1
date -u
clang --version | head -1
sh "$R/modules/ov5647-pablo/apply.sh" "$K"
sh "$R/modules/ov5647-pablo/bypass.sh" "$K"
sh "$R/modules/e850-hdmi/apply.sh" "$K"
# The documented HDMI bring-up also enables this SoC include; apply.sh handles the overlay.
sed -i 's|^//#include "s5e3830-dpu.dtsi"|#include "s5e3830-dpu.dtsi"|' \
  "$K/arch/arm64/boot/dts/exynos/s5e3830.dts"
export ARCH=arm64 LLVM=1 LLVM_IAS=1 CROSS_COMPILE=aarch64-linux-gnu-
export CROSS_COMPILE_COMPAT=arm-linux-gnueabi-
export TARGET_SOC=s5e3830 KCFLAGS=-D__ANDROID_COMMON_KERNEL__
if [[ ! -f "$O/.configured-e850-prep" ]]; then
  "$K/scripts/kconfig/merge_config.sh" -m -O "$O" \
    "$K/arch/arm64/configs/gki_defconfig" \
    "$K/arch/arm64/configs/s5e3830-base_defconfig" \
    "$K/arch/arm64/configs/erd3830_t_defconfig" \
    "$K/arch/arm64/configs/erd3830_t_mali.cfg" \
    "$K/arch/arm64/configs/s5e3830_userdebug.cfg"
  "$K/scripts/config" --file "$O/.config" --enable DEVTMPFS --enable DEVTMPFS_MOUNT \
    --module CAMERA_CIS_OV5647_OBJ --set-str LOCALVERSION -e850-prep --disable LOCALVERSION_AUTO
  make -C "$K" O="$O" PYTHON=python3 olddefconfig
  touch "$O/.configured-e850-prep"
fi
"$K/scripts/config" --file "$O/.config" --keep-case --enable VT --enable CONSOLE_TRANSLATIONS \
  --enable VT_CONSOLE --enable HW_CONSOLE --enable VT_HW_CONSOLE_BINDING \
  --enable DUMMY_CONSOLE --enable FRAMEBUFFER_CONSOLE --enable FRAMEBUFFER_CONSOLE_DETECT_PRIMARY \
  --enable FONTS --enable FONT_8x8 --enable FONT_TER16x32
make -C "$K" O="$O" PYTHON=python3 olddefconfig
make -C "$K" O="$O" PYTHON=python3 -j"$JOBS" LDFLAGS_vmlinux=--threads=4 Image modules dtbs
for name in e850-vbus e850-cpuhp e850-fbpal; do
  dst="$O/ext-$name"
  mkdir -p "$dst"
  cp "$R/modules/$name/Kbuild" "$R/modules/$name/$name.c" "$dst/"
  make -C "$K" O="$O" PYTHON=python3 -j"$JOBS" M="$dst" modules
done
gcc -O2 "$R/tools/linux510/fbmini.c" $(pkg-config --cflags --libs libusb-1.0) -o "$PREP_ROOT/fbmini"
aarch64-linux-gnu-gcc -Os -static -nostdlib -fno-stack-protector -no-pie "$R/tools/linux510/rebootarg/rebootarg.c" \
  -o "$R/tools/linux510/rebootarg/rebootarg"
cat "$O/include/config/kernel.release"
touch "$O/.kernel-complete"
echo BUILD_COMPLETE
date -u
