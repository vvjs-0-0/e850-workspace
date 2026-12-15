#!/usr/bin/env python3
"""Build an E850 boot image that can stage ABOX firmware for one boot."""

import argparse
import gzip
import hashlib
from pathlib import Path
import runpy
import struct


CHECKS = runpy.run_path(str(Path(__file__).resolve().parents[1]
                            / "outputs/e850-linux-kit/scripts/verify-images.py"))
BOOT = CHECKS["BOOT"]
NEED = CHECKS["need"]

STAGE = b'''stage_abox_firmware_once() (
    audio_dev=/dev/mmcblk0p24
    audio_root=/tmp/e850-abox-root
    audio_stage=/lib/e850-abox-staging
    audio_request=$audio_root/etc/e850-abox-test-once

    [ -b "$audio_dev" ] && mkdir -p "$audio_root" || return 0
    mount -t ext4 -o ro,noload "$audio_dev" "$audio_root" || return 0
    if [ ! -f "$audio_request" ]; then
        umount "$audio_root"
        return
    fi

    if ! mkdir "$audio_stage"; then
        log "ABOX test: staging directory unavailable"
        umount "$audio_root"
        return 1
    fi
    for name in calliope_sram.bin calliope_dram.bin calliope_sram_2.bin calliope_dram_2.bin abox_tplg.bin; do
        if ! [ -s "$audio_root/lib/firmware/$name" ] ||
           ! cp "$audio_root/lib/firmware/$name" "$audio_stage/"; then
            log "ABOX test: could not stage $name"
            umount "$audio_root"
            return 1
        fi
    done
    umount "$audio_root" || return 1

    # Consume the request before exposing the files to the driver. A power
    # cycle after a failed audio initialization then uses the baseline path.
    mount -t ext4 -o rw "$audio_dev" "$audio_root" || return 1
    if ! { rm "$audio_request" && sync; }; then
        umount "$audio_root"
        return 1
    fi
    umount "$audio_root" || return 1
    [ ! -e /lib/firmware ] && mv "$audio_stage" /lib/firmware || return 1
    log "ABOX test: firmware available before stage 2"
)
stage_abox_firmware_once || log "ABOX test: skipped firmware injection"

'''


def aligned(size, alignment=4):
    return (size + alignment - 1) // alignment * alignment


def pad(data, alignment=4):
    return data + bytes(aligned(len(data), alignment) - len(data))


def boot_sections(image, header):
    page = header[8]
    offset = page
    for size in (header[1], header[3], header[18]):
        yield image[offset:offset + size]
        offset += aligned(size, page)


def replace_init(archive, transform):
    files = dict(CHECKS["cpio_entries"](archive))
    new_init = transform(bytes(files["init"]))
    at = 0
    for name, contents in CHECKS["cpio_entries"](archive):
        name_size = int(archive[at + 94:at + 102], 16)
        body_at = aligned(at + 110 + name_size)
        next_at = aligned(body_at + len(contents))
        if name == "init":
            rewritten = (archive[:at + 54] + f"{len(new_init):08x}".encode()
                         + archive[at + 62:body_at] + pad(new_init) + archive[next_at:])
            rewritten = pad(rewritten, 512)
            expected = {**files, "init": new_init}
            NEED(dict(CHECKS["cpio_entries"](rewritten)) == expected, "Other archive entries changed")
            return rewritten
        at = next_at
    raise ValueError("Init entry not found")


def patch_init(archive):
    install_point = b"STAGE2=; NOSWITCH=\n"
    NEED("lib/firmware" not in dict(CHECKS["cpio_entries"](archive)),
         "Initramfs already contains a firmware directory")

    def insert_stage(init):
        NEED(init.count(install_point) == 1, "Unexpected stage 2 init script")
        return init.replace(install_point, STAGE + install_point, 1)

    return replace_init(archive, insert_stage)


def build(source, output, update_archive=patch_init):
    baseline = CHECKS["boot_report"](source)
    NEED(baseline["android_restore_embedded"], "Expected a boot image with Android recovery included")
    image = source.read_bytes()
    header = list(BOOT.unpack_from(image))
    page = header[8]
    kernel, ramdisk, dtb = boot_sections(image, header)
    ramdisk = gzip.compress(update_archive(gzip.decompress(ramdisk)), compresslevel=9, mtime=0)
    header[3] = len(ramdisk)
    digest = hashlib.sha1()
    for blob in (kernel, ramdisk, b"", b"", dtb):
        digest.update(blob)
        digest.update(struct.pack("<I", len(blob)))
    header[13] = digest.digest() + bytes(12)
    rebuilt = b"".join(pad(section, page) for section in (BOOT.pack(*header), kernel, ramdisk, dtb))
    NEED(len(rebuilt) <= 104857600, "Boot image exceeds 100 MiB boot partition")
    with output.open("xb") as stream:
        stream.write(rebuilt)
    report = CHECKS["boot_report"](output)
    reread = output.read_bytes()
    read_kernel, _, read_dtb = boot_sections(reread, BOOT.unpack_from(reread))
    NEED(read_kernel == kernel and read_dtb == dtb, "Kernel or DTB changed")
    print(f"{source.name} ({baseline['sha256']}) -> {report['file']} ({report['sha256']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
