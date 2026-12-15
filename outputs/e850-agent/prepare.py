"""Download pinned inputs; no board or system configuration changes."""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
MODEL = "Qwen3-0.6B-Q4_K_M.gguf"
REVISION = "aa16847d7c49c1094d076dc8e1cdd2413b485a98"
MODEL_REVISION = "50968a4468ef4233ed78cd7c3de230dd1d61a56b"
MODEL_SHA = "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a"
ACCURATE_MODEL = "Qwen3-1.7B-Q4_K_M.gguf"
ACCURATE_REVISION = "d7f544eead698dbd1f15126ef60b45a1e1933222"
ACCURATE_SHA = "b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, name, expected=None):
    path = ROOT / name
    if path.is_file() and (expected is None or digest(path) == expected):
        return path
    staged = path.with_suffix(path.suffix + ".part")
    print("Downloading", name, flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "e850-agent-setup/1"})
    with urllib.request.urlopen(request, timeout=90) as response, staged.open("wb") as f:
        total = int(response.headers.get("Content-Length", "0"))
        done = 0
        checkpoint = 0
        while chunk := response.read(1024 * 1024):
            f.write(chunk)
            done += len(chunk)
            if done >= checkpoint:
                print(f"  {done // 1048576} MiB / {total // 1048576} MiB", flush=True)
                checkpoint = done + 128 * 1048576
    actual = digest(staged)
    if expected and actual != expected:
        raise RuntimeError(f"SHA256 mismatch: {name}: {actual}")
    staged.replace(path)
    return path


def main(accurate=False):
    if accurate:
        download(f"https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/resolve/{ACCURATE_REVISION}/{ACCURATE_MODEL}",
                 ACCURATE_MODEL, ACCURATE_SHA)
    download(
        f"https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/{MODEL_REVISION}/{MODEL}",
        MODEL, MODEL_SHA,
    )
    download(f"https://codeload.github.com/ggml-org/llama.cpp/tar.gz/{REVISION}",
             "llama-source.tar.gz")
    runtime = download(
        "https://github.com/ggml-org/llama.cpp/releases/download/b13085/llama-b13085-bin-win-cpu-x64.zip",
        "llama-windows.zip",
        "7b403dc0ce54b04bb01b2c2ee6f5cdd7fbe43bc936de10f794716e16ad59576f",
    )
    if not (ROOT / "windows-runtime/llama-server.exe").is_file():
        with zipfile.ZipFile(runtime) as z:
            z.extractall(ROOT / "windows-runtime")
    names = [MODEL, "arm64-runtime.tar.gz", "agent.py", "install.sh", "receive.py"]
    names += ["accurate_file_agent.py", "file_operations.py", "file_test_support.py",
              "file_plan_holdout.py", "file_plan_acceptance.py", "file_agent_cli.py"]
    if (ROOT / ACCURATE_MODEL).is_file():
        if digest(ROOT / ACCURATE_MODEL) != ACCURATE_SHA:
            raise RuntimeError("Accurate model checksum mismatch")
        names.append(ACCURATE_MODEL)
    if (ROOT / "Qwen3.5-2B-Q4_K_M.gguf").is_file():
        names.append("Qwen3.5-2B-Q4_K_M.gguf")
    manifest = {name: {"sha256": digest(ROOT / name), "size": (ROOT / name).stat().st_size}
                for name in names}
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Prepared and verified.", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--accurate", action="store_true")
    main(parser.parse_args().accurate)
