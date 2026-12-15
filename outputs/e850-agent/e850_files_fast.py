#!/usr/bin/env python3
"""Local Korean file commands with literal paths and the existing file executor."""
import argparse
import contextlib
import json
from pathlib import Path
import re
import sys
import time

installed_modules = Path.home() / "e850-agent"
if installed_modules.is_dir():
    sys.path.append(str(installed_modules))

from accurate_file_agent import FilePlanAgent
from file_agent_cli import format_result

HELP = '''파일 이름과 작업을 이렇게 지정해 줘.
  todo.txt 파일을 찾아서 읽어 줘
  note.txt를 "지난 회의.txt"로 복사해 줘
  note.txt를 renamed.txt로 이름 바꿔 줘
  note.txt에 "확인 완료"를 추가해 줘
  new.txt에 "첫 줄"을 새로 저장해 줘
  archive 폴더 만들어 줘
  archive 폴더 목록 보여 줘
  현재 폴더 목록 보여 줘
  /quit 종료'''

# Full sentence matching avoids picking a verb out of negations or multi-action
# requests. Quotes delimit literal names with spaces and exact write content.
PATH = r'''(?:"[^"\n]+"|'[^'\n]+'|`[^`\n]+`|[\w./-]+?)'''
CONTENT = r'''(?:"[^"\n]+"|'[^'\n]+'|`[^`\n]+`)'''


def target(name, pattern=PATH):
    return f"(?P<{name}>{pattern})"


FILE = target("path")
# Unquoted paths with particles need an explicit ending boundary to prevent
# greedy matching from keeping the particle as part of the file name.
PARTICLE = r"(?:\s*(?:을|를)\s*|\s+)"
TO = r"\s*(?:으로|로)\s*"
READ = r"(?:읽어|보여\s*줘|출력해|찾아\s*줘|찾아\s*(?:서\s*)?읽어)"
FORMS = (
    ("read_file", rf"{FILE}{PARTICLE}(?:파일(?:을|를)?\s+)?{READ}"),
    ("read_file", rf"{FILE}(?:\s+파일)?(?:의)?\s+내용(?:을)?\s+{READ}"),
    ("read_file", rf"{FILE}\s+{READ}"),
    ("copy_file", rf"{target('source')}{PARTICLE}{target('destination')}{TO}복사해"),
    ("move_file", rf"{target('source')}{PARTICLE}{target('destination')}{TO}(?:이름(?:을)?\s*바꿔|이름\s*변경해|이동해)"),
    ("append_file", rf"{FILE}\s*에\s*{target('content', CONTENT)}(?:을|를)?\s*(?:추가해|덧붙여)"),
    ("write_file", rf"{FILE}\s*에\s*{target('content', CONTENT)}(?:을|를)?\s*새로\s*(?:저장해|써)"),
    ("create_directory", rf"{FILE}\s+폴더(?:를)?\s*만들어"),
    ("list_directory", r"(?:현재|작업)\s+폴더(?:의)?\s+목록(?:을)?\s*(?:보여|알려)"),
    ("list_directory", rf"{FILE}\s+폴더(?:의)?\s+목록(?:을)?\s*(?:보여|알려)"),
)
ENDING = r"(?:\s*(?:주세요|줘요|줘))?\s*[.!?]?"
PATTERNS = tuple((name, re.compile(form + ENDING)) for name, form in FORMS)


def parse(prompt):
    for name, pattern in PATTERNS:
        match = pattern.fullmatch(prompt)
        if match is None:
            continue
        args = {key: value[1:-1] if value[0] in "\"'`" else value
                for key, value in match.groupdict().items()}
        if name == "list_directory":
            args.setdefault("path", ".")
        if any(not value or any(char in value for char in "\0\r\n*?[]")
               for key, value in args.items() if key != "content"):
            return None
        return name, args
    return None


def run(root, prompt):
    parsed = parse(prompt)
    if parsed is None:
        return {"ok": False, "question": "한 번에 한 가지 파일 작업을 지정해 줘. 사용법은 /도움말이야.", "events": []}
    name, args = parsed

    def local_transport(_endpoint, _payload):
        # The production planner accepts this response and runs its normal
        # argument validation, filesystem preflight and readback. No HTTP.
        return {"tool_calls": [{"function": {"name": name, "arguments": args}}]}

    agent = FilePlanAgent(root, "", transport=local_transport)
    if name == "append_file":
        path = args["path"]
        try:
            reads, _, _ = agent.compile({"steps": [{"op": "read", "path": path, "value": ""}]}, path)
            if agent.tools.path(reads[0][1]["path"]) != agent.tools.path(path):
                raise ValueError("추가할 파일의 하위 폴더까지 경로를 지정해 줘.")
        except (OSError, ValueError) as error:
            return {"ok": False, "question": str(error), "events": []}
    return agent.run(prompt)


def main():
    parser = argparse.ArgumentParser(description="E850 즉시 응답 파일 도우미")
    parser.add_argument("--workdir", type=Path, default=Path.cwd())
    parser.add_argument("--ask", help="요청 하나를 처리하고 종료")
    args = parser.parse_args()
    if not args.workdir.is_dir():
        parser.error("작업 폴더가 없어.")
    root = args.workdir.resolve()

    def turn(prompt):
        started = time.monotonic()
        if prompt == "/도움말":
            print(HELP)
            return True
        try:
            result = run(root, prompt)
        except (OSError, ValueError) as error:
            result = {"ok": False, "question": str(error), "events": []}
        print(format_result(result))
        print(f"[처리 {time.monotonic() - started:.3f}초]", flush=True)
        return result["ok"]

    if args.ask is not None:
        return 0 if turn(args.ask.strip()) else 1
    print(f"E850 빠른 파일 모드 | {root} | /도움말 | /quit")
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        while True:
            prompt = input("요청> ").strip()
            if prompt == "/quit":
                break
            if prompt:
                turn(prompt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
