"""Verified serial upload; invoked inline while the Linux shell is idle."""
import hashlib
import os
from pathlib import Path
import select
import sys
import tempfile
import termios
import tty

name, length, expected, token = sys.argv[1:]
if name not in {"agent.py", "install.sh", "arm64-runtime.tar.gz", "Qwen3.5-2B-Q4_K_M.gguf", "Qwen3-0.6B-Q4_K_M.gguf",
                "Qwen3-1.7B-Q4_K_M.gguf", "accurate_file_agent.py", "file_operations.py", "file_test_support.py",
                "file_plan_holdout.py", "file_plan_acceptance.py", "file_agent_cli.py"}:
    raise ValueError("Unknown setup file")
length = int(length)
if not 0 < length <= 1400 * 1024 * 1024:
    raise ValueError("Invalid file size")
root = Path.home() / "e850-agent"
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
                if not select.select([0], [], [], 60)[0]:
                    raise TimeoutError("Serial data timeout")
                data = os.read(0, boundary - received)
                if not data:
                    raise EOFError("Serial console closed")
                staged.write(data)
                digest.update(data)
                received += len(data)
            print(f"\n{token} ACK {received}", flush=True)
        if digest.hexdigest() != expected:
            raise ValueError("SHA256 mismatch")
        staged.close()
        path.replace(root / name)
    finally:
        termios.tcsetattr(0, termios.TCSANOW, settings)
        staged.close()
        path.unlink(missing_ok=True)
print(f"\n{token} DONE", flush=True)
