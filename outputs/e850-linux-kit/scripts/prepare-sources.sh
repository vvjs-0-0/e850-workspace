#!/usr/bin/env bash
set -euo pipefail
KIT=$(cd "$(dirname "$0")/.." && pwd)
CACHE=${CACHE_DIR:-"$KIT/../../work/linux-prep"}
PREP_ROOT=${PREP_ROOT:-"$HOME/e850-linux-prep"}
mkdir -p "$CACHE" "$PREP_ROOT"
fetch() {
  local file=$1 sum=$2 url=$3
  if [[ ! -f "$CACHE/$file" ]]; then
    curl -fL --retry 2 "$url" -o "$CACHE/$file.partial"
    mv "$CACHE/$file.partial" "$CACHE/$file"
  fi
  printf '%s  %s\n' "$sum" "$CACHE/$file" | sha256sum -c -
}
fetch kernel-3b6b9ca51034.tar.gz 713002d2acf4a44863d8f83551c6705809b106e861618a8298e84c038e7ebf84 \
  'https://gitlab.com/api/v4/projects/33991890/repository/archive.tar.gz?sha=3b6b9ca5103485746684be1921bc01c0c04c8420'
fetch clang-r450784e.tar.gz aa351e2c72758d51dae3570f0632496d80cec0bb246a521fa4953eb60104555b \
  'https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+archive/9f759dee5cdc5f85d076c642a192f6a9232f7058/clang-r450784e.tar.gz'
if [[ ! -f "$PREP_ROOT/kernel/Makefile" ]]; then
  mkdir -p "$PREP_ROOT/kernel"
  tar -xzf "$CACHE/kernel-3b6b9ca51034.tar.gz" --strip-components=1 -C "$PREP_ROOT/kernel"
fi
if [[ ! -x "$PREP_ROOT/clang-r450784e/bin/clang" ]]; then
  mkdir -p "$PREP_ROOT/clang-r450784e"
  tar -xzf "$CACHE/clang-r450784e.tar.gz" -C "$PREP_ROOT/clang-r450784e"
fi
if [[ ! -f "$PREP_ROOT/bringup/README.md" ]]; then
  mkdir -p "$PREP_ROOT/bringup"
  tar -xf "$KIT/sources/bringup-97cdaf49.tar" -C "$PREP_ROOT/bringup"
fi
python3 - "$PREP_ROOT/bringup" <<'PY'
from pathlib import Path
import sys
for p in Path(sys.argv[1]).rglob('*'):
    if p.is_file():
        data = p.read_bytes()
        if b'\0' not in data and b'\r\n' in data:
            p.write_bytes(data.replace(b'\r\n', b'\n'))
PY
echo "Sources prepared: $PREP_ROOT"
