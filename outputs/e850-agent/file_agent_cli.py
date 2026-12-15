"""Interactive rendering and the same real-filesystem acceptance on PC/board."""
import hashlib
import json
from pathlib import Path
import platform
import statistics
import tempfile
import time
import urllib.request

from accurate_file_agent import FilePlanAgent, request_plan
from file_operations import digest
from file_test_support import initialize, evaluate, snapshot
from file_plan_acceptance import cases, extra_cases


def format_result(result):
    if not result["ok"]:
        question = str(result.get("question", result.get("error", "작업을 완료하지 못했어.")))
        translations = {"Ambiguous filename:": "같은 이름의 파일이 여러 개야. 정확한 경로를 지정해 줘:",
                        "File not found:": "파일을 찾지 못했어:",
                        "Destination already exists; no overwrite:": "대상 파일이 이미 있어. 다른 이름을 지정해 줘:",
                        "Only relative fixture paths are allowed": "작업 폴더 안의 상대 경로를 지정해 줘.",
                        "Path escapes the test directory": "작업 폴더 밖 경로는 사용할 수 없어."}
        for prefix, text in translations.items():
            if question.startswith(prefix):
                question = text + question[len(prefix):]
                break
        return "확인 필요: " + question
    lines, shown = [], set()
    names = {"copy_file": "복사 완료", "move_file": "이름·위치 변경 완료",
             "append_file": "내용 추가 완료", "write_file": "새 파일 저장 완료", "create_directory": "폴더 생성 완료"}
    for event in result["events"]:
        name, args, output = event["name"], event["arguments"], event["result"]
        if not output.get("ok"):
            continue
        if name in names and event["origin"] == "validated_plan":
            target = (args["source"] + " → " + args["destination"]) if "source" in args else args.get("path", "")
            lines.append(names[name] + ": " + target)
        elif name == "read_file" and output.get("path") not in shown:
            shown.add(output.get("path"))
            lines.append(output.get("path", "") + "\n" + output.get("content", ""))
        elif name == "list_directory":
            lines.append("폴더 목록: " + args.get("path", ".") + "\n" + "\n".join(output.get("entries", [])))
    return "\n".join(lines) or "작업을 확인했어."


class FileSession:
    def __init__(self, root, endpoint, transport=None, model_alias="e850-qwen"):
        self.agent = FilePlanAgent(root, endpoint, model_alias=model_alias, transport=transport)

    def reset(self):
        self.agent.context.clear()
        self.agent.finished_requests.clear()

    def turn(self, prompt, endpoint=None, history=()):
        started = time.monotonic()
        result = self.agent.run(prompt)
        text = format_result(result)
        print(text, flush=True)
        print(f"[전체 처리 {time.monotonic() - started:.1f}초]", flush=True)
        return text


def warm_files(endpoint, transport=None, model_alias="e850-qwen"):
    # Plan only; no model-selected operation is executed during warmup.
    with tempfile.TemporaryDirectory(prefix="e850-file-warm-") as folder:
        root = Path(folder)
        (root / "warmup.txt").write_bytes(b"WARMUP_ONLY\n")
        request_plan("warmup.txt 내용을 읽어 줘.", endpoint, root=root, model_alias=model_alias, transport=transport)
    print("FILE_MODEL_READY", flush=True)


def run_acceptance(endpoint, transport=None, model_alias="e850-qwen"):
    root = Path(tempfile.mkdtemp(prefix="e850-file-acceptance-")).resolve()
    if root.parent != Path(tempfile.gettempdir()).resolve():
        raise ValueError("Unexpected benchmark directory")
    selected = cases() + extra_cases()
    report = {"platform": platform.platform(), "machine": platform.machine(), "endpoint": endpoint,
              "working_directory": str(root), "cases": selected, "results": [], "interrupted": False,
              "source_hashes": {name: digest(Path(__file__).parent / name) for name in
                ("accurate_file_agent.py", "file_operations.py", "file_test_support.py", "file_plan_holdout.py", "file_plan_acceptance.py")}}
    try:
        with urllib.request.urlopen(endpoint + "/props", timeout=5) as response:
            props = json.load(response)
        report["model_path"] = props.get("model_path")
        report["build_info"] = props.get("build_info")
    except OSError:
        report["model_path"] = None
    report_path = root / "report.json"
    def save():
        temporary = root / "report.json.tmp"
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(report_path)
    started = time.monotonic()
    print("파일 작업 검증 폴더: " + str(root), flush=True)
    try:
        for index, case in enumerate(selected, 1):
            print(f"\n[{index}/{len(selected)}] {case['id']}: {case['ko']}", flush=True)
            case_root = root / case["id"]
            initialize(case_root, case)
            agent = FilePlanAgent(case_root, endpoint, model_alias=model_alias, transport=transport)
            runs, events = [], []
            before = time.monotonic()
            prompts = [case["ko"]] + ([case["followups"]["ko"]] if case["followups"] else [])
            for turn, prompt in enumerate(prompts):
                result = agent.run(prompt)
                runs.append(result)
                events.extend(dict(event, user_turn=turn) for event in result["events"])
            passed, errors = evaluate(case_root, case, events)
            if case.get("listing") and not any(case["listing"] in e["result"].get("entries", []) for e in events):
                passed = False
                errors.append("Required directory listing missing")
            if case.get("reject"):
                passed = passed and all(not run["ok"] and run.get("question") for run in runs)
            else:
                passed = passed and all(run["ok"] for run in runs)
            item = {"id": case["id"], "passed": passed, "rejection_test": case.get("reject", False),
                    "elapsed_seconds": round(time.monotonic() - before, 3), "runs": runs,
                    "errors": errors, "snapshot": snapshot(case_root)}
            report["results"].append(item)
            save()
            print(("PASS" if passed else "FAIL") + f" · {item['elapsed_seconds']}초", flush=True)
    except KeyboardInterrupt:
        report["interrupted"] = True
    finally:
        report["elapsed_seconds"] = round(time.monotonic() - started, 2)
        ordinary = [r for r in report["results"] if not r["rejection_test"]]
        rejected = [r for r in report["results"] if r["rejection_test"]]
        report["summary"] = {"positive_passed": sum(r["passed"] for r in ordinary), "positive_total": len(ordinary),
                             "rejection_passed": sum(r["passed"] for r in rejected), "rejection_total": len(rejected),
                             "median_positive_seconds": statistics.median(r["elapsed_seconds"] for r in ordinary) if ordinary else None}
        report["summary"]["complete"] = len(report["results"]) == len(selected) and not report["interrupted"]
        save()
    print("\n결과: " + json.dumps(report["summary"], ensure_ascii=False), flush=True)
    print("보고서: " + str(report_path), flush=True)
    return report
