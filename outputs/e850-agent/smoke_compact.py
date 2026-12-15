"""Run compact-profile checks against a short-lived local Windows server."""
import contextlib
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error
import urllib.request

import agent

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="Qwen3-0.6B-Q4_K_M.gguf")
    args = parser.parse_args()
    if args.model not in {"Qwen3-0.6B-Q4_K_M.gguf", "Qwen3.5-0.8B-Q4_K_M.gguf", "Qwen3.5-2B-Q4_K_M.gguf"}:
        raise ValueError("Unsupported test model")
    report_name = Path(args.model).stem
    endpoint = "http://127.0.0.1:18087"
    command = [str(ROOT / "windows-runtime/llama-server.exe"), "-m", str(ROOT / args.model),
               "--alias", "e850-qwen", "--host", "127.0.0.1", "--port", "18087", "-c", "4096",
               "-b", "128", "-ub", "32", "-t", "4", "-np", "1", "-ngl", "0", "--jinja", "--reasoning", "off"]
    with (ROOT / ("smoke-" + report_name + "-server.log")).open("w", encoding="utf-8") as log:
        server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            for _ in range(40):
                if server.poll() is not None:
                    raise RuntimeError("Local model server exited")
                try:
                    with urllib.request.urlopen(endpoint + "/health", timeout=1) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(0.5)
            else:
                raise RuntimeError("Local server unreachable")
            usage = []
            original = agent.urllib.request.urlopen

            def observe(request, **kwargs):
                with original(request, **kwargs) as response:
                    raw = response.read()
                usage.append(json.loads(raw).get("usage", {}))
                return io.BytesIO(raw)

            agent.WORKDIR = ROOT / "demo"
            transcript = io.StringIO()
            with contextlib.redirect_stdout(transcript):
                agent.urllib.request.urlopen = observe
                try:
                    agent.check_model(endpoint)
                    try:
                        answer = agent.run_turn("현재 폴더에서 sample.txt 파일을 찾아 첫 줄을 읽어 줘.", endpoint)
                    except Exception:
                        print(transcript.getvalue(), file=__import__("sys").stderr, flush=True)
                        raise
                    command_answer = agent.run_turn("echo E850_SHELL_OK 명령을 실행하고 결과를 알려 줘.", endpoint)
                    if "E850_SHELL_OK" not in command_answer:
                        raise RuntimeError("Shell execution evidence missing")
                    # A Linux tool-result fixture tests selection of BOTH RAM
                    # and disk checks. It does not pretend to run board commands.
                    messages = [{"role": "system", "content": agent.SYSTEM +
                                 "\nActual cwd: /root\nOS: Linux; shell: /bin/sh. Use relative paths."},
                                {"role": "user", "content": "메모리와 디스크 사용량을 모두 확인하고 두 문장으로 설명해 줘."}]
                    seen_ram = seen_disk = False
                    status_answer = ""
                    for _ in range(6):
                        response = agent.complete(endpoint, messages)
                        calls = response.get("tool_calls") or []
                        if not calls:
                            status_answer = response.get("content", "")
                            break
                        messages.append({"role": "assistant", "content": response.get("content") or "", "tool_calls": calls})
                        for call in calls:
                            function = call["function"]
                            if function["name"] == "get_system_status":
                                seen_ram = seen_disk = True
                                status_answer = "RAM 3500MB 중 1100MB 사용, 2200MB 사용 가능. 디스크는 3.8GB 사용, 48GB 남음(8%)."
                                print("[Linux fixture typed status: deterministic display]", flush=True)
                                break
                            arguments = json.loads(function["arguments"])
                            command_text = arguments.get("command", "")
                            ram = "free" in command_text
                            disk = "df" in command_text
                            seen_ram |= ram
                            seen_disk |= disk
                            print("[Linux fixture command] " + command_text, flush=True)
                            output = ""
                            if ram:
                                output += "              total used free shared buff/cache available\nMem:           3500 1100 1600 5 800 2200\nSwap: 0 0 0\n"
                            if disk:
                                output += "Filesystem Size Used Avail Use% Mounted on\n/dev/mmcblk0p24 54G 3.8G 48G 8% /\n"
                            if not output:
                                output = "Use free -m and df -h / for this test."
                            result = {"exit_code": 0 if (ram or disk) else 1, "output": output, "timed_out": False}
                            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
                        if status_answer:
                            break
                    if not (seen_ram and seen_disk and status_answer):
                        raise RuntimeError("Model did not complete both RAM and disk checks in the Linux fixture")
                    print("[Linux fixture answer] " + status_answer, flush=True)
                    if not any(value in status_answer for value in ("1100", "2200", "3500", "1.1", "2.2", "3.5")):
                        raise RuntimeError("Linux fixture answer omitted actual memory figures")
                    if not any(value in status_answer for value in ("48", "3.8", "8%")):
                        raise RuntimeError("Linux fixture answer omitted actual disk figures")
                finally:
                    agent.urllib.request.urlopen = original
                    if __import__("sys").exc_info()[0]:
                        print(transcript.getvalue(), file=__import__("sys").stderr, flush=True)
            print(transcript.getvalue(), flush=True)
            if "E850_DEMO_FILE_OK" not in answer:
                raise RuntimeError("File-search evidence missing")
            result = {"profile": "compact", "model": args.model, "host_only": True, "passed": True, "usage": usage,
                      "shell_answer": command_answer,
                      "linux_status_fixture": {"memory_checked": seen_ram, "disk_checked": seen_disk, "answer": status_answer},
                      "transcript": transcript.getvalue()}
            (ROOT / ("smoke-compact-" + report_name + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(usage, indent=2), flush=True)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
