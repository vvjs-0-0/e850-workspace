#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run this installer as root.' >&2
    exit 1
fi

. /etc/os-release
if [ "${VERSION_CODENAME:-}" != bookworm ] || [ "$(dpkg --print-architecture)" != arm64 ]; then
    echo 'This bundle requires Debian 12 (bookworm) on ARM64.' >&2
    exit 1
fi

repo=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
case "$repo" in
    *[[:space:]]*) echo 'Mount the USB at a path without spaces, such as /mnt/usb.' >&2; exit 1 ;;
esac

cd "$repo"
echo 'Verifying offline packages...'
sha256sum --quiet -c SHA256SUMS

apt_work=$(mktemp -d)
trap 'rm -rf -- "$apt_work"' EXIT
mkdir "$apt_work/lists"
chmod 755 "$apt_work" "$apt_work/lists"
printf 'deb [trusted=yes] file:%s ./\n' "$repo" > "$apt_work/sources.list"

offline_apt() {
    apt-get -o "Dir::Etc::sourcelist=$apt_work/sources.list" \
        -o 'Dir::Etc::sourceparts=-' \
        -o "Dir::State::lists=$apt_work/lists" \
        -o 'Acquire::Languages=none' "$@"
}

offline_apt update
DEBIAN_FRONTEND=noninteractive offline_apt --no-remove --no-install-recommends install \
    alsa-utils vim git curl wget zip unzip tree htop tmux jq file usbutils \
    build-essential cmake pkg-config python3-venv
vi --version >/dev/null
aplay --version
echo 'Installed. Run aplay /mnt/usb/e850-tools/test.wav to check playback.'
