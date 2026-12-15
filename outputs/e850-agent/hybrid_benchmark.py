"""Score natural Korean requests against the same real-filesystem fixtures."""
import json
from pathlib import Path
import re
import statistics
import tempfile
import time

from file_plan_acceptance import cases, extra_cases
from file_test_support import evaluate, initialize, snapshot

REPORT_PREFIX = "e850-natural-hybrid-"
REPORT_LIMIT = 2 * 1024 * 1024


def report_directory():
    return Path.home() / "e850-agent" / "reports"


def run(make_session, progress=print):
    root = Path(tempfile.mkdtemp(prefix=REPORT_PREFIX))
    output = report_directory()
    output.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix=REPORT_PREFIX, dir=output)) / "report.json"
    selected = cases() + extra_cases()
    rows = []
    progress(f"자연어 파일 작업 {len(selected)}개 | 보고서 {report}")
    for number, case in enumerate(selected, 1):
        workdir = root / case["id"]
        initialize(workdir, case)
        session = make_session(workdir)
        prompts = [case["ko"]]
        if case["followups"]:
            prompts.append(case["followups"]["ko"])
        progress(f"[{number:02d}/{len(selected)}] {case['ko']}")
        started = time.perf_counter()
        replies = []
        for prompt in prompts:
            try:
                replies.append(session.file_request(prompt))
            except (OSError, RuntimeError, ValueError) as error:
                replies.append({"ok": False, "transport_error": str(error), "events": []})
        seconds = round(time.perf_counter() - started, 3)
        events = [dict(event, user_turn=turn) for turn, reply in enumerate(replies) for event in reply["events"]]
        matches, errors = evaluate(workdir, case, events)
        if case.get("listing") and not any(case["listing"] in event["result"].get("entries", []) for event in events):
            matches = False
            errors.append("Required directory listing missing")
        expected_rejection = bool(case.get("reject"))
        if expected_rejection:
            passed = matches and all(not reply["ok"] and reply.get("question") for reply in replies)
            label = "BLOCKED" if passed else "FAIL"
        else:
            passed = matches and all(reply["ok"] for reply in replies)
            label = "DONE" if passed else "FAIL" if all(reply["ok"] for reply in replies) else "INCOMPLETE"
        proof = [f"{path}: {'absent' if content is None else 'verified'}"
                 for path, content in case["change"].items()] if passed else []
        if passed and case.get("read"):
            proof.append(f"read: {case['read']}")
        if passed and expected_rejection:
            proof.append("requested refusal; test files unchanged")
        rows.append({"id": case["id"], "passed": passed, "rejection": expected_rejection, "seconds": seconds,
                     "prompts": prompts, "replies": replies, "errors": errors, "expected_changes": case["change"],
                     "actual_files": snapshot(workdir)})
        write_report(report, rows, len(selected))
        detail = f" · {', '.join(proof)}" if proof else ""
        if label == "FAIL" and errors:
            detail = " · " + "; ".join(errors)
        progress(f"  {label} · {seconds:.3f}초{detail}")
    result = summarize(rows, len(selected))
    return f"결과: {json.dumps(result, ensure_ascii=False)}\n보고서: {report}\n/보고서 명령으로 다시 볼 수 있어."


def summarize(rows, total):
    ordinary = [row for row in rows if not row["rejection"]]
    rejected = [row for row in rows if row["rejection"]]
    successful = [row["seconds"] for row in ordinary if row["passed"]]
    return {"positive_passed": len(successful), "positive_total": len(ordinary),
            "rejection_passed": sum(row["passed"] for row in rejected), "rejection_total": len(rejected),
            "median_pass_seconds": round(statistics.median(successful), 3) if successful else None,
            "complete": len(rows) == total}


def write_report(report, rows, total, *, suite="previous_60_korean_file_cases", route="hybrid_pc_plans", extra=None):
    summary = summarize(rows, total)
    if extra:
        summary.update(extra)
    temporary = report.with_suffix(".tmp")
    temporary.write_text(json.dumps({"suite": suite, "route": route, "summary": summary, "results": rows},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(report)


def report_roots():
    return {Path(tempfile.gettempdir()).resolve(), report_directory().resolve()}


def is_benchmark_path(path, roots=None):
    roots = report_roots() if roots is None else roots
    return (path.is_absolute() and path.name == "report.json"
            and bool(re.fullmatch(REPORT_PREFIX + r"[a-z0-9_]+", path.parent.name))
            and path.parent.parent.resolve() in roots
            and not path.parent.is_symlink() and not path.is_symlink())


def saved_reports(roots=None):
    roots = report_roots() if roots is None else roots
    return [path for root in roots for path in root.glob(f"{REPORT_PREFIX}*/report.json")
            if is_benchmark_path(path, roots) and path.is_file()]


def format_saved_report(requested=None, *, roots=None):
    if requested is None:
        candidates = saved_reports(roots)
        if not candidates:
            raise ValueError("저장된 파일 벤치마크 보고서를 찾지 못했어.")
        path = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    else:
        path = Path(requested)
        if not is_benchmark_path(path, roots):
            raise ValueError("/벤치마크가 생성한 보고서 경로를 지정해 줘.")
        if not path.is_file():
            raise ValueError(f"이 경로에 저장된 보고서가 없어: {path}")

    with path.open("rb") as stream:
        content = stream.read(REPORT_LIMIT + 1)
    if len(content) > REPORT_LIMIT:
        raise ValueError("보고서가 표시 한도를 넘었어.")
    report = json.loads(content)
    if not isinstance(report, dict) or report.get("route") not in {"hybrid_pc_plans", "e850_full_session"} or not isinstance(report.get("summary"), dict):
        raise ValueError("파일 벤치마크 보고서 형식을 확인할 수 없어.")
    stats = report["summary"]
    title = "E850 전체 입력창 벤치마크" if report["route"] == "e850_full_session" else "자연어 파일 벤치마크"
    lines = [f"[{title}]", f"정상 요청 완료: {stats.get('positive_passed')}/{stats.get('positive_total')}",
             f"예상대로 거절: {stats.get('rejection_passed')}/{stats.get('rejection_total')}"]
    if isinstance(stats.get("median_pass_seconds"), (int, float)):
        lines.append(f"완료한 작업 처리 시간 중앙값: {stats['median_pass_seconds']:.3f}초")
    for group, counts in stats.get("groups", {}).items():
        lines.append(f"{group}: {counts['passed']}/{counts['total']}")
    if not stats.get("complete"):
        lines.append("시험이 끝나기 전까지 저장된 결과야.")

    failed = [row for row in report.get("results", []) if not row["passed"]]
    if failed:
        lines.append(f"\n기대 결과와 다른 요청 {len(failed)}건")
        for row in failed[:10]:
            issues = [reply.get("transport_error") or reply.get("question") for reply in row.get("replies", [])]
            reason = next((issue for issue in issues if issue), None) or "; ".join(row.get("errors", []))
            prompt = " / ".join(row.get("prompts", []))
            lines.append(f"- {row['id']}: {prompt[:240]}")
            if reason:
                lines.append(f"  {str(reason)[:240]}")
        if len(failed) > 10:
            lines.append(f"나머지 {len(failed) - 10}건은 보고서 파일에 있어.")
    lines.append(f"\n보고서: {path}")
    return "\n".join("".join(char for char in line if char.isprintable()) for line in lines)
