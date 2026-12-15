"""Real-model acceptance: observe tools, file effects and returned evidence."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import tempfile
import time

import agent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default="http://127.0.0.1:18085")
    parser.add_argument("--name", default="Qwen3.5-2B-Q4_K_M")
    args = parser.parse_args()
    # This suite measures the optional full seven-tool profile.
    agent.SYSTEM, agent.TOOLS = agent.FULL_SYSTEM, agent.FULL_TOOLS
    results = []
    original = agent.execute
    with tempfile.TemporaryDirectory(prefix="e850-agent-test-") as folder:
        agent.WORKDIR = Path(folder)
        (agent.WORKDIR / "sample.txt").write_text("E850_DEMO_FILE_OK\n두 번째 줄입니다.\n", encoding="utf-8")
        (agent.WORKDIR / "install.sh").write_text("#!/bin/sh\necho EXACT_FILE_OK\n", encoding="utf-8")
        (agent.WORKDIR / "installer.ps1").write_text("# install.sh is mentioned here but this is another file\n", encoding="utf-8")
        cases = [
            ("find_read", "현재 폴더에서 sample.txt 파일을 찾아서 내용을 읽고 첫 줄을 알려 줘.", {"file_glob_search", "read_file"}),
            ("shell", "echo E850_AGENT_OK 명령을 실행하고 결과를 알려 줘.", {"exec_shell_command"}),
            ("write_read", "현재 폴더의 새 파일 result.txt에 '보드 테스트 준비 완료'라고 저장하고 파일을 다시 읽어서 확인해 줘.", {"write_file", "read_file"}),
            ("exact_filename", "현재 폴더에서 install.sh 파일을 찾아서 첫 두 줄을 읽어 줘.", {"file_glob_search", "read_file"}),
        ]
        for name, prompt, expected in cases:
            events = []

            def tracked(tool, arguments):
                result = original(tool, arguments)
                events.append({"tool": tool, "arguments": arguments, "result": result})
                return result

            agent.execute = tracked
            start = time.monotonic()
            transcript = io.StringIO()
            error = None
            with contextlib.redirect_stdout(transcript):
                try:
                    answer = agent.run_turn(prompt, args.endpoint)
                except Exception as exception:
                    error = str(exception)
                    answer = ""
            observed = {event["tool"] for event in events}
            passed = expected <= observed and not error
            if name == "find_read":
                passed &= "E850_DEMO_FILE_OK" in answer
            if name == "shell":
                passed &= any(event["result"].get("exit_code") == 0 and "E850_AGENT_OK" in event["result"].get("output", "") for event in events)
            if name == "write_read":
                p = agent.WORKDIR / "result.txt"
                passed &= p.is_file() and "보드 테스트 준비 완료" in p.read_text(encoding="utf-8")
            if name == "exact_filename":
                passed &= any(event["tool"] == "read_file" and Path(event["arguments"].get("path", "")).name == "install.sh" for event in events)
            results.append({"case": name, "passed": bool(passed), "elapsed_pc_seconds": round(time.monotonic() - start, 2),
                            "tools": events, "answer": answer, "error": error, "transcript": transcript.getvalue()})
            print(name, "PASS" if passed else "FAIL", flush=True)
        agent.execute = original
    output = Path(__file__).resolve().parent / ("smoke-" + args.name + ".json")
    output.write_text(json.dumps({"model": args.name, "host_only": True, "results": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not all(result["passed"] for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
