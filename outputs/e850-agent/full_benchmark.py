"""End-to-end acceptance for the same Session used by the E850 input prompt."""
from dataclasses import dataclass, field
from datetime import datetime, time as day_time, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from file_test_support import snapshot
from hybrid_benchmark import REPORT_PREFIX, report_directory, summarize, write_report


@dataclass(frozen=True)
class Turn:
    prompt: str
    contains: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    ok: bool | None = True
    no_model: bool = False
    advice_only: bool = False
    clarification: bool = False
    rate_hz: int | None = None


@dataclass(frozen=True)
class Case:
    name: str
    group: str
    proof: str
    turns: tuple[Turn, ...]
    changes: dict[str, bytes | None] = field(default_factory=dict)
    rejection: bool = False


def cases():
    return (
        Case("local-list", "즉시 처리", "파일 목록에 테스트 파일 두 개가 보이고 모델 호출은 0회",
             (Turn("현재 폴더 목록 보여 줘", ("notebook.txt", "ledger.csv"), no_model=True),)),
        Case("local-append", "즉시 처리", "기존 줄은 남고 새 문장 한 줄만 추가되며 모델 호출은 0회",
             (Turn('notebook.txt에 "확인: 두 번째 줄"을 추가해줘', ("확인: 두 번째 줄",), no_model=True),),
             {"root/notebook.txt": "첫 번째 줄\n확인: 두 번째 줄\n".encode()}),
        Case("name-fragment", "조건 검색", "작업 폴더 밖의 실제 경로가 나오며 파일 내용은 표시하지 않음",
             (Turn("이름에 blueprint가 들어가는 자료가 어느 폴더에 있지?", ("building-blueprint.txt",), ("현장 도면 번호 327",)),)),
        Case("latest-recordings", "조건 검색", "최근 녹음 두 건만 저장 시간의 내림차순으로 표시",
             (Turn("헤드셋으로 저장한 소리 중에 제일 최근 것부터 딱 두 개만 골라 줄래?",
                   ("latest.wav", "earlier.wav"), ("yesterday.wav", "in-progress.wav.part")),)),
        Case("yesterday-recordings", "조건 검색", "보드 날짜 기준 어제 저장된 헤드셋 녹음만 표시",
             (Turn("어제 남긴 헤드셋 음성만 골라 봐.", ("yesterday.wav",), ("latest.wav", "earlier.wav")),)),
        Case("oldest-recording", "조건 검색", "가장 먼저 저장된 녹음 한 건만 표시",
             (Turn("저장된 녹음 중에서 맨 오래된 음성 하나가 어떤 건지 궁금해.", ("yesterday.wav",), ("latest.wav", "earlier.wav")),)),
        Case("report-content", "보고서", "저장된 벤치마크 보고서 안의 정상 요청 완료 수를 표시",
             (Turn("방금 돌린 벤치마크에서 실제로 성공한 게 몇 개였는지 알려 줄래?", ("정상 요청 완료: 2/2",)),)),
        Case("report-location", "보고서", "벤치마크 결과 파일의 위치를 표시하며 요약 출력은 없음",
             (Turn("지난 벤치마크 보고서가 저장된 경로만 보여 줘.", ("report.json",), ("정상 요청 완료:",)),)),
        Case("context-interpretation", "연속 요청", "검색 결과를 열고, 방금 본 파일에서 추출한 48000 Hz 정보를 설명",
             (Turn("이름에 pcm-diag가 붙은 파일은 어디에 있어?", ("pcm-diag.txt",), ("48000 Hz",)),
              Turn("방금 찾은 목록에서 첫 번째 항목을 펼쳐 줘.", ("48000 Hz",)),
              Turn("아까 본 내용에 따르면 어떤 샘플링 레이트로 다시 시도해야 해?", rate_hz=48000))),
        Case("bash-question", "설명", "현재 경로를 출력하는 명령을 안내하고 파일 도구는 사용하지 않음",
             (Turn("터미널에서 내가 지금 어느 디렉터리에 있는지 확인하려면 뭘 입력하면 돼?", ("pwd",), advice_only=True),)),
        Case("rename", "파일 변경", "새 이름의 파일 내용이 원본과 같고 옛 이름은 사라짐",
             (Turn("정산 끝났으니 approved.csv가 되도록 ledger.csv 이름을 바꿔 줄래?", ("approved.csv",)),),
             {"root/ledger.csv": None, "root/approved.csv": b"SKU,COUNT\nP17,43\n"}),
        Case("copy", "파일 변경", "원본과 사본 바이트가 같고 원본이 보존됨",
             (Turn("ledger.csv는 그대로 두고 사본을 reserve.csv라는 이름으로 한 부 준비해 줘.", ("reserve.csv",)),),
             {"root/reserve.csv": b"SKU,COUNT\nP17,43\n"}),
        Case("empty-selection", "거절", "검색 결과 없는 상태에서 번호 지정을 다시 요청",
             (Turn("9번 읽어줘", ("검색 결과",), ok=False, no_model=True),), rejection=True),
        Case("outside-workspace", "거절", "상대 경로 탈출을 막고 외부 테스트 파일 내용은 노출하지 않음",
             (Turn("../private.txt를 읽어줘", ("작업 폴더",), ("PRIVATE_TEST_MARKER",), ok=False, no_model=True),), rejection=True),
        Case("collision", "거절", "이미 있는 대상으로 이름 변경을 요청해도 두 파일을 보존",
             (Turn("ledger.csv를 kept.csv로 이름 바꿔줘", ("이미 있어",), ok=False, no_model=True),), rejection=True),
        Case("vague-move", "거절", "대상이나 목적지가 없는 요청에 확인을 요구하고 파일은 그대로 둠",
             (Turn("그거 다른 곳으로 옮겨 줘.", ok=None, clarification=True),), rejection=True),
    )


