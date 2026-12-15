"""Check ARM64 ELF dependencies and symbol-version closure on the host."""
import json
import io
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "hostdeps"))
from elftools.elf.elffile import ELFFile


def main():
    exports = {}
    needed = {}
    versions = {}
    archive = tarfile.open(ROOT / "arm64-runtime.tar.gz")
    for member in archive.getmembers():
        if not member.isfile() or not member.name.startswith("arm64-runtime/lib/"):
            continue
        path = Path(member.name)
        with io.BytesIO(archive.extractfile(member).read()) as f:
            if f.read(4) != b"\x7fELF":
                continue
            f.seek(0)
            elf = ELFFile(f)
            if elf.header["e_machine"] != "EM_AARCH64":
                raise RuntimeError("Unexpected architecture: " + path.name)
            dynamic = elf.get_section_by_name(".dynamic")
            needed[path.name] = [t.needed for t in dynamic.iter_tags() if t.entry.d_tag == "DT_NEEDED"] if dynamic else []
            definitions = elf.get_section_by_name(".gnu.version_d")
            exports[path.name] = {a.name for _, auxiliaries in definitions.iter_versions() for a in auxiliaries} if definitions else set()
            imports = elf.get_section_by_name(".gnu.version_r")
            versions[path.name] = {entry.name: {a.name for a in auxiliary} for entry, auxiliary in imports.iter_versions()} if imports else {}
    problems = []
    for name, dependencies in needed.items():
        for dependency in dependencies:
            if dependency not in exports:
                problems.append(f"{name} needs missing {dependency}")
        for library, required in versions[name].items():
            missing = required - exports.get(library, set())
            if missing:
                problems.append(f"{name} needs {library}: {sorted(missing)}")
    result = {"arm64_elf_files": len(needed), "dependency_errors": problems,
              "server_dependencies": needed.get("llama-server", [])}
    (ROOT / "runtime-validation.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
