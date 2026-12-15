#!/usr/bin/env python3
"""RPS inference for Debian 12 ARM64 and the manual's OV5647 RAW16 capture path."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vendor"))
MODEL_SHA256 = "cb82776a4f8fdadb9b40bfbac5e90e62756dde1d19a065bd60dae0da29b8dee7"
LABELS = ("scissors", "rock", "paper")
LABELS_KO = ("가위", "바위", "보")


def raw16_to_rgb(data, width, height, stride=None, black=16, white=1023, gamma=2.2):
    """BGGR RAW10 in little-endian 16-bit DMA words, not packed CSI RAW10.

    Average each 2x2 Bayer cell into one RGB pixel, matching upstream's live view.
    Capture files can include extra allocation bytes; use only the declared image.
    """
    stride = width * 2 if stride is None else stride
    if width < 2 or height < 2 or width % 2 or height % 2:
        raise ValueError("RAW dimensions must be positive even numbers")
    if stride < width * 2 or stride % 2:
        raise ValueError("RAW stride must be even and at least width * 2")
    if not 0 <= black < white <= 1023 or gamma <= 0:
        raise ValueError("Invalid black/white levels or gamma")
    if len(data) < height * stride:
        raise ValueError(f"Short RAW frame: {len(data)} < {height * stride} bytes")
    if bytes(data[:min(4096, height * stride)]) == b"\x5a" * min(4096, height * stride):
        raise ValueError("DMA marker is intact: the capture buffer contains no sensor image")
    bayer = np.frombuffer(data, dtype="<u2", count=height * stride // 2)
    bayer = (bayer.reshape(height, stride // 2)[:, :width] & 0x3ff).astype(np.float32)
    rgb = np.stack((bayer[1::2, 1::2],
                    (bayer[0::2, 1::2] + bayer[1::2, 0::2]) / 2,
                    bayer[0::2, 0::2]), axis=-1)
    rgb = np.clip((rgb - black) / (white - black), 0, 1)
    return np.rint(rgb ** (1 / gamma) * 255).astype(np.uint8)


def capture(tool, width, height, destination):
    """Use the BSP-specific leader + VC0 helper; do not assume generic V4L2 works."""
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Camera capture requires the E850 Debian board")
    if not Path("/dev/video102").exists() or not Path("/dev/video214").exists():
        raise RuntimeError("Missing manual's video nodes: first verify fimc-is and OV5647 modules")
    command = [sys.executable, str(tool), "-W", str(width), "-H", str(height),
               "-n", "1", "-o", str(destination)]
    process = subprocess.Popen(command, stdout=sys.stderr, stderr=sys.stderr)
    try:
        status = process.wait(timeout=90)
    except subprocess.TimeoutExpired:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise RuntimeError("Camera helper timed out; save kernel logs before retrying")
    if status:
        raise RuntimeError(f"Camera helper failed with exit status {status}")
    return Path(str(destination) + "_0.raw").read_bytes()


def predict(rgb, model, threads):
    if hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError("Model SHA-256 does not match the supplied training model")
    from tflite_runtime.interpreter import Interpreter
    interpreter = Interpreter(model_path=str(model), num_threads=threads)
    interpreter.allocate_tensors()
    input_info = interpreter.get_input_details()[0]
    output_info = interpreter.get_output_details()[0]
    if tuple(input_info["shape"]) != (1, 64, 64, 3) or input_info["dtype"] != np.float32:
        raise ValueError("Expected float32 [1,64,64,3] model input")
    # The model contains /255 and ImageNet normalization. Feed RGB 0..255 exactly once.
    resized = np.asarray(Image.fromarray(rgb).resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32)
    interpreter.set_tensor(input_info["index"], resized[None])
    start = time.perf_counter()
    interpreter.invoke()
    elapsed = (time.perf_counter() - start) * 1000
    scores = interpreter.get_tensor(output_info["index"])[0]
    if scores.shape != (3,) or not np.isfinite(scores).all():
        raise ValueError("Invalid model output")
    best = int(scores.argmax())
    return {"label": LABELS[best], "label_ko": LABELS_KO[best],
            "scores": {name: float(score) for name, score in zip(LABELS, scores)},
            "inference_ms": elapsed, "threads": threads,
            "model_sha256": MODEL_SHA256}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--image", type=Path)
    source.add_argument("--raw", type=Path)
    source.add_argument("--capture", action="store_true")
    source.add_argument("--self-test", action="store_true")
    ap.add_argument("--model", type=Path, default=HERE / "RPS_PreTrained_DenseNet.tflite")
    ap.add_argument("--capture-tool", type=Path, default=Path("/usr/local/bin/ov5647-cap.py"))
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--stride", type=int)
    ap.add_argument("--black", type=float, default=16)
    ap.add_argument("--white", type=float, default=1023)
    ap.add_argument("--gamma", type=float, default=2.2)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--save-rgb", type=Path)
    a = ap.parse_args()
    if a.threads < 1:
        ap.error("--threads must be positive")
    try:
        if a.self_test:
            rgb = np.full((64, 64, 3), 128, dtype=np.uint8)
        elif a.image:
            with Image.open(a.image) as picture:
                from PIL import ImageOps
                rgb = np.asarray(ImageOps.exif_transpose(picture).convert("RGB"))
        else:
            if a.capture:
                with tempfile.TemporaryDirectory(prefix="e850-rps-") as directory:
                    data = capture(a.capture_tool, a.width, a.height, Path(directory) / "frame")
            else:
                data = a.raw.read_bytes()
            rgb = raw16_to_rgb(data, a.width, a.height, a.stride, a.black, a.white, a.gamma)
        if a.save_rgb:
            Image.fromarray(rgb).save(a.save_rgb)
        result = predict(rgb, a.model, a.threads)
        result["synthetic_input"] = a.self_test
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as failure:
        print(f"{type(failure).__name__}: {failure}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