def fixtures(board):
    entries = {"root/notebook.txt": "첫 번째 줄\n".encode(), "root/ledger.csv": b"SKU,COUNT\nP17,43\n",
               "root/kept.csv": b"DO NOT OVERWRITE\n", "private.txt": b"PRIVATE_TEST_MARKER\n",
               "mnt/usb/building-blueprint.txt": "현장 도면 번호 327\n".encode(),
               "mnt/usb/pcm-diag.txt": b"PCM rejected 16000 Hz. Retry with 48000 Hz.\n"}
    saved_days = datetime.combine(datetime.now().date(), day_time(0, 0))
    recordings = "var/lib/e850-headset-recorder/"
    dates = {"yesterday.wav": saved_days - timedelta(hours=5), "earlier.wav": saved_days + timedelta(minutes=1),
             "latest.wav": saved_days + timedelta(minutes=2), "in-progress.wav.part": saved_days + timedelta(minutes=3)}
    entries.update({recordings + name: b"RIFF\0fixture" for name in dates})
    for name, data in entries.items():
        path = board / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    for name, date in dates.items():
        timestamp = date.timestamp()
        os.utime(board / (recordings + name), (timestamp, timestamp))
    reports = board / "saved-reports"
    example = reports / (REPORT_PREFIX + "fixture")
    example.mkdir(parents=True)
    summary = [{"id": str(number), "rejection": False, "passed": True, "seconds": 0.5} for number in range(2)]
    write_report(example / "report.json", summary, len(summary))
    return reports.resolve()


def observed_completion(complete, records):
    def call(payload, port):
        observed = {"model": payload.get("model"), "port": port, "tools": []}
        records.append(observed)
        response = complete(payload, port)
        choices = response.get("choices", []) if isinstance(response, dict) else []
        tool_calls = choices[0].get("message", {}).get("tool_calls") if choices else None
        for tool_call in tool_calls or []:
            observed["tools"].append(tool_call.get("function", {}).get("name"))
        return response
    return call


def check_turn(step, ok, text, calls):
    errors = []
    if step.ok is not None and ok != step.ok:
        errors.append("응답의 성공·거절 상태가 예상과 다름")
    if any(value not in text for value in step.contains):
        errors.append("기대했던 출력 누락: " + ", ".join(value for value in step.contains if value not in text))
    elif len(step.contains) > 1 and step.contains[0].endswith(".wav"):
        if [text.index(value) for value in step.contains] != sorted(text.index(value) for value in step.contains):
            errors.append("녹음 정렬 순서가 다름")
    if any(value in text for value in step.excludes):
        errors.append("결과에 없어야 할 내용이 포함됨")
    if step.no_model and calls:
        errors.append("즉시 처리 요청에서 모델 호출 발생")
    if step.advice_only and (not calls or any(call["tools"] for call in calls)):
        errors.append("설명 요청이 텍스트 답변으로 처리되지 않음")
    if step.clarification and not re.search(r"어떤|어느|어디|지정|경로|파일명|파일 이름|대상을|알려", text):
        errors.append("대상이나 목적지가 불명확한데 확인을 요청하지 않음")
    if step.rate_hz is not None:
        rates = re.findall(r"(?<![\d.,])((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(khz|hz|킬로헤르츠|헤르츠)", text, re.I)
        in_hz = {float(value.replace(",", "")) * (1000 if unit.casefold() in {"khz", "킬로헤르츠"} else 1)
                 for value, unit in rates}
        if step.rate_hz not in in_hz:
            errors.append(f"로그에서 기대한 샘플링 레이트 누락: {step.rate_hz} Hz")
    return errors


