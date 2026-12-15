"""Look up Bash built-in help and installed manual text without running the subject command."""

import base64
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys


ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "MANPAGER": "cat", "MANWIDTH": "96"}
MANUALS = Path("/usr/share/man")
COREUTILS_FILES = Path("/var/lib/dpkg/info/coreutils.list")


def text_from_command(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", env=ENV, timeout=1.5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def manuals(name):
    builtin = text_from_command(["/bin/bash", "--noprofile", "--norc", "-c", 'builtin help "$1"', "help", name])
    if builtin.strip():
        return "Bash help", builtin
    rendered = text_from_command(["/usr/bin/man", "--", name])
    if rendered.strip():
        return "man " + name, rendered
    pages = (page for section in (1, 8, 6) for page in sorted((MANUALS / f"man{section}").glob(f"{name}.{section}*")))
    for page in pages:
        try:
            opener = gzip.open if page.suffix == ".gz" else open
            with opener(page, "rt", errors="replace") as stream:
                text = stream.read(2_000_000)
        except OSError:
            continue
        if text.strip() and not text.lstrip().startswith(".so "):
            return str(page), text
    try:
        package_files = set(COREUTILS_FILES.read_text().splitlines())
    except OSError:
        package_files = set()
    for executable in (f"/usr/bin/{name}", f"/bin/{name}"):
        if executable in package_files:
            help_text = text_from_command([executable, "--help"])
            if help_text.strip():
                return name + " --help (coreutils)", help_text
    return "", ""


def excerpt(text, subject):
    text = re.sub(r".\x08", "", text)
    text = re.sub(r"\\f(?:\[[^\]]*\]|.)", "", text).replace(r"\-", "-")
    lines = [line.strip()[:220] for line in text.splitlines() if line.strip()]
    flags = re.findall(r"(?<![\w./-])--?[A-Za-z][A-Za-z0-9-]*", subject)
    selected = list(range(min(5, len(lines))))
    if not flags:
        starts = (i for i, line in enumerate(lines) if re.match(r"^--?[A-Za-z][A-Za-z0-9-]*(?:[\s=,]|$)", line))
        for position in list(starts)[:8]:
            selected.extend(range(position, min(position + 2, len(lines))))
    for flag in dict.fromkeys(flags):
        forms = [flag]
        if re.fullmatch(r"-[a-z]{2,5}", flag):
            forms += ["-" + char for char in flag[1:]]
        elif re.fullmatch(r"-[A-Z]\d+", flag):
            forms.append(flag[:2])
        for form in forms:
            pattern = re.compile(r"(?<![\w-])" + re.escape(form) + r"(?![\w-])")
            positions = [i for i, line in enumerate(lines) if pattern.search(line)]
            for position in positions[:2]:
                selected.extend(range(position, min(position + 3, len(lines))))
    return "\n".join(lines[i] for i in dict.fromkeys(selected))[:1900]


def main():
    query = json.loads(gzip.decompress(base64.b64decode(sys.argv[1])))
    references = []
    for name in dict.fromkeys(query["programs"][:4]):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,63}", name):
            continue
        source, text = manuals(name)
        if source:
            references.append({"program": name, "source": source, "excerpt": excerpt(text, query["subject"])})
    payload = json.dumps({"references": references}, ensure_ascii=False).encode()
    print(base64.b64encode(gzip.compress(payload)).decode("ascii"))


if __name__ == "__main__":
    main()
