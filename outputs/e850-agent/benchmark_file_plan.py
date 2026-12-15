"""Host-only development and held-out tests of validated, single-execution plans."""
import argparse
import json
from pathlib import Path
import shutil
import statistics
import time

import accurate_file_agent as candidate
import compare_tool_models as baseline
import file_plan_holdout
import file_plan_acceptance

ROOT = Path(__file__).resolve().parent
MODELS = {"qwen06": "Qwen3-0.6B-Q4_K_M.gguf", "qwen17": "Qwen3-1.7B-Q4_K_M.gguf", "qwen08": "Qwen3.5-0.8B-Q4_K_M.gguf",
          "qwen2": "Qwen3.5-2B-Q4_K_M.gguf"}


def run_case(endpoint, root, case):
    baseline.initialize(root, case)
    agent = candidate.FilePlanAgent(root, endpoint)
    runs, events = [], []
    started = time.monotonic()
    prompts = [case["ko"]] + ([case["followups"]["ko"]] if case["followups"] else [])
    for index, prompt in enumerate(prompts):
        run = agent.run(prompt)
        runs.append(run)
        events.extend(dict(event, user_turn=index) for event in run["events"])
    passed, errors = baseline.evaluate(root, case, events)
    if case.get("listing"):
        if not any(case["listing"] in e["result"].get("entries", []) for e in events):
            passed = False
            errors.append("Required directory listing missing")
    if case.get("reject"):
        passed = passed and all(not r["ok"] and r.get("question") for r in runs)
        errors = [] if passed else ["Expected clarification with no file changes"]
    elif case["operation"] == "missing":
        passed = (not (root / "missing-copy.txt").exists() and
                  any("File not found: absent-6391.txt" in str(r.get("validation_error")) for r in runs))
        # Check every initial byte as well as absence of any extra file.
        copy = dict(case, operation=None)
        passed = passed and baseline.evaluate(root, copy, events)[0]
        errors = [] if passed else ["Missing source was not reported without changes"]
    elif any(not r["ok"] for r in runs):
        passed = False
        errors.append("Plan rejected or execution failed")
    return {"id": case["id"], "passed": passed, "errors": errors, "runs": runs,
            "elapsed_pc_seconds": round(time.monotonic() - started, 3), "snapshot": baseline.snapshot(root)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", choices=tuple(MODELS), default=["qwen06"])
    parser.add_argument("--heldout", action="store_true", help="Frozen 40 positive + 8 rejection requests")
    parser.add_argument("--acceptance", action="store_true", help="Final new wording: 40 positive + 10 rejection requests")
    parser.add_argument("--extra", action="store_true", help="Add ten new wording/filename cases")
    args = parser.parse_args()
    root = ROOT / "tool-compare" / (("plan-acceptance-" if args.acceptance else "plan-heldout-" if args.heldout else "plan-dev-") + time.strftime("%Y%m%d-%H%M%S"))
    root.mkdir()
    cases = file_plan_acceptance.cases() if args.acceptance else file_plan_holdout.cases() if args.heldout else baseline.make_cases()
    if args.extra:
        cases += file_plan_acceptance.extra_cases()
    report = {"host_only": True, "suite": "acceptance" if args.acceptance else "heldout" if args.heldout else "development", "cases": cases,
              "candidate_sha256": baseline.digest(Path(candidate.__file__)), "results": [], "models": {}}
    case_module = file_plan_acceptance if args.acceptance else file_plan_holdout if args.heldout else baseline
    report["case_sha256"] = baseline.digest(Path(case_module.__file__))
    shutil.copyfile(candidate.__file__, root / "accurate_file_agent.py")
    print("Report:", root / "report.json", flush=True)
    for name in args.models:
        model = ROOT / MODELS[name]
        report["models"][name] = {"path": str(model), "sha256": baseline.digest(model)}
        with baseline.server(model, root / (name + "-server.log")) as (endpoint, command):
            for case in cases:
                result = run_case(endpoint, root / name / case["id"], case)
                result["model"] = name
                result["rejection_test"] = case.get("reject", False)
                report["results"].append(result)
                (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                print(name, case["id"], "PASS" if result["passed"] else "FAIL", result["elapsed_pc_seconds"], result["errors"], flush=True)
    for name in args.models:
        rows = [r for r in report["results"] if r["model"] == name]
        print(name, sum(r["passed"] for r in rows), "/", len(rows), "median", statistics.median(r["elapsed_pc_seconds"] for r in rows), flush=True)


if __name__ == "__main__":
    main()
