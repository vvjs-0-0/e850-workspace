"""Actual release transport, warmup and PC/board acceptance. No board writes."""
import json
from pathlib import Path
import shutil
import time

import agent
import compare_tool_models as baseline
from file_agent_cli import warm_files, run_acceptance
from prepare import ACCURATE_MODEL, ACCURATE_SHA

ROOT = Path(__file__).resolve().parent
DEPLOY_FILES = ["agent.py", "install.sh", "receive.py", "Install-E850Agent.ps1", "accurate_file_agent.py",
                "file_operations.py", "file_test_support.py", "file_plan_holdout.py", "file_plan_acceptance.py", "file_agent_cli.py"]


def main():
    run = ROOT / "tool-compare" / ("release-" + time.strftime("%Y%m%d-%H%M%S"))
    run.mkdir()
    model = ROOT / ACCURATE_MODEL
    if baseline.digest(model) != ACCURATE_SHA:
        raise RuntimeError("Model checksum mismatch")
    sources = {name: baseline.digest(ROOT / name) for name in DEPLOY_FILES}
    for name in DEPLOY_FILES:
        shutil.copyfile(ROOT / name, run / name)
    print("Release QA:", run, flush=True)
    with baseline.server(model, run / "server.log", alias="e850-qwen") as (endpoint, command):
        warm_files(endpoint, transport=agent.post_chat)
        report = run_acceptance(endpoint, transport=agent.post_chat)
    # Qualify only after every selected positive/rejection case actually passed.
    qualified = report["summary"]["complete"] and all(item["passed"] for item in report["results"])
    if sources != {name: baseline.digest(ROOT / name) for name in DEPLOY_FILES}:
        qualified = False
    report.update(host_only=True, model_sha256=ACCURATE_SHA, source_hashes=sources, server_command=command)
    (run / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    validation = {"qualified": qualified, "scope": "PC native transport; ARM/board latency not yet tested",
                  "model_sha256": ACCURATE_SHA, "source_hashes": sources, "summary": report["summary"],
                  "report": str(run / "report.json")}
    (ROOT / "release-validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(validation, ensure_ascii=False, indent=2), flush=True)
    if not qualified:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
