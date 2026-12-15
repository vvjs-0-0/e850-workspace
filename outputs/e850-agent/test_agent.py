"""Integration checks for tool results and the multi-turn chat protocol."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import agent


class AgentIntegrationTests(unittest.TestCase):
    def test_find_read_edit_and_failed_edit_preserves_file(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "WORKDIR", Path(folder)):
            agent.execute("write_file", {"path": "nested/메모.txt", "content": "테스트\n녹음 준비\n"})
            found = agent.execute("file_glob_search", {"directory": ".", "pattern": "*.txt"})
            self.assertEqual(len(found["matches"]), 1)
            self.assertIn("2: 녹음 준비", agent.execute("read_file", {"path": found["matches"][0]})["text"])
            self.assertIn("error", agent.execute("edit_file", {"path": "nested/메모.txt", "old_text": "없는 문장", "new_text": "변경"}))
            self.assertEqual((Path(folder) / "nested/메모.txt").read_text(encoding="utf-8"), "테스트\n녹음 준비\n")
            self.assertTrue(agent.execute("edit_file", {"path": "nested/메모.txt", "old_text": "준비", "new_text": "완료"})["edited"])

    def test_shell_error_and_unknown_tool_are_not_success(self):
        result = agent.execute("exec_shell_command", {"command": "exit 7"})
        self.assertEqual(result["exit_code"], 7)
        self.assertFalse(result["timed_out"])
        self.assertIn("error", agent.execute("invented_tool", {}))

    def test_model_receives_real_result_and_correct_tool_call_id(self):
        seen = []

        def model(_endpoint, messages):
            seen.append(json.loads(json.dumps(messages)))
            if len(seen) == 1:
                return {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "test-42", "type": "function", "function": {
                        "name": "read_file", "arguments": '{"path":"note.txt"}'}}]}
            return {"role": "assistant", "content": "파일 내용은 확인됨이야."}

        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "WORKDIR", Path(folder)):
            (Path(folder) / "note.txt").write_text("확인됨", encoding="utf-8")
            with patch.object(agent, "complete", side_effect=model), contextlib.redirect_stdout(io.StringIO()):
                result = agent.run_turn("note.txt 읽어 줘", "http://unused")
        self.assertIn("확인됨", result)
        self.assertEqual(seen[1][-1]["tool_call_id"], "test-42")
        self.assertEqual(json.loads(seen[1][-1]["content"])["text"], "1: 확인됨")

    def test_malformed_model_arguments_return_error_without_execution(self):
        responses = iter([
            {"role": "assistant", "tool_calls": [{"id": "bad", "type": "function",
              "function": {"name": "exec_shell_command", "arguments": "{"}}]},
            {"role": "assistant", "content": "요청 형식 오류"},
        ])
        with patch.object(agent, "complete", side_effect=lambda *_: next(responses)), \
             patch.object(agent, "exec_shell_command") as shell, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(agent.run_turn("test", "http://unused"), "요청 형식 오류")
            shell.assert_not_called()


    def test_install_check_has_no_tool_schema_and_small_output_limit(self):
        observed = []

        def fake_open(request, timeout):
            observed.append((json.loads(request.data), timeout))
            return io.BytesIO(b'{"choices":[{"message":{"role":"assistant","content":"OK"}}]}')

        with patch.object(agent.urllib.request, "urlopen", side_effect=fake_open), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            agent.check_model("http://unused")
        payload, timeout = observed[0]
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["max_tokens"], 8)
        self.assertEqual(len(payload["messages"]), 1)
        self.assertEqual(timeout, 120)

    def test_default_profile_uses_typed_tools(self):
        self.assertEqual([t["function"]["name"] for t in agent.TOOLS], ["get_system_status", "find_and_read_file", "exec_shell_command"])
        self.assertEqual(len(agent.FULL_TOOLS), 7)

    def test_file_lookup_reads_contents_instead_of_only_returning_name(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "WORKDIR", Path(folder)):
            target = Path(folder) / "nested/note.txt"
            target.parent.mkdir()
            target.write_text("READ_OK\nsecond\n", encoding="utf-8")
            result = agent.find_and_read_file("note.txt", line_count=1)
        self.assertIn("READ_OK", result["display_text"])
        self.assertNotIn("second", result["display_text"])

    def test_status_direct_result_requires_one_model_call(self):
        response = {"role": "assistant", "tool_calls": [{"id": "status-1", "type": "function",
                    "function": {"name": "get_system_status", "arguments": "{}"}}]}
        with patch.object(agent, "complete", return_value=response) as model, \
             patch.object(agent, "execute", return_value={"display_text": "RAM 1100MB 사용, 디스크 8% 사용"}), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            answer = agent.run_turn("메모리와 디스크 확인", "http://unused")
        self.assertEqual(model.call_count, 1)
        self.assertIn("1100", answer)
        self.assertIn("8%", answer)

    def test_linux_status_distinguishes_total_used_and_available_memory(self):
        memory = "MemTotal: 4194304 kB\nMemAvailable: 1048576 kB\nMemFree: 524288 kB\n"
        disk = SimpleNamespace(total=64 * 1073741824, used=24 * 1073741824, free=40 * 1073741824)
        with patch.object(agent, "os", SimpleNamespace(name="posix")), \
             patch.object(agent, "Path") as path, patch.object(agent.shutil, "disk_usage", return_value=disk):
            path.return_value.read_text.return_value = memory
            status = agent.get_system_status()
        self.assertEqual(status["memory_total_mb"], 4096)
        self.assertEqual(status["memory_used_mb"], 3072)
        self.assertEqual(status["memory_available_mb"], 1024)
        self.assertEqual(status["disk_used_gb"], 24)
        self.assertIn("4096MB 중 약 3072MB", status["display_text"])

    def test_truncated_model_answer_is_reported(self):
        raw = {"choices": [{"finish_reason": "length", "message": {
            "role": "assistant", "content": "디스크 사용량은 8%이며 메모리"}}]}
        errors = io.StringIO()
        with patch.object(agent.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(raw).encode())), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            agent.run_turn("상태 확인", "http://unused")
        self.assertIn("출력 제한으로 답변이 잘렸어", errors.getvalue())

    def test_fast_planner_has_no_native_tool_description_payload(self):
        observed = []
        def fake_open(request, timeout):
            observed.append(json.loads(request.data))
            response = {"choices": [{"finish_reason": "stop", "message": {"content": '{"a":"status","p":""}'}}]}
            return io.BytesIO(json.dumps(response).encode())
        with patch.object(agent.urllib.request, "urlopen", side_effect=fake_open), contextlib.redirect_stderr(io.StringIO()):
            action, _ = agent.plan_action("메모리와 디스크 사용량", "http://unused")
        self.assertEqual(action["a"], "status")
        self.assertNotIn("tools", observed[0])
        self.assertTrue(observed[0]["cache_prompt"])
        self.assertEqual(observed[0]["response_format"]["type"], "json_schema")

    def test_repeated_fast_status_measures_again_instead_of_caching_output(self):
        with patch.object(agent, "plan_action", return_value=({"a": "status", "p": ""}, {})), \
             patch.object(agent, "execute", side_effect=[{"display_text": "used 100"}, {"display_text": "used 101"}]) as execute, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            first = agent.run_fast_turn("상태 확인", "http://unused")
            second = agent.run_fast_turn("상태 확인", "http://unused")
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(first, "used 100")
        self.assertEqual(second, "used 101")

    def test_invalid_or_truncated_fast_plan_cannot_execute(self):
        cases = [
            {"content": '{"a":"delete","p":"anything"}', "_finish_reason": "stop"},
            {"content": '{"a":"sh","p":"exit 0","unexpected":1}', "_finish_reason": "stop"},
            {"content": '{"a":"sh","p":"exit 0"}', "_finish_reason": "length"},
        ]
        for response in cases:
            with patch.object(agent, "post_chat", return_value=response), patch.object(agent, "execute") as execute:
                with self.assertRaises((ValueError, RuntimeError)):
                    agent.run_fast_turn("test", "http://unused")
                execute.assert_not_called()

    def test_fast_shell_failure_is_preserved(self):
        with patch.object(agent, "plan_action", return_value=({"a": "sh", "p": "exit 7"}, {})), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            answer = agent.run_fast_turn("명령 실행", "http://unused")
        self.assertEqual(json.loads(answer)["exit_code"], 7)

    def test_file_analysis_falls_back_without_running_action_twice(self):
        with patch.object(agent, "plan_action", return_value=({"a": "read", "p": "note.txt"}, {})), \
             patch.object(agent, "run_turn", return_value="summary") as slower, patch.object(agent, "execute") as execute:
            answer = agent.run_fast_turn("note.txt를 요약해 줘", "http://unused")
        self.assertEqual(answer, "summary")
        slower.assert_called_once()
        execute.assert_not_called()

    def test_reported_todo_request_overrides_wrong_status_choice(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "WORKDIR", Path(folder)):
            target = Path(folder) / "nested/todo.txt"
            target.parent.mkdir()
            target.write_text("마이크 확인\n녹음 테스트\n", encoding="utf-8")
            original = agent.execute
            with patch.object(agent, "plan_action", return_value=({"a": "status", "p": ""}, {})), \
                 patch.object(agent, "execute", wraps=original) as execute, \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                answer = agent.run_fast_turn("todo.txt 파일을 찾아서 읽어 줘.", "http://unused",
                                           [{"role": "user", "content": "note.txt 파일 읽기"}])
            execute.assert_called_once_with("find_and_read_file", {"filename": "todo.txt"})
            self.assertIn("마이크 확인", answer)
            self.assertIn("녹음 테스트", answer)

    def test_literal_filename_is_preserved_instead_of_model_invented_path(self):
        result = agent.ground_action("'/tmp/회의 메모.txt' 파일을 읽어 줘.", {"a": "read", "p": "note.txt"})
        self.assertEqual(result, {"a": "read", "p": "/tmp/회의 메모.txt"})

    def test_read_guard_does_not_override_writing_or_explicit_shell_commands(self):
        prompts = ["todo.txt 파일에 새 내용을 써 줘.", "todo.txt 파일을 읽고 수정해 줘.",
                   "echo E850_WRITE_OK > created.txt 명령 실행", "note.txt와 todo.txt를 읽어 줘."]
        for prompt in prompts:
            self.assertIsNone(agent.explicit_read_filename(prompt))

    def test_unrelated_status_choice_cannot_run(self):
        with patch.object(agent, "plan_action", return_value=({"a": "status", "p": ""}, {})), \
             patch.object(agent, "execute") as execute:
            with self.assertRaises(ValueError):
                agent.run_fast_turn("현재 폴더 목록을 보여 줘.", "http://unused")
            execute.assert_not_called()

    def test_reported_create_and_append_keep_redirection_despite_model_omission(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "WORKDIR", Path(folder)):
            for operator, marker in [(">", "E850_CREATED_REGRESSION"), (">>", "E850_APPENDED_REGRESSION")]:
                command = f"echo {marker} {operator} created.txt"
                trace = {}
                with patch.object(agent, "plan_action", return_value=({"a": "sh", "p": f"echo {marker}"}, {})), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    result = agent.run_fast_turn(command + " 명령 실행", "http://unused", trace=trace)
                self.assertEqual(json.loads(result)["exit_code"], 0)
                self.assertEqual(trace["raw_action"]["p"], f"echo {marker}")
                self.assertEqual(trace["action"]["p"], command)
                self.assertTrue(trace["corrected"])
            text = (Path(folder) / "created.txt").read_text(encoding="utf-8")
            self.assertIn("E850_CREATED_REGRESSION", text)
            self.assertIn("E850_APPENDED_REGRESSION", text)

    def test_literal_shell_quotes_and_operators_are_not_rewritten(self):
        for command in ['echo "hello world" > "new file.txt"', 'echo OK >> append.txt',
                        'printf "%s\\n" "메모리 설명" | cat', 'cp a.txt b.txt && ls -l b.txt']:
            self.assertEqual(agent.explicit_shell_command(command + " 명령 실행"), command)
        self.assertIsNone(agent.explicit_shell_command('"echo hi 명령 실행"이라는 문장을 읽어 줘.'))
        self.assertIsNone(agent.explicit_shell_command('다음 문장을 설명해 줘: echo hi 명령 실행'))
        self.assertIsNone(agent.explicit_shell_command('echo hi\n명령 실행'))

    def test_literal_command_does_not_become_history_or_analysis_request(self):
        with patch.object(agent, "plan_action", return_value=({"a": "other", "p": ""}, {})), \
             patch.object(agent, "execute", return_value={"exit_code": 0, "output": "이거 설명"}) as execute, \
             patch.object(agent, "run_turn") as slower, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            agent.run_fast_turn('echo "이거 설명" 명령 실행', "http://unused", [{"role": "user", "content": "prior"}])
        execute.assert_called_once_with("exec_shell_command", {"command": 'echo "이거 설명"'})
        slower.assert_not_called()


if __name__ == "__main__":
    unittest.main()
