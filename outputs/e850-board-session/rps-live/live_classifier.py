"""Classify the same colour-corrected pixels that are shown on HDMI."""

import hashlib
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def model_image(pixels):
    """Convert the displayed XRGB8888 pixels to the model's 64x64 RGB image."""
    rgb = np.stack((pixels >> 16, pixels >> 8, pixels), axis=-1).astype(np.uint8)
    return Image.fromarray(rgb).resize((64, 64), Image.Resampling.BILINEAR)


class LiveOverlay:
    def __init__(self, rotate180):
        self.rotate180 = rotate180
        self.font = ImageFont.load_default()
        self.banner_text = None
        self.set_banner("Warming up camera...")

    def set_banner(self, text):
        if text == self.banner_text:
            return
        _, _, right, _ = self.font.getbbox(text)
        banner = Image.new("L", (right + 8, 16))
        ImageDraw.Draw(banner).text((4, 3), text, font=self.font, fill=255)
        shade = np.asarray(banner, dtype=np.uint32)
        self.banner = np.uint32(0xff000000) | (shade * 0x010101)
        self.banner_text = text

    def annotate(self, pixels):
        if self.rotate180:
            pixels = pixels[::-1, ::-1]
        self.process_frame(pixels, time.monotonic())
        height = min(self.banner.shape[0], pixels.shape[0])
        width = min(self.banner.shape[1], pixels.shape[1])
        pixels[:height, :width] = self.banner[:height, :width]
        return pixels


class LiveClassifier(LiveOverlay):
    def __init__(self, rotate180=False):
        super().__init__(rotate180)
        model_dir = Path("/opt/e850-rps")
        sys.path.insert(0, str(model_dir))
        from rps import LABELS, MODEL_SHA256
        from tflite_runtime.interpreter import Interpreter

        model = model_dir / "RPS_PreTrained_DenseNet.tflite"
        if hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_SHA256:
            raise ValueError("RPS model SHA-256 mismatch")

        self.interpreter = Interpreter(model_path=str(model), num_threads=2)
        self.interpreter.allocate_tensors()
        input_info = self.interpreter.get_input_details()[0]
        if tuple(input_info["shape"]) != (1, 64, 64, 3) or input_info["dtype"] != np.float32:
            raise ValueError("Expected float32 [1,64,64,3] model input")
        self.input_index = input_info["index"]
        self.output_index = self.interpreter.get_output_details()[0]["index"]
        self.labels = LABELS
        self.next_inference = None
        self.next_log = 0.0

    def process_frame(self, pixels, now):
        if self.next_inference is None:
            self.next_inference = now + 2.0
        if now >= self.next_inference:
            # The model already divides by 255.
            tensor = np.asarray(model_image(pixels), dtype=np.float32)[None]
            self.interpreter.set_tensor(self.input_index, tensor)
            self.interpreter.invoke()
            scores = self.interpreter.get_tensor(self.output_index)[0]
            if scores.shape != (3,) or not np.isfinite(scores).all():
                raise ValueError("Invalid RPS model output")
            best = int(scores.argmax())
            self.set_banner("  ".join(
                f"{'*' if i == best else ''}{name} {score:.0%}"
                for i, (name, score) in enumerate(zip(self.labels, scores))
            ))
            if now >= self.next_log:
                print("RPS", " ".join(
                    f"{name}={score:.3f}" for name, score in zip(self.labels, scores)
                ), flush=True)
                self.next_log = now + 1.0
            self.next_inference = now + 0.25

