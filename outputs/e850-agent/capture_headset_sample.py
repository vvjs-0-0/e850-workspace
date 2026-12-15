"""Capture one short sample from the same ALSA input as the headset service."""

import audioop
import base64
import hashlib
import io
import os
from pathlib import Path
import runpy
import select
import subprocess
import sys
import tempfile
import time
import wave


def capture(token, device):
    with tempfile.TemporaryDirectory(prefix="e850-speaker-") as directory:
        recording = Path(directory) / "capture.wav"
        with subprocess.Popen(
            ["arecord", "-N", "-q", "-D", device, "-t", "wav", "-f", "S16_LE",
             "-r", "48000", "-c", "2", "--period-size=960", "--buffer-size=3840",
             "-d", "8", str(recording)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        ) as process:
            try:
                deadline = time.monotonic() + 2
                while not recording.exists() or recording.stat().st_size <= 44:
                    if process.poll() is not None:
                        raise RuntimeError(process.stderr.read().decode(errors="replace").strip() or "No microphone data")
                    if time.monotonic() > deadline:
                        raise RuntimeError("The microphone did not start capturing")
                    time.sleep(0.025)
                print(f"{token} READY", flush=True)
                _, stderr = process.communicate(timeout=10)
                if process.returncode:
                    raise RuntimeError(stderr.decode(errors="replace").strip())
            finally:
                if process.poll() is None:
                    process.kill()

        with wave.open(str(recording), "rb") as incoming:
            if (incoming.getnchannels(), incoming.getsampwidth(), incoming.getframerate()) != (2, 2, 48000):
                raise ValueError("Unexpected capture format")
            expected = incoming.getnframes()
            if not 1 <= expected <= 8 * 48000:
                raise ValueError("Unexpected capture length")
            pcm = incoming.readframes(expected)
            if len(pcm) != 4 * expected:
                raise ValueError("Incomplete capture")
        mono = audioop.tomono(pcm, 2, 0.5, 0.5)
        samples, _ = audioop.ratecv(mono, 2, 1, 48000, 16000, None)
        output = io.BytesIO()
        with wave.open(output, "wb") as outgoing:
            outgoing.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            outgoing.writeframes(samples)
        return output.getvalue()


def wait_for_ack(terminal, acknowledged):
    deadline = time.monotonic() + 1.5
    while (remaining := deadline - time.monotonic()) > 0:
        if not select.select([terminal], [], [], remaining)[0]:
            return False
        incoming = os.read(terminal, 256)
        if not incoming:
            raise RuntimeError("PC disconnected during microphone transfer")
        if acknowledged in incoming.splitlines():
            return True
    return False


def send_recording(token, data):
    terminal = sys.stdin.fileno()
    for index, offset in enumerate(range(0, len(data), 768)):
        chunk = data[offset:offset + 768]
        encoded = base64.b64encode(chunk).decode("ascii")
        checksum = hashlib.sha256(chunk).hexdigest()
        acknowledged = f"{token} ACK {index}".encode()
        for _ in range(4):
            print(f"\n{token} DATA {index} {checksum} {encoded}", flush=True)
            if wait_for_ack(terminal, acknowledged):
                break
        else:
            raise RuntimeError(f"PC did not acknowledge microphone block {index}")
    print(f"\n{token} DONE {len(data)} {hashlib.sha256(data).hexdigest()}", flush=True)


def main(token):
    try:
        installed = runpy.run_path("/usr/local/bin/e850-headset-recorder")
        data = capture(token, installed["MICROPHONE"])
        send_recording(token, data)
    except (KeyError, OSError, RuntimeError, ValueError, wave.Error, subprocess.TimeoutExpired) as error:
        detail = " ".join(str(error).split())[:300] or "Microphone capture failed"
        print(f"{token} ERROR {detail}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
