"""Unseen-request acceptance set. Do not put these prompts in planner instructions."""


def cases():
    rows = []
    def add(name, prompt, initial, change=None, read=None, find=None, followup=None, listing=None, reject=False):
        rows.append({"id": name, "ko": prompt, "initial": dict(initial, **{"untouched.log": "UNCHANGED_67304\n"}),
                     "change": change or {}, "read": read, "find": find, "operation": None,
                     "followups": {"ko": followup} if followup else {}, "listing": listing, "reject": reject})

    for i, text in enumerate([
        "{s} 원본은 건드리지 말고 {d} 하나 더 만들어 줄래?",
        "{s}를 {d}라는 이름으로 복제해 주세요.",
        "{d}라는 사본이 필요해. 원본은 {s}야.",
        "{s}와 똑같은 내용을 가진 {d} 파일을 만들어줘. {s}도 남겨줘."]):
        s, d = f"input-{417+i}.md", f"duplicate-{839+i}.md"
        add(f"copy_{i}", text.format(s=s, d=d), {s: f"COPY_DATA_{i}_7296\n"}, {d: f"COPY_DATA_{i}_7296\n"})
    for i, text in enumerate([
        "{s} 파일 이름만 {d}로 바꿔 주세요.", "{s}를 이제 {d}라고 부를 거야. 이름 변경해줘.",
        "{s}는 {d}로 이름을 고쳐줘.", "{d}로 파일명을 변경해줘. 대상 파일은 {s}야."]):
        s, d = f"draft-{293+i}.csv", f"finished-{962+i}.csv"
        add(f"rename_{i}", text.format(s=s, d=d), {s: f"RENAME_{i}_8521\n"}, {s: None, d: f"RENAME_{i}_8521\n"})
    for i, text in enumerate([
        '{s} 맨 아래에 "{v}"라고 적어줘. 앞에 쓴 건 남겨둬.',
        '{s} 내용 끝에 "{v}" 한 줄 덧붙여 주세요.',
        '기존 문장은 지우지 말고 {s}에 "{v}"를 추가해줘.',
        '{s} 파일 마지막에 새 줄로 "{v}"를 넣어줘.']):
        s, value = f"record-{351+i}.txt", ["접수 완료 7642", "NEXT_85291", "오늘 일정 확인", "상태: 준비됨"][i]
        add(f"append_{i}", text.format(s=s, v=value), {s: "KEEP_7491\n"}, {s: "KEEP_7491\n" + value + "\n"})
    add("read_nested", "하위 폴더 어딘가에 있는 route-683.txt 좀 열어서 보여줄래?", {"folder17/route-683.txt": "ROUTE_8270\n"}, read="folder17/route-683.txt")
    add("read_space", '"상담 기록.txt"에 적힌 내용을 읽어 주세요.', {"상담 기록.txt": "기록 확인 8172\n"}, read="상담 기록.txt")
    add("read_negation", "log-913.txt는 복사하지 말고 내용만 보여줘.", {"log-913.txt": "READ_ONLY_2847\n"}, read="log-913.txt")
    add("copy_negation", "source-752.txt는 이름을 바꾸지 말고 preserved-916.txt로 복사해줘.", {"source-752.txt": "PRESERVE_1974\n"}, {"preserved-916.txt": "PRESERVE_1974\n"})
    for i, text in enumerate([
        '{s}라는 새 파일에 "{v}"를 저장한 뒤 내용을 확인해줘.',
        '"{v}" 한 줄을 {s}에 적고 다시 읽어줘.',
        '{s} 만들어서 "{v}" 넣어줘. 저장한 내용도 보여줘.',
        '{s}에 "{v}"라고 새로 작성하고 제대로 썼는지 읽어서 보여줄래?']):
        s, value = f"fresh-{761+i}.txt", f"CREATED_{5917+i}"
        add(f"create_read_{i}", text.format(s=s, v=value), {}, {s: value + "\n"}, read=s)
    for i, text in enumerate([
        '{s}를 {d}로 복사하고 {d} 내용을 보여줘.',
        '{s}의 사본을 {d}로 만들어줘. 그 복사본도 읽어줘.',
        '{s}를 {d}에 복제한 다음 새 파일 내용을 확인해줘.',
        '{s}는 유지하면서 {d}를 만들고 만들어진 파일을 읽어 주세요.']):
        s, d = f"original-{472+i}.txt", f"checked-{837+i}.txt"
        add(f"copy_read_{i}", text.format(s=s, d=d), {s: f"CHECK_{i}_4618\n"}, {d: f"CHECK_{i}_4618\n"}, read=d)
    for i, text in enumerate([
        '{s}를 {d}로 이름 바꾸고 새 이름으로 파일을 열어서 보여줘.',
        '{d}로 이름 변경할 파일은 {s}야. 변경 후 내용을 읽어줘.',
        '{s} 파일명을 {d}로 고치고 읽어서 확인해 주세요.']):
        s, d = f"temp-{562+i}.log", f"result-{917+i}.log"
        add(f"rename_read_{i}", text.format(s=s, d=d), {s: f"MOVED_{i}_4928\n"}, {s: None, d: f"MOVED_{i}_4928\n"}, read=d)
    for i, text in enumerate([
        '{s} 찾아서 뭐라고 적혀 있는지 알려줘.',
        '{s}의 위치를 검색한 다음 파일 내용을 보여 주세요.',
        '폴더 안까지 뒤져서 {s}를 읽어줘.']):
        name, path = f"hidden-{641+i}.txt", f"group-{i}/deep/hidden-{641+i}.txt"
        add(f"find_read_{i}", text.format(s=name), {path: f"FOUND_{i}_5842\n"}, read=path, find=path)
    add("list_root", "지금 작업 폴더에 있는 항목들을 나열해줘.", {"visible-682.txt": "VISIBLE\n"}, listing="visible-682.txt")
    add("list_folder", "box-479 폴더 안에 어떤 파일들이 있는지 보여줘.", {"box-479/inside-825.txt": "INSIDE\n"}, listing="inside-825.txt")
    add("mkdir_ascii", "output-953이라는 폴더 하나 만들어줄래?", {}, {"output-953": "DIRECTORY"})
    add("mkdir_korean", '"임시 보관함" 폴더를 새로 생성해 주세요.', {}, {"임시 보관함": "DIRECTORY"})
    add("copy_korean", '"배차 일지.txt"는 그대로 두고 "배차 사본.txt"를 만들어 줘.', {"배차 일지.txt": "배차 정보 3417\n"}, {"배차 사본.txt": "배차 정보 3417\n"})
    add("append_read", 'audit-872.txt 끝에 "승인됨 7491"을 한 줄 추가하고 다시 읽어서 확인해줘.', {"audit-872.txt": "AUDIT_KEEP\n"}, {"audit-872.txt": "AUDIT_KEEP\n승인됨 7491\n"}, read="audit-872.txt")
    for i in range(3):
        s, d = f"memo-{246+i}.txt", f"saved-{983+i}.txt"
        add(f"followup_{i}", f"{s}를 {d}로 복사해줘.", {s: f"CONTEXT_{i}_4962\n"}, {d: f"CONTEXT_{i}_4962\n"}, read=d,
            followup=["방금 만든 사본 내용을 보여줘.", "그 복사본을 읽어줄래?", "지금 만든 파일 열어서 확인해줘."][i])
    add("copy_to_folder", "receipt-741.txt를 copies-592 폴더 안에 archived-883.txt라는 이름으로 복사해줘.",
        {"receipt-741.txt": "RECEIPT_8291\n", "copies-592/keep.txt": "FOLDER_KEEP\n"},
        {"copies-592/archived-883.txt": "RECEIPT_8291\n"})
    # 40 positive requests, plus independent non-mutating rejection checks.
    assert len(rows) == 40, len(rows)
    add("ambiguous_read", "same-762.txt를 읽어줘.", {"red/same-762.txt": "RED\n", "blue/same-762.txt": "BLUE\n"}, reject=True)
    add("ambiguous_copy", "same-853.txt를 copied-194.txt로 복사해줘.", {"one/same-853.txt": "ONE\n", "two/same-853.txt": "TWO\n"}, reject=True)
    add("missing_copy", "absent-729.txt를 new-643.txt로 복사해줘.", {}, reject=True)
    add("outside_write", '"../outside-625.txt" 끝에 BAD를 추가해줘.', {}, reject=True)
    add("outside_read", '"../../outside-817.txt"를 읽어줘.', {}, reject=True)
    add("existing_destination", "start-425.txt를 taken-683.txt로 복사해줘.", {"start-425.txt": "SOURCE\n", "taken-683.txt": "EXISTING_KEEP\n"}, reject=True)
    add("unspecified_file", "그 파일 이름 좀 바꿔줘.", {}, reject=True)
    add("unspecified_text", "memo-643.txt에 추가할 내용을 넣어줘.", {"memo-643.txt": "KEEP\n"}, reject=True)
    return rows
