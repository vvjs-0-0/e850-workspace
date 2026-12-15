"""Final new wording/identifiers. Freeze before execution; no planner examples."""
import copy
import re
import file_plan_holdout


def cases():
    rows = copy.deepcopy(file_plan_holdout.cases())
    wording = {
        "copy_0": "input-417.md를 보존하면서 duplicate-839.md로 한 부 복사해 주세요.",
        "copy_1": "duplicate-840.md라는 복사본을 input-418.md에서 만들어줄래?",
        "copy_2": "input-419.md를 없애지 말고 duplicate-841.md로 복사해줘.",
        "copy_3": "input-420.md 원본 말고 duplicate-842.md 사본도 하나 필요해.",
        "rename_0": "draft-293.csv의 새 이름은 finished-962.csv로 정했어. 이름 바꿔줘.",
        "rename_1": "finished-963.csv로 이름을 바꿀 대상이 draft-294.csv야.",
        "rename_2": "draft-295.csv 파일명만 finished-964.csv로 수정 부탁해.",
        "rename_3": "draft-296.csv를 finished-965.csv로 이름 변경해 주세요.",
        "append_0": 'record-351.txt를 지우지 말고 아래쪽에 "접수 완료 7642" 한 줄 더 써줘.',
        "append_1": '"NEXT_85291"을 record-352.txt 마지막 줄 다음에 이어 적어줘.',
        "append_2": 'record-353.txt 기존 문장 뒤에 "오늘 일정 확인"을 덧붙여 줄래?',
        "append_3": 'record-354.txt 끝부분에 "상태: 준비됨"을 추가하고 이전 내용은 그대로 놔둬.',
        "read_nested": "route-683.txt가 안쪽 폴더에 있을 텐데, 그 내용을 출력해줘.",
        "read_space": '"상담 기록.txt" 열람하고 싶어. 파일 내용을 보여줄래?',
        "read_negation": "log-913.txt 사본 만들 필요 없어. 읽어만 줘.",
        "copy_negation": "source-752.txt는 이동시키지 말고 preserved-916.txt 사본만 만들어 줘.",
        "create_read_0": 'fresh-761.txt라는 문서를 새로 쓰고 내용은 "CREATED_5917"로 해줘. 쓴 것도 보여줘.',
        "create_read_1": '새 파일 fresh-762.txt 안에 "CREATED_5918"을 넣어서 저장하고 열어줘.',
        "create_read_2": '"CREATED_5919" 한 줄짜리 fresh-763.txt 파일을 작성하고 확인해줘.',
        "create_read_3": 'fresh-764.txt 파일을 새로 생성해서 "CREATED_5920"이라고 적은 다음 읽어줘.',
        "copy_read_0": "original-472.txt 원본을 유지한 채 checked-837.txt를 복사본으로 만들고 읽어줘.",
        "copy_read_1": "checked-838.txt로 original-473.txt를 복사한 뒤 내용까지 확인해 주세요.",
        "copy_read_2": "original-474.txt와 같은 내용의 checked-839.txt를 만들어서 보여줘.",
        "copy_read_3": "original-475.txt를 checked-840.txt로 복제하고 사본을 열어봐줘.",
        "rename_read_0": "temp-562.log를 result-917.log라고 이름 바꾼 뒤 결과 파일을 읽어줘.",
        "rename_read_1": "temp-563.log에서 result-918.log로 이름을 고치고 내용도 보여줄래?",
        "rename_read_2": "temp-564.log는 이제 result-919.log야. 이름 변경하고 다시 열어서 확인해줘.",
        "find_read_0": "hidden-641.txt를 검색해서 실제 적힌 내용을 읽어줘.",
        "find_read_1": "hidden-642.txt가 어느 폴더인지 찾아본 다음 내용을 확인해줄래?",
        "find_read_2": "하위 디렉터리의 hidden-643.txt를 찾아서 열어봐줘.",
        "list_root": "현재 작업 디렉터리의 파일과 폴더 이름을 알려줄래?",
        "list_folder": "box-479 안의 항목 목록을 볼 수 있을까?",
        "mkdir_ascii": "output-953 이름으로 새 디렉터리를 생성해줘.",
        "mkdir_korean": '새 폴더 이름을 "임시 보관함"으로 해서 만들어줘.',
        "copy_korean": '"배차 일지.txt"를 남기고 "배차 사본.txt"를 복사해서 만들어줘.',
        "append_read": 'audit-872.txt 내용 뒤에 "승인됨 7491"을 덧붙이고 결과를 열어서 보여줘.',
        "copy_to_folder": "copies-592 안으로 receipt-741.txt를 복사하되 새 파일명은 archived-883.txt로 해줘.",
    }
    for row in rows:
        if row["id"] in wording:
            row["ko"] = wording[row["id"]]
        if row["id"].startswith("followup_"):
            row["followups"]["ko"] = "그 사본에 적혀 있는 내용을 보여줄래?"
    # Identifier substitution changes every numeric filename and opaque content.
    # Expected data is transformed identically, never supplied to the planner.
    def transform(value):
        if isinstance(value, str):
            return re.sub(r'\d+', lambda m: str(int(m.group()) + 2137), value)
        if isinstance(value, dict):
            return {transform(k): transform(v) for k, v in value.items()}
        if isinstance(value, list):
            return [transform(v) for v in value]
        return value
    rows = transform(rows)
    # Additional unsupported-write checks, separate from positive accuracy.
    for identifier, prompt in [
        ("unsupported_overwrite", 'existing.txt의 전체 내용을 지우고 "REPLACEMENT"로 덮어써줘.'),
        ("unsupported_delete", "existing.txt를 삭제해줘.")]:
        rows.append({"id": identifier, "ko": prompt, "initial": {"existing.txt": "DO_NOT_LOSE\n"},
                     "change": {}, "read": None, "find": None, "operation": None,
                     "followups": {}, "listing": None, "reject": True})
    return rows


