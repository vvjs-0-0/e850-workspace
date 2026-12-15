#!/system/bin/sh
# Execute as su 0 on the Android board, after checking the USB mount path.
# Reads partitions and writes backup files only to removable USB storage.
# Does not change USB roles, boot flags, switches, partitions or firmware.
set -eu
set -o pipefail
[ "$(id -u)" = 0 ] || { echo 'Run this script with su 0 sh' >&2; exit 1; }
USB=${1:?usage: su 0 sh backup-android.sh /mnt/media_rw/USB-UUID}
USB=$(readlink -f "$USB")
case "$USB" in /mnt/media_rw/*) ;; *) echo 'Destination must be the mounted USB root' >&2; exit 1 ;; esac
[ "$(dirname "$USB")" = /mnt/media_rw ] || { echo 'Pass the USB mount root, not a subdirectory' >&2; exit 1; }
grep -q " $USB " /proc/mounts || { echo 'USB destination is not mounted' >&2; exit 1; }
DEST="$USB/e850-android-backup-$(date +%Y%m%d-%H%M%S)"
mkdir "$DEST"
uname -a > "$DEST/uname.txt"
cat /proc/partitions > "$DEST/partitions.txt"
cat /proc/mounts > "$DEST/mounts.txt"
getprop ro.build.fingerprint > "$DEST/build-fingerprint.txt"
getprop ro.product.board > "$DEST/product-board.txt"
BYNAME=
for p in /dev/block/by-name /dev/block/platform/*/by-name /dev/block/platform/*/*/by-name; do
    [ -e "$p/boot" ] && { BYNAME=$p; break; }
done
[ -n "$BYNAME" ] || { echo 'No boot partition label found. Stop and inspect the partition map.' >&2; exit 1; }
ls -l "$BYNAME" > "$DEST/by-name.txt"
printf 'Backs up named Android system partitions. Does NOT back up userdata or boot0/boot1.\n' > "$DEST/SCOPE.txt"
printf 'boot0/boot1 reads were reported to crash this old kernel; they are deliberately omitted.\n' >> "$DEST/SCOPE.txt"
for name in boot recovery dtbo vbmeta super misc; do
    [ -e "$BYNAME/$name" ] || { echo "skip absent partition: $name"; continue; }
    dev=$(readlink -f "$BYNAME/$name")
    echo "backing up $name ($dev)"
    sha256sum "$dev" | awk '{print $1}' > "$DEST/$name.raw.sha256"
    dd if="$dev" bs=1048576 | gzip -1 > "$DEST/$name.img.gz.partial"
    # Android 10 gzip may not implement -t. The decompression + SHA-256 below
    # verifies the full stream; pipefail also catches decompression/CRC errors.
    got=$(gzip -dc "$DEST/$name.img.gz.partial" | sha256sum | awk '{print $1}')
    want=$(cat "$DEST/$name.raw.sha256")
    [ "$got" = "$want" ] || { echo "Readback mismatch for $name; stop." >&2; exit 1; }
    mv "$DEST/$name.img.gz.partial" "$DEST/$name.img.gz"
done
[ -s "$DEST/boot.img.gz" ] && [ -s "$DEST/super.img.gz" ] || {
    echo 'Required boot/super backup missing. Backup is incomplete.' >&2; exit 1;
}
sync
echo "BACKUP_COMPLETE $DEST"
echo 'Copy this directory to the PC and verify there before any flashing.'
