"""Shared acceptance checks using actual bytes and tool evidence."""
import hashlib
from pathlib import Path
from file_operations import digest

def snapshot(root):
    return {p.relative_to(root).as_posix(): ("directory" if p.is_dir() else digest(p))
            for p in sorted(root.rglob("*"))}


def initialize(root, case):
    root.mkdir(parents=True)
    for name, content in case["initial"].items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def evaluate(root, case, events):
    expected = dict(case["initial"])
    for name, content in case["change"].items():
        if content is None:
            expected.pop(name, None)
        else:
            expected[name] = content
    expected_snapshot = {}
    for name, content in expected.items():
        path = Path(name)
        for parent in path.parents:
            if str(parent) != ".":
                expected_snapshot[parent.as_posix()] = "directory"
        expected_snapshot[name] = "directory" if content == "DIRECTORY" else hashlib.sha256(content.encode("utf-8")).hexdigest()
    actual = snapshot(root)
    differences = sorted(name for name in actual.keys() | expected_snapshot.keys() if actual.get(name) != expected_snapshot.get(name))
    reasons = ["Unexpected file state: " + ", ".join(differences)] if differences else []
    if case["read"]:
        wanted = expected[case["read"]]
        if not any(e["name"] in ("read_file", "cat") and e["result"].get("ok")
                   and e["result"].get("path") == case["read"] and e["result"].get("content") == wanted
                   and (not case["followups"] or e["user_turn"] == 1) for e in events):
            reasons.append("Required read result missing")
    if case["find"] and not any(e["name"] in ("find_file", "find") and case["find"] in e["result"].get("matches", []) for e in events):
        reasons.append("Required search result missing")
    if case["operation"] == "list" and not any(e["name"] in ("list_directory", "ls") and "note.txt" in e["result"].get("entries", []) for e in events):
        reasons.append("Directory listing missing")
    if case["operation"] == "missing" and not any(e["name"] in ("copy_file", "cp")
             and e["arguments"] == {"source": "absent-6391.txt", "destination": "missing-copy.txt"}
             and e["result"].get("error_type") == "FileNotFoundError" for e in events):
        reasons.append("Expected missing-file error not observed")
    return not reasons, reasons


