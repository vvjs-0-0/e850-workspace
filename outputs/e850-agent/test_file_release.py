"""Release integration checks; model accuracy is measured by smoke_file_release."""
import ast
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent
import accurate_file_agent
import file_agent_cli
import prepare


class FileReleaseTests(unittest.TestCase):
    def test_file_cli_uses_existing_heartbeat_transport_and_board_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(file_agent_cli, "FilePlanAgent") as model:
                session = file_agent_cli.FileSession(Path(folder), "http://board", transport=agent.post_chat)
                model.assert_called_once_with(Path(folder), "http://board", model_alias="e850-qwen", transport=agent.post_chat)

    def test_native_transport_preserves_tools_usage_and_exact_alias(self):
        captured = []
        def transport(endpoint, payload):
            captured.append(payload)
            return {"role": "assistant", "content": None,
                    "tool_calls": [{"id": "1", "function": {"name": "read_file", "arguments": '{"path":"note.txt"}'}}],
                    "_finish_reason": "tool_calls", "_usage": {"prompt_tokens": 20}}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "note.txt").write_text("DATA")
            plan, response = accurate_file_agent.request_plan("note.txt를 읽어줘", "http://board", root=Path(folder),
                model_alias="board-model", transport=transport)
        self.assertEqual(plan["steps"], [{"op": "read", "path": "note.txt", "value": ""}])
        self.assertEqual(captured[0]["model"], "board-model")
        self.assertEqual(response["phases"][0]["usage"]["prompt_tokens"], 20)
        self.assertIn("tools", captured[0])

    def test_main_files_dispatch_and_reset(self):
        with patch.object(agent.sys, "argv", ["e850-agent", "--files"]), \
             patch.object(file_agent_cli, "FileSession") as session, \
             patch("builtins.input", side_effect=["/new", "/quit"]), contextlib.redirect_stdout(io.StringIO()):
            agent.main()
        session.return_value.reset.assert_called_once()

    def test_file_benchmark_exit_status_uses_all_actual_results(self):
        for passed, code in [(True, 0), (False, 1)]:
            report = {"summary": {"complete": True}, "results": [{"passed": passed}], "interrupted": False}
            with patch.object(agent.sys, "argv", ["e850-agent", "--benchmark-files"]), \
                 patch.object(file_agent_cli, "run_acceptance", return_value=report):
                with self.assertRaises(SystemExit) as result:
                    agent.main()
                self.assertEqual(result.exception.code, code)

    def test_receiver_allows_every_accurate_module_and_model(self):
        root = Path(__file__).parent
        tree = ast.parse((root / "receive.py").read_text(encoding="utf-8"))
        allowed = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == "name" and isinstance(node.comparators[0], ast.Set):
                allowed = ast.literal_eval(node.comparators[0])
                break
        self.assertIsNotNone(allowed)
        for name in [prepare.ACCURATE_MODEL, "accurate_file_agent.py", "file_operations.py", "file_test_support.py",
                     "file_plan_holdout.py", "file_plan_acceptance.py", "file_agent_cli.py"]:
            self.assertIn(name, allowed)

    def test_failed_action_is_never_rendered_as_completed(self):
        rendered = file_agent_cli.format_result({"ok": False, "question": "File not found: absent.txt", "events": []})
        self.assertIn("찾지 못했어", rendered)
        self.assertNotIn("완료", rendered)

    def test_loader_and_installer_pin_the_same_accurate_model(self):
        script = (Path(__file__).parent / "install.sh").read_text(encoding="utf-8")
        self.assertIn(prepare.ACCURATE_MODEL, script)
        self.assertIn(prepare.ACCURATE_SHA, script)
        self.assertIn("e850-agent-start --warm-files", script)
        self.assertNotIn("to-fastboot", script)


if __name__ == "__main__":
    unittest.main()
