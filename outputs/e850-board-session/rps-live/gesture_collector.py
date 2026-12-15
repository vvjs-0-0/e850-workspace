"""Capture labeled model inputs from one continuous camera session."""

import json
import math
from pathlib import Path
import tempfile
import zipfile

from live_classifier import LiveOverlay, model_image


class GestureCollector(LiveOverlay):
    labels = ("rock", "paper", "scissors")
    poses = ("ROCK (fist)", "PAPER (open hand)", "SCISSORS (two fingers)")
    samples_per_label = 12
    sample_interval = 0.5
    prepare_seconds = 5

    def __init__(self, split, rotate180=False):
        super().__init__(rotate180)
        self.split = split
        root = Path.home() / "e850-rps-data"
        root.mkdir(exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix=f"{split}-", dir=root))
        for label in self.labels:
            (self.folder / label).mkdir()
        self.label_index = 0
        self.count = 0
        self.ready_at = None
        self.next_sample = None
        self.done = False

    def process_frame(self, pixels, now):
        if self.ready_at is None:
            self.ready_at = now + self.prepare_seconds + 2
            self.next_sample = self.ready_at
            print(f"Get ready: {self.poses[self.label_index]} in {self.prepare_seconds + 2}s", flush=True)
        label = self.labels[self.label_index]
        pose = self.poses[self.label_index]
        if now < self.ready_at:
            self.set_banner(f"Get ready: {pose} in {math.ceil(self.ready_at - now)}s")
            return
        if now < self.next_sample:
            return

        # Capture before adding the banner, using exactly the live model's RGB resize.
        image = model_image(pixels)
        image.save(self.folder / label / f"{self.count + 1:03d}.png")
        self.count += 1
        self.next_sample = now + self.sample_interval
        self.set_banner(f"Hold {pose}  {self.count}/{self.samples_per_label}")
        if self.count < self.samples_per_label:
            return

        print(f"Saved {self.count} images: {label}", flush=True)
        self.label_index += 1
        if self.label_index == len(self.labels):
            self.done = True
            self.set_banner("Done. Dataset saved.")
            return

        self.count = 0
        self.ready_at = now + self.prepare_seconds
        self.next_sample = self.ready_at
        next_pose = self.poses[self.label_index]
        self.set_banner(f"Get ready: {next_pose} in {self.prepare_seconds}s")
        print(f"Get ready: {next_pose} in {self.prepare_seconds}s", flush=True)

    def finish(self):
        metadata = {
            "split": self.split,
            "session": self.folder.name,
            "samples_per_label": self.samples_per_label,
            "labels": self.labels,
            "image": "64x64 RGB uint8 PNG",
            "preprocessing": "live Bayer to RGB, auto gain and white balance, bilinear resize",
            "rotate180": self.rotate180,
        }
        (self.folder / "session.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        archive = self.folder.with_suffix(".zip")
        staged = archive.with_suffix(".zip.part")
        with zipfile.ZipFile(staged, "w") as output:
            for path in sorted(self.folder.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(self.folder))
        staged.replace(archive)
        print(f"DATASET_READY {archive}", flush=True)
