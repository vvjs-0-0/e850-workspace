import concurrent.futures
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import wave


TARGETS = (
    "alsa-utils", "vim", "git", "curl", "wget", "zip", "unzip", "tree",
    "htop", "tmux", "jq", "file", "usbutils", "build-essential", "cmake",
    "pkg-config", "python3-venv",
)
WORK = Path("work")
OUTPUT = Path("outputs")
DESTINATION = OUTPUT / "e850-tools"

sys.path.insert(0, str(WORK / "e850-xfce-python"))
solver = (WORK / "e850-xfce-resolve.py").read_text(encoding="utf-8")
target_section = solver.index("TARGETS = (")
resolver = {"TARGETS": TARGETS}
exec(compile(solver[:target_section] + solver[solver.index("\n)", target_section) + 2:
             solver.index("entries = ")], "e850 dependency resolver", "exec"), resolver)

# The bundle also works on the original Debian image before Xfce is installed.
selected = resolver["selected"]
assert all(name in resolver["active"] for name in TARGETS)
upgrades = selected.keys() & resolver["installed"].keys()
print(f"{len(selected)} packages, upgrades: {', '.join(sorted(upgrades)) or 'none'}", flush=True)

debs = DESTINATION / "debs"
debs.mkdir(parents=True, exist_ok=True)
cached_folders = (debs, OUTPUT / "e850-audio/debs", OUTPUT / "e850-xfce/debs")


def verify(path, metadata):
    if not path.is_file() or path.stat().st_size != int(metadata["Size"]):
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == metadata["SHA256"]


def prepare_package(metadata):
    assert metadata["Architecture"] in ("arm64", "all")
    name = Path(metadata["Filename"]).name
    destination = debs / name
    for root in cached_folders:
        source = root / name
        if verify(source, metadata):
            if source != destination:
                shutil.copyfile(source, destination)
            break
    else:
        subprocess.run(["curl.exe", "-fLsS", "--retry", "2", "--max-time", "45",
                        metadata["base"] + "/" + metadata["Filename"],
                        "-o", str(destination)], check=True)
    assert verify(destination, metadata), name
    record = resolver["Deb822"]({key: value for key, value in metadata.items() if key != "base"})
    record["Filename"] = "./debs/" + name
    return record.dump(), f"{metadata['SHA256']}  debs/{name}"


with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
    packages = list(pool.map(prepare_package, (selected[name] for name in sorted(selected))))

sample = DESTINATION / "test.wav"
shutil.copyfile(OUTPUT / "e850-audio/test.wav", sample)
with wave.open(str(sample)) as audio:
    assert audio.getnframes() > 0

checksums = [checksum for _, checksum in packages]
checksums.append(f"{hashlib.sha256(sample.read_bytes()).hexdigest()}  {sample.name}")
(DESTINATION / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="ascii", newline="\n")
(DESTINATION / "Packages").write_text("\n".join(record for record, _ in packages) + "\n",
                                      encoding="utf-8", newline="\n")

installer = (OUTPUT / "e850-audio/install.sh").read_text(encoding="utf-8")
installer = installer[:installer.index("DEBIAN_FRONTEND=noninteractive offline_apt")]
installer += "DEBIAN_FRONTEND=noninteractive offline_apt --no-remove --no-install-recommends install \\\n"
installer += "    alsa-utils vim git curl wget zip unzip tree htop tmux jq file usbutils \\\n"
installer += "    build-essential cmake pkg-config python3-venv\n"
installer += "vi --version >/dev/null\n"
installer += "aplay --version\n"
installer += "echo 'Installed. Run aplay /mnt/usb/e850-tools/test.wav to check playback.'\n"
(DESTINATION / "install.sh").write_text(installer, encoding="utf-8", newline="\n")

size = sum(path.stat().st_size for path in DESTINATION.rglob("*") if path.is_file())
installed_size = sum(int(pkg["Installed-Size"]) for pkg in selected.values())
print(f"Verified {len(packages)} packages. USB: {size / 2**20:.1f} MiB. "
      f"Installed size of bundled packages: {installed_size / 1024:.1f} MiB.")
