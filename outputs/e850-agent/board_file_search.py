"""Bounded, read-only filename search across the board filesystem."""
from codecs import getincrementaldecoder
from collections import deque
from fnmatch import fnmatchcase
import os
from pathlib import Path
import re
import stat
import time

SKIP_AT_ROOT = {"dev", "proc", "sys", "run"}
PRIORITY = ("root/e850-agent/reports", "tmp", "root", "home", "mnt", "media", "var/log")
NAME = r'''(?P<name>"[^"\n]+"|'[^'\n]+'|`[^`\n]+`|[\w.*?\[\]-]+?)'''
ENDING = r"(?:\s*(?:줘요|줘|주세요))?\s*[.!?]?"
FIND = re.compile(rf"(?:보드(?:\s*전체)?(?:에서)?\s+)?{NAME}(?:을|를)?\s*"
                  r"(?:파일(?:을|를)?\s*)?(?P<verb>찾아\s*서\s*읽어|찾아|어디\s*(?:에\s*)?있어)" + ENDING)
OPEN = re.compile(r"(?P<number>\d{1,2})번(?:을|를)?\s*(?:읽어|열어|보여)" + ENDING)
MAX_TEXT = 16384


def literal(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'`":
        return value[1:-1]
    return value


def search_request(prompt):
    if prompt == "/찾기" or prompt.startswith("/찾기 "):
        raw = prompt.removeprefix("/찾기").strip()
        name = literal(raw)
        return name, False, raw == name
    match = FIND.fullmatch(prompt)
    if match:
        name = literal(match["name"])
        return ("" if name == "파일" else name), match["verb"].endswith("읽어"), name == match["name"]
    return None


def selection_number(prompt):
    match = OPEN.fullmatch(prompt)
    return int(match["number"]) if match else None


class BoardFileSearch:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.matches = []

    def find(self, name, *, pattern=False, contains=False, seconds=3, max_entries=120000, max_results=20):
        self.matches = []
        if not name or len(name) > 255 or any(char in name for char in "/\\\0\r\n"):
            raise ValueError("찾을 파일 이름을 알려 줘. 예: /찾기 todo.txt 또는 /찾기 *.wav")
        deadline = time.monotonic() + seconds
        pending = deque()
        for directory in PRIORITY:
            try:
                path = (self.root / directory).resolve()
                relative = path.relative_to(self.root)
            except (OSError, RuntimeError, ValueError):
                continue
            if relative.parts and relative.parts[0] not in {"dev", "proc", "sys"} and relative.parts != ("run",):
                pending.append(path)
        pending.append(self.root)
        visited = set()
        checked = 0
        while pending:
            if time.monotonic() >= deadline or checked >= max_entries:
                return False
            directory = pending.popleft()
            if directory in visited or not directory.is_dir() or directory.resolve() != directory:
                continue
            visited.add(directory)
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if checked >= max_entries or time.monotonic() >= deadline:
                            return False
                        checked += 1
                        if directory == self.root and entry.name in SKIP_AT_ROOT:
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                pending.append(Path(entry.path))
                                continue
                            if contains:
                                matches_name = name.casefold() in entry.name.casefold()
                            else:
                                matches_name = fnmatchcase(entry.name, name) if pattern else entry.name == name
                            if matches_name and entry.is_file(follow_symlinks=False):
                                self.matches.append(Path(entry.path))
                                if len(self.matches) >= max_results:
                                    return False
                        except OSError:
                            continue
            except OSError:
                continue
        return True

    def selected(self, number):
        if not 1 <= number <= len(self.matches):
            raise ValueError("검색 결과의 파일 번호를 지정해 줘.")
        return self.matches[number - 1]

    def recordings(self):
        folder = (self.root / "var/lib/e850-headset-recorder").resolve()
        if not folder.is_relative_to(self.root) or not folder.is_dir():
            return []
        with os.scandir(folder) as entries:
            return [Path(entry.path) for entry in entries
                    if entry.name.lower().endswith(".wav") and entry.is_file(follow_symlinks=False)]

    def read(self, path):
        if path not in self.matches or path.resolve(strict=True) != path:
            raise ValueError("검색 결과에 있는 실제 파일을 골라 줘.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("일반 파일만 열 수 있어.")
            data = stream.read(MAX_TEXT + 1)
        truncated = len(data) > MAX_TEXT
        sample = data[:MAX_TEXT]
        if b"\0" in sample:
            raise ValueError("텍스트 파일의 내용만 표시할 수 있어.")
        content = getincrementaldecoder("utf-8")().decode(sample, final=not truncated)
        return content, truncated


def printable(value):
    return "".join(char for char in str(value) if char.isprintable())
