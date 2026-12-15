#!/usr/bin/env python3
"""Make the tested E850 headphone route available on each opted-in Debian boot."""

import argparse
from pathlib import Path
import runpy


SUPPORT = runpy.run_path(str(Path(__file__).with_name("build-e850-abox-test.py")))
NEED = SUPPORT["NEED"]


SERVICE = b"""[Unit]
Description=E850-96 onboard headphone jack
ConditionPathExists=/etc/e850-onboard-audio
After=local-fs.target systemd-modules-load.service alsa-state.service alsa-restore.service

[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=25s
ExecStart=/bin/sh /etc/systemd/system/e850-onboard-audio.sh

[Install]
WantedBy=multi-user.target
"""

JACK_SETUP = b"""#!/bin/sh
set -eu

power=/sys/bus/platform/devices/14a50000.abox/power
if [ "$(cat "$power/runtime_status")" != active ] ||
   [ "$(cat "$power/autosuspend_delay_ms")" != -1 ]; then
    echo "Calliope did not stay awake; skipping audio card initialization" >&2
    exit 1
fi

modprobe snd-soc-aud3004x-5p
modprobe exynos3830_sound

card=hw:ExynosMadera
attempt=0
while ! amixer -D "$card" cget "name='ABOX UAIF0 Width'" >/dev/null 2>&1; do
    if [ "$attempt" -ge 10 ]; then
        echo "ExynosMadera mixer did not become ready" >&2
        exit 1
    fi
    attempt=$((attempt + 1))
    sleep 1
done

# Let the card's udev events and ALSA state restore finish before setting the route.
udevadm settle --timeout=5

set_control() {
    amixer -q -D "$card" cset "name='$1'" "$2"
}

set_control 'ABOX UAIF0 Width' 16
set_control 'ABOX UAIF0 Channel' 2
set_control 'ABOX UAIF0 Rate' 48000
set_control 'ABOX SIFS0 Width' 16
set_control 'ABOX SPUS OUT1' SIFS0
set_control 'ABOX UAIF0 SPK' SIFS0
set_control 'DAC Center Mixer' 'LR/2'
set_control 'DAC Gain' 110
set_control 'HP HP On' 1
echo "Onboard jack configured on ExynosMadera PCM 1"
"""


def install_service():
    return b"""install_onboard_audio() (
    units=/newroot/etc/systemd/system
    name=e850-onboard-audio.service
    wants="$units/multi-user.target.wants"
    [ -d "$units" ] || return 1

    install_audio_file() {
        destination=$1
        if [ -f "$destination" ]; then
            cat >/dev/null
            return
        fi
        [ ! -e "$destination" ] && [ ! -L "$destination" ] || return 1
        temp=$(mktemp "$units/.e850-onboard-audio.XXXXXX") || return 1
        if cat >"$temp" && chmod 0644 "$temp" && mv "$temp" "$destination"; then
            return 0
        fi
        rm -f "$temp"
        return 1
    }

    install_audio_file "$units/e850-onboard-audio.sh" <<'E850_JACK_SETUP' || return 1
""" + JACK_SETUP + b"""E850_JACK_SETUP
    install_audio_file "$units/$name" <<'E850_JACK_SERVICE' || return 1
""" + SERVICE + b"""E850_JACK_SERVICE
    mkdir -p "$wants" || return 1
    [ "$(readlink "$wants/$name")" = "../$name" ] ||
        ln -s "../$name" "$wants/$name"
)

"""


def replace_once(data, old, new):
    NEED(data.count(old) == 1, f"Unexpected initramfs boot hook: {old!r}")
    return data.replace(old, new, 1)


def enable_onboard_audio(init):
    stage = SUPPORT["STAGE"]
    revised = replace_once(
        stage,
        b'    if [ ! -f "$audio_request" ]; then\n',
        b'    audio_persistent=$audio_root/etc/e850-onboard-audio\n'
        b'    if [ -f "$audio_persistent" ]; then\n'
        b'        audio_keep=1\n'
        b'    elif [ ! -f "$audio_request" ]; then\n',
    )
    consume_start = revised.index(b"    # Consume the request")
    consume_end = revised.index(b"    [ ! -e /lib/firmware ]", consume_start)
    consume = revised[consume_start:consume_end].rstrip(b"\n").splitlines()
    revised = (
        revised[:consume_start]
        + b'    if [ -z "$audio_keep" ]; then\n'
        + b"".join(b"    " + line + b"\n" for line in consume)
        + b"    fi\n"
        + revised[consume_end:]
    )
    init = replace_once(init, stage, revised + install_service())
    switch = b'        log "switching to $root"\n'
    return replace_once(
        init, switch,
        b"        if [ -f /newroot/etc/e850-onboard-audio ]; then\n"
        b"            install_onboard_audio || log 'could not install onboard audio service'\n"
        b"        fi\n" + switch,
    )


def update_archive(archive):
    return SUPPORT["replace_init"](archive, enable_onboard_audio)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    SUPPORT["build"](args.source, args.output, update_archive)
