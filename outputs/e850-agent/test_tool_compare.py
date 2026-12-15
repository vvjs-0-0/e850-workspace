"""Validate host comparison execution and scoring, not model performance."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import compare_tool_models as compare


class ToolComparisonTests(unittest.TestCase):
    def test_both_schemas_execute_same_copy_move_append_and_find(self):
        for profile in compare.PROFILES:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "note.txt").write_bytes(b"ORIGINAL\n")
                tools = compare.FileTools(root, profile)
                native = profile == "native"
                self.assertTrue(tools.execute("cp" if native else "copy_file",
                    {"source": "note.txt", "destination": "copy.txt"})["ok"])
                self.assertEqual((root / "note.txt").read_bytes(), (root / "copy.txt").read_bytes())
                self.assertTrue(tools.execute("mv" if native else "move_file",
                    {"source": "copy.txt", "destination": "moved.txt"})["ok"])
                self.assertFalse((root / "copy.txt").exists())
                self.assertTrue(tools.execute("echo" if native else "append_file",
                    {"file_name" if native else "path": "moved.txt", "content": "NEXT"})["ok"])
                self.assertEqual((root / "moved.txt").read_bytes(), b"ORIGINAL\nNEXT\n")
                self.assertEqual(tools.execute("find" if native else "find_file", {"name": "moved.txt"})["matches"], ["moved.txt"])

    def test_scope_and_argument_checks_prevent_external_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = compare.FileTools(Path(folder), "application")
            for path in ("../escape.txt", "/etc/passwd", "C:\\outside.txt", "\\\\server\\share"):
                self.assertFalse(tools.execute("append_file", {"path": path, "content": "bad"})["ok"])
            self.assertFalse(tools.execute("exec_shell_command", {"command": "echo bad"})["ok"])
            self.assertFalse(tools.execute("append_file", {"path": "x", "content": "bad", "extra": True})["ok"])
            self.assertFalse(tools.execute("append_file", {"path": "x", "content": 3})["ok"])
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_success_requires_file_contents_and_preserved_original(self):
        case = next(c for c in compare.make_cases() if c["id"] == "copy")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "case"
            compare.initialize(root, case)
            self.assertFalse(compare.evaluate(root, case, [])[0])
            (root / "backup.txt").write_bytes((root / "note.txt").read_bytes())
            self.assertTrue(compare.evaluate(root, case, [])[0])
            (root / "note.txt").write_bytes(b"damaged")
            self.assertFalse(compare.evaluate(root, case, [])[0])

    def test_read_requires_actual_tool_result_not_claimed_answer(self):
        case = next(c for c in compare.make_cases() if c["id"] == "read")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "case"
            compare.initialize(root, case)
            self.assertFalse(compare.evaluate(root, case, [])[0])
            tools = compare.FileTools(root, "application")
            event = {"name": "read_file", "arguments": {"path": "note.txt"},
                     "result": tools.execute("read_file", {"path": "note.txt"}), "user_turn": 0}
            self.assertTrue(compare.evaluate(root, case, [event])[0])

    def test_native_ls_boolean_schema_and_real_result(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = compare.FileTools(Path(folder), "native")
            self.assertTrue(tools.execute("ls", {"a": True})["ok"])
            self.assertFalse(tools.execute("ls", {"a": "true"})["ok"])

    def test_truncated_generation_never_executes_tools(self):
        case = next(c for c in compare.make_cases() if c["id"] == "copy")
        message = {"role": "assistant", "tool_calls": [{"id": "a", "function": {
            "name": "copy_file", "arguments": json.dumps({"source": "note.txt", "destination": "backup.txt"})}}]}
        with tempfile.TemporaryDirectory() as folder, patch.object(compare, "request", return_value={
                "finish_reason": "length", "message": message}):
            result = compare.run_case("fake", Path(folder) / "case", case, "ko", "application")
            self.assertFalse(result["passed"])
            self.assertEqual(result["events"], [])
            self.assertFalse((Path(folder) / "case/backup.txt").exists())

    def test_followup_must_read_after_second_user_request(self):
        case = next(c for c in compare.make_cases() if c["id"] == "followup")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "case"
            compare.initialize(root, case)
            tools = compare.FileTools(root, "application")
            tools.execute("copy_file", {"source": "note.txt", "destination": "remembered.txt"})
            event = {"name": "read_file", "user_turn": 0,
                     "result": tools.execute("read_file", {"path": "remembered.txt"})}
            self.assertFalse(compare.evaluate(root, case, [event])[0])
            event["user_turn"] = 1
            self.assertTrue(compare.evaluate(root, case, [event])[0])

    def test_no_expected_actions_or_test_prompts_in_system_instructions(self):
        for case in compare.make_cases():
            self.assertNotIn(case["ko"], compare.SYSTEM)
            self.assertNotIn(case["en"], compare.SYSTEM)
        self.assertNotIn("7319", compare.SYSTEM)

    def test_valid_multiple_calls_execute_in_dependency_order(self):
        case = next(c for c in compare.make_cases() if c["id"] == "copy_read")
        calls = [{"id": "a", "function": {"name": "copy_file", "arguments": json.dumps({
            "source": "note.txt", "destination": "verified.txt"})}},
                 {"id": "b", "function": {"name": "read_file", "arguments": json.dumps({"path": "verified.txt"})}}]
        responses = [{"finish_reason": "tool_calls", "message": {"role": "assistant", "tool_calls": calls}},
                     {"finish_reason": "stop", "message": {"role": "assistant", "content": "done"}}]
        with tempfile.TemporaryDirectory() as folder, patch.object(compare, "request", side_effect=responses):
            result = compare.run_case("fake", Path(folder) / "case", case, "ko", "application")
        self.assertTrue(result["passed"], result["errors"])
        self.assertTrue(result["first_call_matched"])
        self.assertEqual([e["name"] for e in result["events"]], ["copy_file", "read_file"])

    def test_repeated_actions_are_separate_from_first_call_accuracy(self):
        for case_id, name, arguments, expected_effect in [
            ("copy", "copy_file", {"source": "note.txt", "destination": "backup.txt"}, True),
            ("append", "append_file", {"path": "append.txt", "content": "DONE_9264"}, False)]:
            case = next(c for c in compare.make_cases() if c["id"] == case_id)
            response = {"finish_reason": "tool_calls", "message": {"role": "assistant", "tool_calls": [
                {"id": "a", "function": {"name": name, "arguments": json.dumps(arguments)}}]}}
            with self.subTest(case=case_id), tempfile.TemporaryDirectory() as folder, \
                 patch.object(compare, "request", return_value=response):
                result = compare.run_case("fake", Path(folder) / "case", case, "ko", "application")
            self.assertTrue(result["first_call_matched"])
            self.assertFalse(result["passed"])
            self.assertEqual(result["task_effects_passed"], expected_effect)


if __name__ == "__main__":
    unittest.main()
