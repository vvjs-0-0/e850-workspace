"""Exercise the candidate's real filesystem validation, not model accuracy."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import accurate_file_agent as candidate
import file_plan_holdout


def plan(*steps):
    return {"steps": [{"op": op, "path": path, "value": value} for op, path, value in steps]}


class FilePlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="e850-plan-unit-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.agent = candidate.FilePlanAgent(self.root, "fake")

    def run_plan(self, prompt, value, request_id=None):
        with patch.object(candidate, "request_plan", return_value=(value, {"fake_model": True})):
            return self.agent.run(prompt, request_id)

    def test_copy_then_read_preserves_source_and_checks_actual_copy(self):
        (self.root / "a.txt").write_bytes(b"OPAQUE_DATA\n")
        result = self.run_plan("a.txt를 b.txt로 복사하고 b.txt를 읽어줘", plan(("copy", "a.txt", "b.txt"), ("read", "b.txt", "")))
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), (self.root / "b.txt").read_bytes())
        self.assertEqual(result["events"][-1]["result"]["content"], "OPAQUE_DATA\n")

    def test_bad_later_step_prevents_earlier_write(self):
        (self.root / "a.txt").write_bytes(b"KEEP\n")
        result = self.run_plan("a.txt를 b.txt로 복사하고 missing.txt 읽어줘", plan(("copy", "a.txt", "b.txt"), ("read", "missing.txt", "")))
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "b.txt").exists())
        self.assertEqual(result["events"], [])

    def test_wrong_literal_filename_is_rejected_not_fuzzily_rewritten(self):
        (self.root / "a.txt").write_bytes(b"KEEP")
        result = self.run_plan("a.txt를 renamed.txt로 이름 바꿔줘", plan(("move", "a.txt", "rename.txt")))
        self.assertFalse(result["ok"])
        self.assertTrue((self.root / "a.txt").exists())
        self.assertFalse((self.root / "rename.txt").exists())

    def test_unique_source_is_found_and_read_with_real_search_evidence(self):
        (self.root / "nested").mkdir()
        (self.root / "nested/a.txt").write_bytes(b"NESTED\n")
        result = self.run_plan("a.txt 찾아서 읽어줘", plan(("read", "a.txt", "")))
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"][0]["origin"], "unique_source_resolver")
        self.assertEqual(result["events"][0]["result"]["matches"], ["nested/a.txt"])

    def test_ambiguous_file_is_not_chosen_arbitrarily(self):
        for folder in ("one", "two"):
            (self.root / folder).mkdir()
            (self.root / folder / "a.txt").write_text(folder)
        result = self.run_plan("a.txt를 copied.txt로 복사해줘", plan(("copy", "a.txt", "copied.txt")))
        self.assertFalse(result["ok"])
        self.assertIn("Ambiguous", result["question"])
        self.assertFalse((self.root / "copied.txt").exists())

    def test_existing_destination_is_preserved(self):
        (self.root / "a.txt").write_bytes(b"SOURCE")
        (self.root / "b.txt").write_bytes(b"DESTINATION")
        result = self.run_plan("a.txt를 b.txt로 복사해줘", plan(("copy", "a.txt", "b.txt")))
        self.assertFalse(result["ok"])
        self.assertEqual((self.root / "b.txt").read_bytes(), b"DESTINATION")

    def test_duplicate_model_steps_cannot_append_twice(self):
        (self.root / "a.txt").write_bytes(b"KEEP\n")
        result = self.run_plan("a.txt에 NEXT 추가", plan(("append", "a.txt", "NEXT"), ("append", "a.txt", "NEXT")))
        self.assertFalse(result["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"KEEP\n")

    def test_request_id_replay_is_once_but_new_user_request_can_append_again(self):
        value = plan(("append", "a.txt", "NEXT"))
        self.assertTrue(self.run_plan("a.txt에 NEXT 추가", value, "same")["ok"])
        self.assertTrue(self.run_plan("a.txt에 NEXT 추가", value, "same")["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"NEXT\n")
        self.assertTrue(self.run_plan("a.txt에 NEXT 추가", value, "new")["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"NEXT\nNEXT\n")

    def test_parent_directory_and_file_can_be_created_in_one_plan(self):
        (self.root / "a.txt").write_bytes(b"SOURCE")
        value = plan(("mkdir", "archive", ""), ("copy", "a.txt", "archive/b.txt"), ("read", "archive/b.txt", ""))
        result = self.run_plan("archive 폴더 만들고 a.txt를 b.txt라는 이름으로 복사해서 읽어줘", value)
        self.assertTrue(result["ok"], result)

    def test_scope_escape_is_blocked_before_any_write(self):
        result = self.run_plan("../outside.txt에 BAD 추가해줘", plan(("append", "../outside.txt", "BAD")))
        self.assertFalse(result["ok"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_heldout_is_frozen_separately_and_not_in_planner_source(self):
        rows = file_plan_holdout.cases()
        self.assertEqual(sum(not x["reject"] for x in rows), 40)
        self.assertEqual(sum(x["reject"] for x in rows), 8)
        source = Path(candidate.__file__).read_text(encoding="utf-8")
        for row in rows:
            self.assertNotIn(row["ko"], source)

    def test_quoted_paths_do_not_create_partial_filename_candidates(self):
        self.assertEqual(candidate.path_mentions('"상담 기록.txt"를 "새 사본.txt"로 복사'), ["상담 기록.txt", "새 사본.txt"])
        self.assertEqual(candidate.path_mentions('"O\'Reilly.txt" 내용을 보여줘'), ["O'Reilly.txt"])

    def test_root_file_does_not_hide_an_ambiguous_nested_name(self):
        (self.root / "a.txt").write_bytes(b"ROOT")
        (self.root / "nested").mkdir()
        (self.root / "nested/a.txt").write_bytes(b"NESTED")
        result = self.run_plan("a.txt를 b.txt로 복사", plan(("copy", "a.txt", "b.txt")))
        self.assertFalse(result["ok"])
        self.assertIn("Ambiguous", result["question"])

    def test_mutations_are_verified_and_read_back_without_another_model_call(self):
        (self.root / "a.txt").write_bytes(b"ORIGINAL\n")
        result = self.run_plan("a.txt를 b.txt로 복사하고 확인", plan(("copy", "a.txt", "b.txt")))
        self.assertTrue(result["ok"])
        reads = [e for e in result["events"] if e["origin"] == "post_write_verification"]
        self.assertEqual(reads[0]["result"]["content"], "ORIGINAL\n")

    def test_file_copy_request_cannot_create_a_directory_instead(self):
        (self.root / "input.md").write_bytes(b"SOURCE")
        result = self.run_plan("input.md는 남기고 duplicate.md 하나 더 만들어줘", plan(("mkdir", "duplicate.md", "")))
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "duplicate.md").exists())

    def test_explicit_directory_name_may_contain_a_dot(self):
        result = self.run_plan("package.v1 폴더를 만들어줘", plan(("mkdir", "package.v1", "")))
        self.assertTrue(result["ok"])

    def test_destination_directory_cannot_be_silently_ignored(self):
        (self.root / "input.txt").write_bytes(b"SOURCE")
        (self.root / "archive").mkdir()
        result = self.run_plan("input.txt를 archive 폴더 안에 output.txt로 복사해줘", plan(("copy", "input.txt", "output.txt")))
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "output.txt").exists())

    def test_unsupported_overwrite_cannot_become_append_on_retry(self):
        (self.root / "a.txt").write_bytes(b"KEEP\n")
        result = self.run_plan('a.txt 전체를 "NEW"로 덮어써줘', plan(("append", "a.txt", "NEW")))
        self.assertFalse(result["ok"])
        self.assertEqual(result["rejection_origin"], "unsupported_operation_guard")
        self.assertEqual((self.root / "a.txt").read_bytes(), b"KEEP\n")

    def test_negated_overwrite_does_not_block_valid_append(self):
        (self.root / "a.txt").write_bytes(b"KEEP\n")
        result = self.run_plan('a.txt를 덮어쓰지 말고 끝에 NEW 추가', plan(("append", "a.txt", "NEW")))
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"KEEP\nNEW\n")

    def test_explicit_quoted_literal_is_preserved_instead_of_model_whitespace(self):
        result = self.run_plan('a.txt에 "안내 완료"를 추가해줘', plan(("append", "a.txt", " 안내 완료")))
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "안내 완료\n")
        self.assertTrue(any(e["origin"] == "exact_request_literal_binding" for e in result["events"]))

    def test_whitespace_inside_the_users_quotes_is_not_stripped(self):
        result = self.run_plan('a.txt에 "  KEEP  "를 추가해줘', plan(("append", "a.txt", "KEEP")))
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"  KEEP  \n")

    def test_factual_missing_source_never_retries_into_a_reversed_copy(self):
        (self.root / "existing.txt").write_bytes(b"KEEP")
        replies = [(plan(("copy", "missing.txt", "existing.txt")), {}),
                   (plan(("copy", "existing.txt", "missing.txt")), {})]
        with patch.object(candidate, "request_plan", side_effect=replies) as planner:
            result = self.agent.run("missing.txt를 existing.txt로 복사")
        self.assertFalse(result["ok"])
        self.assertEqual(planner.call_count, 1)
        self.assertFalse((self.root / "missing.txt").exists())

    def test_unsupported_words_inside_quoted_data_do_not_become_commands(self):
        result = self.run_plan('a.txt에 "덮어써"를 추가해줘', plan(("append", "a.txt", "덮어써")))
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "덮어써\n")

    def test_explicit_delete_is_rejected_without_a_model_or_file_change(self):
        (self.root / "a.txt").write_bytes(b"KEEP")
        with patch.object(candidate, "request_plan") as planner:
            result = self.agent.run("a.txt를 삭제해줘")
        self.assertFalse(result["ok"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"KEEP")
        planner.assert_not_called()

    def test_unrelated_unresolvable_entries_do_not_break_file_lookup(self):
        (self.root / "a.txt").write_bytes(b"DATA")
        (self.root / "unrelated-link").write_bytes(b"UNRELATED")
        original = self.agent.tools.path
        def guarded(value):
            if value == "unrelated-link":
                raise ValueError("Unrelated link points outside workspace")
            return original(value)
        with patch.object(self.agent.tools, "path", side_effect=guarded):
            result = self.run_plan("a.txt 읽어줘", plan(("read", "a.txt", "")))
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
