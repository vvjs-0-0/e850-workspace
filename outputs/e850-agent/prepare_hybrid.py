"""Build the paste-in installer for the existing E850 Python installation."""
import base64
import hashlib
import io
from pathlib import Path
import textwrap
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent


def main():
    buffer = io.BytesIO(b"#!/usr/bin/env python3\n")
    buffer.seek(0, io.SEEK_END)
    with ZipFile(buffer, "a", ZIP_DEFLATED) as app:
        app.write(ROOT / "e850_files_hybrid.py", "__main__.py")
        app.write(ROOT / "e850_files_fast.py", "e850_files_fast.py")
        app.write(ROOT / "hybrid_benchmark.py", "hybrid_benchmark.py")
        app.write(ROOT / "board_file_search.py", "board_file_search.py")
        app.write(ROOT / "semantic_tools.py", "semantic_tools.py")
        app.write(ROOT / "full_benchmark.py", "full_benchmark.py")
    payload = buffer.getvalue()
    encoded = "\n".join(textwrap.wrap(base64.b64encode(payload).decode("ascii"), 76))
    sha = hashlib.sha256(payload).hexdigest()
    script = f'''python3 - <<'E850HYBRID'
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

data = base64.b64decode("""
{encoded}
""")
if hashlib.sha256(data).hexdigest() != {sha!r}:
    raise SystemExit("Incomplete paste")
target = Path("/usr/local/bin/e850-files-hybrid")
staged = None
try:
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".e850-hybrid-", delete=False) as stream:
        staged = Path(stream.name)
        stream.write(data)
    with tempfile.TemporaryDirectory(prefix="e850-hybrid-check-") as folder:
        root = Path(folder)
        (root / "e850-check.txt").write_bytes(b"E850_HYBRID_READ_OK\\n")
        prompt = "e850-check.txt \\ud30c\\uc77c\\uc744 \\uc77d\\uc5b4 \\uc918"
        result = subprocess.run([sys.executable, str(staged), "--workdir", folder, "--ask", prompt],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        if result.returncode != 0 or "E850_HYBRID_READ_OK" not in result.stdout:
            print(result.stdout + result.stderr, end="")
            raise SystemExit("Check failed. The existing e850-files-fast installation is required.")
        print(result.stdout, end="")
    staged.chmod(0o755)
    os.replace(staged, target)
finally:
    if staged is not None:
        staged.unlink(missing_ok=True)
print("READY: e850-files-hybrid")
E850HYBRID
'''
    (ROOT / "Install-E850FilesHybrid.txt").write_bytes(script.encode("ascii"))


if __name__ == "__main__":
    main()
