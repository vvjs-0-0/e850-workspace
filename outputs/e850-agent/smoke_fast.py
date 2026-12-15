"""Real local model: short action routing, execution, and repeated status query."""
import contextlib
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request

import agent

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    benchmarks = parser.add_mutually_exclusive_group()
    benchmarks.add_argument("--benchmark", action="store_true")
    benchmarks.add_argument("--benchmark-natural", action="store_true")
    args = parser.parse_args()
    endpoint = "http://127.0.0.1:18087"
    model = ROOT / "Qwen3-0.6B-Q4_K_M.gguf"
    command = [str(ROOT / "windows-runtime/llama-server.exe"), "-m", str(model), "--alias", "e850-qwen",
               "--host", "127.0.0.1", "--port", "18087", "-c", "4096", "-b", "128", "-ub", "32",
               "-t", "4", "-np", "1", "-ngl", "0", "--jinja", "--reasoning", "off"]
    with (ROOT / "smoke-fast-server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            for _ in range(40):
                if server.poll() is not None:
                    raise RuntimeError("Local server exited")
                try:
                    with urllib.request.urlopen(endpoint + "/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.5)
            else:
                raise RuntimeError("Local server unreachable")
            if args.benchmark or args.benchmark_natural:
                report = agent.run_benchmark(endpoint, natural=args.benchmark_natural)
                report["host_only"] = True
                report["model"] = model.name
                stem = "benchmark-natural-host-model" if args.benchmark_natural else "benchmark-host-model"
                (ROOT / (stem + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                (ROOT / (stem + ".txt")).write_text(
                    Path(report["working_directory"]).joinpath("report.txt").read_text(encoding="utf-8"), encoding="utf-8")
                if report["summary"]["failed"] or report["summary"]["skipped"]:
                    raise SystemExit(1)
                return
            original_open = agent.urllib.request.urlopen
            original_execute = agent.execute
            usage, events = [], []

            def observe(request, **kwargs):
                with original_open(request, **kwargs) as response:
                    raw = response.read()
                usage.append(json.loads(raw).get("usage", {}))
                return io.BytesIO(raw)

            def execute(name, arguments):
                result = original_execute(name, arguments)
                events.append({"name": name, "arguments": arguments, "result": result})
                return result

            agent.urllib.request.urlopen = observe
            agent.execute = execute
            agent.WORKDIR = ROOT / "demo"
            transcript = io.StringIO()
            try:
                with contextlib.redirect_stdout(transcript):
                    prompt = "메모리와 디스크 사용량을 모두 확인하고 두 문장으로 설명해 줘."
                    for _ in range(2):
                        agent.run_fast_turn(prompt, endpoint, report_usage=True)
                    read = agent.run_fast_turn("현재 폴더에서 sample.txt 파일을 찾아 읽어 줘.", endpoint)
                    shell = agent.run_fast_turn("echo E850_FAST_OK 명령 실행", endpoint)
            finally:
                agent.urllib.request.urlopen = original_open
                agent.execute = original_execute
                print(transcript.getvalue(), flush=True)
            if len(events) != 4 or [e["name"] for e in events] != ["get_system_status", "get_system_status", "find_and_read_file", "exec_shell_command"]:
                raise RuntimeError("Unexpected action selection or extra model/tool calls")
            if "E850_DEMO_FILE_OK" not in read or "E850_FAST_OK" not in shell or events[-1]["result"].get("exit_code") != 0:
                raise RuntimeError("Execution evidence missing")
            result = {"passed": True, "host_only": True, "profile": "fast-action", "model": model.name,
                      "usage": usage, "events": events, "transcript": transcript.getvalue()}
            (ROOT / "smoke-fast.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(usage, indent=2), flush=True)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
