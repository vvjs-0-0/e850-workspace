"""Bundle the official ARM server with private Ubuntu libraries (no system upgrade)."""
import io
import json
import lzma
from pathlib import Path
import re
import shutil
import sys
import tarfile
import urllib.request

from prepare import ROOT, download, digest
sys.path.insert(0, str(ROOT / "hostdeps"))
import zstandard


def fields(text):
    result = {}
    for line in text.splitlines():
        if line and not line[0].isspace() and ": " in line:
            key, value = line.split(": ", 1)
            result[key] = value
    return result


def unpack_deb(path, destination):
    raw = path.read_bytes()
    if raw[:8] != b"!<arch>\n":
        raise ValueError("Not a Debian archive")
    pos = 8
    while pos + 60 <= len(raw):
        header = raw[pos:pos + 60]
        name = header[:16].decode().strip().rstrip("/")
        size = int(header[48:58])
        pos += 60
        if name.startswith("data.tar"):
            data = raw[pos:pos + size]
            if name.endswith(".zst"):
                with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)) as r:
                    data = r.read()
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                members = {m.name.removeprefix("./"): m for m in tar.getmembers()}
                for filename, member in members.items():
                    if "/" not in filename or ".so" not in Path(filename).name:
                        continue
                    # Materialize symlink contents: Windows extraction needs no
                    # symlink permission and all libraries live in a flat private dir.
                    current = member
                    for _ in range(8):
                        if not (current.issym() or current.islnk()):
                            break
                        target = current.linkname
                        if target.startswith("/"):
                            target = target[1:]
                        else:
                            target = str(Path(current.name).parent / target).replace("\\", "/").removeprefix("./")
                        current = members.get(target) or members.get("usr/" + target)
                        if current is None:
                            break
                    if current is None or not current.isfile():
                        continue
                    stream = tar.extractfile(current)
                    (destination / Path(filename).name).write_bytes(stream.read())
            return
        pos += size + size % 2
    raise ValueError("Missing Debian data archive")


def main():
    url = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b13085"
    with urllib.request.urlopen(url, timeout=45) as response:
        release = json.load(response)
    asset = next(a for a in release["assets"] if a["name"] == "llama-b13085-bin-ubuntu-arm64.tar.gz")
    archive = download(asset["browser_download_url"], "llama-ubuntu-arm64.tar.gz", asset["digest"].split(":")[1])
    runtime = ROOT / "arm64-runtime"
    libraries = runtime / "lib"
    libraries.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            name = Path(member.name).name
            if member.isfile() and name == "LICENSE":
                (runtime / "LLAMA-LICENSE").write_bytes(tar.extractfile(member).read())
            if member.isfile() and (name == "llama-server" or ".so" in name):
                (libraries / name).write_bytes(tar.extractfile(member).read())
        # Release libraries have version symlinks; copy each target's bytes.
        for member in tar.getmembers():
            name = Path(member.name).name
            if member.issym() and ".so" in name:
                target = libraries / Path(member.linkname).name
                if target.exists():
                    shutil.copyfile(target, libraries / name)
    packages = {}
    base = "https://ports.ubuntu.com/ubuntu-ports/"
    for suite in ("noble", "noble-updates", "noble-security"):
        index = download(base + f"dists/{suite}/main/binary-arm64/Packages.xz", f"ubuntu-{suite}-Packages.xz")
        for block in lzma.decompress(index.read_bytes()).decode().split("\n\n"):
            entry = fields(block)
            if entry.get("Architecture") in {"arm64", "all"} and "Filename" in entry:
                packages[entry["Package"]] = entry
    roots = ["libc6", "libstdc++6", "libgcc-s1", "libgomp1", "libcurl4t64"]
    seen = set()
    selected = []
    queue = list(roots)
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        entry = packages.get(name)
        if entry is None:
            raise RuntimeError("Unresolved runtime dependency: " + name)
        package = download(base + entry["Filename"], "arm64-" + Path(entry["Filename"]).name, entry["SHA256"])
        unpack_deb(package, libraries)
        selected.append({"package": name, "version": entry["Version"], "sha256": entry["SHA256"]})
        for dependency in (entry.get("Pre-Depends", "") + "," + entry.get("Depends", "")).split(","):
            alternatives = [re.split(r"[ (]", part.strip())[0].split(":")[0] for part in dependency.split("|")]
            chosen = next((part for part in alternatives if part in packages), None)
            # Debian configuration and init packages are not needed in a private
            # loader tree; they contain no libraries used by this process.
            if chosen and chosen not in {"debconf", "debconf-2.0", "tzdata", "gcc-14-base", "gcc-13-base"}:
                queue.append(chosen)
    (runtime / "packages.json").write_text(json.dumps(selected, indent=2) + "\n", encoding="utf-8")
    if not (libraries / "ld-linux-aarch64.so.1").exists():
        raise RuntimeError("ARM dynamic loader missing")
    # Retain the server, CPU variants, and the complete dependency closure.
    # Other release executables, codecs and libc conversion modules are unused.
    from elftools.elf.elffile import ELFFile
    pending = ["llama-server"] + [p.name for p in libraries.glob("libggml-cpu-*.so")]
    reachable = set()
    while pending:
        filename = pending.pop()
        if filename in reachable:
            continue
        reachable.add(filename)
        with (libraries / filename).open("rb") as f:
            dynamic = ELFFile(f).get_section_by_name(".dynamic")
            if dynamic:
                pending.extend(t.needed for t in dynamic.iter_tags() if t.entry.d_tag == "DT_NEEDED")
    with tarfile.open(ROOT / "arm64-runtime.tar.gz", "w:gz") as tar:
        for p in sorted(runtime.rglob("*")):
            if p.is_file() and (p.parent != libraries or p.name in reachable):
                info = tar.gettarinfo(str(p), str(p.relative_to(ROOT)).replace("\\", "/"))
                info.mode = 0o755 if p.name == "llama-server" or ".so" in p.name else 0o644
                with p.open("rb") as f:
                    tar.addfile(info, f)
    print("Prepared private ARM64 runtime:", (ROOT / "arm64-runtime.tar.gz").stat().st_size, "bytes", flush=True)


if __name__ == "__main__":
    main()
