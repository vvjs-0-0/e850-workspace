"""Receive one verified file over the board's USB serial console."""
import hashlib
import os
from pathlib import Path
import select
import sys
import tempfile
import termios
import tty


name, length, expected, token = sys.argv[1:]
if name not in (
    "whisper-bin-ubuntu-arm64.tar.gz",
    "ggml-tiny-q5_1.bin",
    "ggml-base-q5_1.bin",
    "libgomp1-arm64.deb",
    "sherpa-onnx-v2.0.1-linux-aarch64-shared-cpu.tar.gz",
    "zipformer-encoder.int8.onnx",
    "zipformer-decoder.onnx",
    "zipformer-joiner.int8.onnx",
    "zipformer-tokens.txt",
    "sensevoice-model.int8.onnx",
    "sensevoice-tokens.txt",
    "sample.wav",
):
    raise ValueError("Unexpected destination")
length = int(length)
limits = {"zipformer-encoder.int8.onnx": 128, "sensevoice-model.int8.onnx": 256}
limit = limits.get(name, 64)
if not 0 < length <= limit * 1024 * 1024:
    raise ValueError("Unexpected file length")

root = Path.home() / "e850-stt"
root.mkdir(exist_ok=True)
settings = termios.tcgetattr(0)
digest = hashlib.sha256()
received = 0

with tempfile.NamedTemporaryFile(dir=root, delete=False) as staged:
    path = Path(staged.name)
    try:
        tty.setraw(0, termios.TCSANOW)
        print(f"\n{token} READY", flush=True)
        while received < length:
            boundary = min(received + 65536, length)
            while received < boundary:
                if not select.select([0], [], [], 25)[0]:
                    raise TimeoutError("No serial data received")
                data = os.read(0, boundary - received)
                if not data:
                    raise EOFError("Serial input closed")
                staged.write(data)
                digest.update(data)
                received += len(data)
            print(f"\n{token} ACK {received}", flush=True)
        if digest.hexdigest() != expected:
            raise ValueError("SHA-256 mismatch")
        staged.close()
        path.replace(root / name)
    except Exception as error:
        print(f"\n{token} ERROR {error}", flush=True)
        raise
    finally:
        try:
            termios.tcsetattr(0, termios.TCSANOW, settings)
        finally:
            staged.close()
            path.unlink(missing_ok=True)
print(f"\n{token} DONE", flush=True)