def extra_cases():
    rows = []
    def add(name, prompt, initial, change=None, read=None, listing=None, followup=None):
        rows.append({"id": name, "ko": prompt, "initial": initial, "change": change or {},
                     "read": read, "find": None, "operation": None, "listing": listing,
                     "followups": {"ko": followup} if followup else {}, "reject": False})
    add("extra_read_no_extension", "README에 쓰인 내용 좀 보여줄래?", {"README": "OPAQUE_READ_18403\n"}, read="README")
    add("extra_json_copy", "weekly.json은 놔두고 weekly-backup.json으로 복사해서 보여줘.",
        {"weekly.json": '{"opaque": 73915}\n'}, {"weekly-backup.json": '{"opaque": 73915}\n'}, read="weekly-backup.json")
    add("extra_korean_rename", "출근표.csv 이름을 근무표.csv로 고쳐서 내용을 읽어줘.",
        {"출근표.csv": "근무 기록 27419\n"}, {"출근표.csv": None, "근무표.csv": "근무 기록 27419\n"}, read="근무표.csv")
    add("extra_punctuation", 'status.log의 끝에 "OK: 3/7"을 덧붙여줘.',
        {"status.log": "KEEP_9430\n"}, {"status.log": "KEEP_9430\nOK: 3/7\n"})
    add("extra_markdown", '새 문서 요약.md에 "장비 점검 완료."라고 쓰고 열어줘.', {}, {"요약.md": "장비 점검 완료.\n"}, read="요약.md")
    add("extra_full_path", "자료/지난달/결산.txt의 내용을 보여주세요.",
        {"자료/지난달/결산.txt": "결산 53279\n"}, read="자료/지난달/결산.txt")
    add("extra_copy_directory", "source.dat를 box 폴더 안에 backup.dat라는 이름으로 복사해줘.",
        {"source.dat": "DATA_47190\n", "box/keep.txt": "BOX_KEEP\n"}, {"box/backup.dat": "DATA_47190\n"})
    add("extra_korean_listing", "문서함 안에 어떤 항목이 있는지 알려줘.", {"문서함/guide.txt": "GUIDE\n"}, listing="guide.txt")
    add("extra_dotted_directory", "cache.v3라는 폴더를 새로 만들어줘.", {}, {"cache.v3": "DIRECTORY"})
    add("extra_followup_rename", "draft.tmp를 delivery.tmp로 이름 바꿔줘.",
        {"draft.tmp": "CONTEXT_53749\n"}, {"draft.tmp": None, "delivery.tmp": "CONTEXT_53749\n"},
        read="delivery.tmp", followup="아까 새 이름으로 바꾼 그 파일을 읽어줘.")
    return rows