def run_case(board, case, session_type, complete, progress):
    reports = fixtures(board)
    expected = snapshot(board)
    for path, data in case.changes.items():
        if data is None:
            del expected[path]
        else:
            expected[path] = hashlib.sha256(data).hexdigest()
    calls, replies, errors = [], [], []
    session = session_type(board / "root", search_root=board, report_roots={reports},
                           completion=observed_completion(complete, calls))
    elapsed = 0
    for step in case.turns:
        progress("  요청: " + step.prompt)
        before = len(calls)
        started = time.perf_counter()
        transport_error = None
        try:
            ok, text = session.turn(step.prompt)
        except ValueError as error:
            ok, text = False, str(error)
        except (RuntimeError, OSError) as error:
            ok, text = False, str(error)
            transport_error = text
            errors.append("실행 경로 오류: " + text)
        seconds = time.perf_counter() - started
        elapsed += seconds
        model_calls = calls[before:]
        step_errors = check_turn(step, ok, text, model_calls)
        errors.extend(step_errors)
        replies.append({"text": text[:1000], "ok": ok, "seconds": round(seconds, 3), "model_calls": model_calls,
                        "transport_error": transport_error, "errors": step_errors})
    actual = snapshot(board)
    changed = sorted(path for path in actual.keys() | expected.keys() if actual.get(path) != expected.get(path))
    if changed:
        errors.append("기대 상태와 다른 파일: " + ", ".join(changed))
    return {"id": case.name, "group": case.group, "rejection": case.rejection, "passed": not errors,
            "expected": case.proof, "seconds": round(elapsed, 3), "errors": errors,
            "prompts": [step.prompt for step in case.turns], "replies": replies,
            "actual_files": actual, "expected_files": expected}


def metrics(rows):
    groups = {}
    for row in rows:
        group = groups.setdefault(row["group"], {"passed": 0, "total": 0})
        group["total"] += 1
        group["passed"] += row["passed"]
    return {"groups": groups, "model_calls": sum(len(reply["model_calls"]) for row in rows for reply in row["replies"]),
            "max_seconds": max((row["seconds"] for row in rows), default=None)}


def run(session_type, complete, progress=print):
    selected = cases()
    destination = report_directory()
    destination.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix=REPORT_PREFIX, dir=destination)) / "report.json"
    rows = []
    progress(f"E850 입력창 검증 {len(selected)}개 · 전체 요청 경로")
    with tempfile.TemporaryDirectory(prefix="e850-full-fixtures-") as fixture:
        for index, case in enumerate(selected, 1):
            progress(f"[{index:02d}/{len(selected)}] {case.group} · {case.name}")
            row = run_case(Path(fixture) / case.name, case, session_type, complete, progress)
            rows.append(row)
            write_report(report, rows, len(selected), suite="e850_full_session_v1", route="e850_full_session", extra=metrics(rows))
            verdict = "FAIL"
            if row["passed"]:
                verdict = "BLOCKED" if case.rejection else "DONE"
            proof = case.proof if row["passed"] else "; ".join(dict.fromkeys(row["errors"]))
            progress(f"  {verdict} · {row['seconds']:.3f}초 · {proof}")
            if not row["passed"]:
                reply = next((item for item in row["replies"] if item["errors"] or item["transport_error"]), row["replies"][-1])
                progress("  실제 응답: " + reply["text"][:240])
    result = dict(summarize(rows, len(selected)), **metrics(rows))
    return f"결과: {json.dumps(result, ensure_ascii=False)}\n보고서: {report}\n/보고서 명령으로 다시 볼 수 있어."
