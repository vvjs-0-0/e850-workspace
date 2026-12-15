"""Prepare a pinned, host-only specialist comparison. No board changes."""
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "tool-compare"
REPO = "distil-labs/distil-qwen3-0.6b-SHELLper"
REVISION = "57190e49f54873628900fab5f60a7cb2251c6fa0"
FP16_SHA = "bc8345c552063ded03eb167891fd14745307bd13649ee5c3109c2e2c3bfe1c46"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def download(name, expected=None):
    path = ASSETS / name
    if path.is_file() and (expected is None or digest(path) == expected):
        return path
    request = urllib.request.Request(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}",
                                     headers={"User-Agent": "e850-tool-compare/1"})
    staged = path.with_suffix(path.suffix + ".part")
    with urllib.request.urlopen(request, timeout=120) as response, staged.open("wb") as target:
        size, checkpoint = 0, 0
        while block := response.read(8 * 1024 * 1024):
            target.write(block)
            size += len(block)
            if size >= checkpoint:
                print(f"{name}: {size // 1048576} MiB", flush=True)
                checkpoint = size + 128 * 1048576
    if expected and digest(staged) != expected:
        raise RuntimeError("Downloaded model checksum mismatch")
    staged.replace(path)
    return path


def main():
    ASSETS.mkdir(exist_ok=True)
    for name in ("README.md", "chat_template.jinja", "tokenizer_config.json", "Modelfile"):
        download(name)
    source = download("model_fp16.gguf", FP16_SHA)
    quantized = ASSETS / "SHELLper-Q4_K_M.gguf"
    quantizer = ROOT / "windows-runtime/llama-quantize.exe"
    manifest_path = ASSETS / "assets.json"
    previous = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    if (not quantized.is_file() or previous.get("quantized_sha256") != digest(quantized)
            or previous.get("quantizer_sha256") != digest(quantizer)):
        with (ASSETS / "quantize.log").open("w", encoding="utf-8") as log:
            subprocess.run([str(quantizer), str(source), str(quantized), "Q4_K_M", "4"],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    manifest = {"repo": REPO, "revision": REVISION, "source_sha256": FP16_SHA,
                "quantization": "Q4_K_M", "quantized_sha256": digest(quantized),
                "quantizer_sha256": digest(quantizer), "quantized_bytes": quantized.stat().st_size,
                "template_sha256": digest(ASSETS / "chat_template.jinja"),
                "host_only": True}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2), flush=True)


if __name__ == "__main__":
    main()
