"""Validate the benchmark harness using a fake planner and real fixture operations."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent


def fixture_planner(prompt, _endpoint):
    # This is a test double, never an advertised model benchmark result.
    if prompt.endswith(" 명령 실행"):
        return {"a": "sh", "p": prompt[:-len(" 명령 실행")]}, {"prompt_tokens": 1}
    filename = agent.explicit_read_filename(prompt)
    if filename:
        return {"a": "read", "p": filename}, {"prompt_tokens": 1}
    return {"a": "status", "p": ""}, {"prompt_tokens": 1}


class BenchmarkHarnessTests(unittest.TestCase):
    def test_full_suite_checks_real_fixture_side_effects_and_saves_reports(self):
        previous_dir, previous_timeout = agent.WORKDIR, agent.REQUEST_TIMEOUT

        def wrong_todo(prompt, endpoint):
            if prompt.startswith("todo.txt "):
                return {"a": "status", "p": ""}, {}
            return fixture_planner(prompt, endpoint)

        with patch.object(agent, "plan_action", side_effect=wrong_todo), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report = agent.run_benchmark("http://fake-planner")
        self.assertGreaterEqual(len(report["results"]), 25)
        self.assertEqual(report["summary"]["failed"], 0,
                         [(item["id"], item.get("error"), item.get("trace", {}).get("result"))
                          for item in report["results"] if item["status"] == "FAIL"])
        self.assertEqual(report["summary"]["skipped"], 0)
        self.assertGreaterEqual(report["summary"]["corrected"], 1)
        folder = Path(report["working_directory"])
        saved = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["summary"], report["summary"])
        self.assertTrue((folder / "report.txt").is_file())
        self.assertTrue((folder / "renamed.txt").is_file())
        self.assertFalse((folder / "copied.txt").exists())
        self.assertEqual(agent.WORKDIR, previous_dir)
        self.assertEqual(agent.REQUEST_TIMEOUT, previous_timeout)

    def test_fake_success_cannot_pass_file_creation_test(self):
        original = agent.execute

        def no_write(name, arguments):
            command = arguments.get("command", "")
            if name == "exec_shell_command" and "> created.txt" in command and ">>" not in command:
                return {"exit_code": 0, "timed_out": False, "output": "done"}
            return original(name, arguments)

        with patch.object(agent, "plan_action", side_effect=fixture_planner), \
             patch.object(agent, "execute", side_effect=no_write), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report = agent.run_benchmark("http://fake-planner")
        by_id = {item["id"]: item for item in report["results"]}
        self.assertEqual(by_id["create"]["status"], "FAIL")
        self.assertEqual(by_id["read_created"]["status"], "SKIP")
        self.assertIn("create", by_id["read_created"]["error"])

    def test_benchmark_blocks_commands_and_reads_outside_its_fixture(self):
        with tempfile.TemporaryDirectory(prefix="e850-benchmark-") as folder, patch.object(agent, "WORKDIR", Path(folder)):
            root = Path(folder)
            with self.assertRaises(ValueError):
                agent.guard_benchmark_action({"tool": "exec_shell_command", "command": "echo OK"}, root,
                                             "exec_shell_command", {"command": "echo OK; echo BAD > ../escape.txt"})
            with self.assertRaises(ValueError):
                agent.guard_benchmark_action({"tool": "find_and_read_file", "filename": "note.txt"}, root,
                                             "find_and_read_file", {"filename": "../outside.txt"})
            self.assertEqual(list(root.iterdir()), [])

    def test_budget_exhaustion_reports_skips_and_restores_settings(self):
        previous_dir, previous_timeout = agent.WORKDIR, agent.REQUEST_TIMEOUT
        ticks = iter(range(0, 100000, 100))
        with patch.object(agent.time, "monotonic", side_effect=lambda: next(ticks)), \
             patch.object(agent, "plan_action") as planner, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report = agent.run_benchmark("http://fake-planner", total_budget=1)
        self.assertEqual(report["summary"]["passed"], 0)
        self.assertEqual(report["summary"]["skipped"], len(report["results"]))
        planner.assert_not_called()
        self.assertEqual(agent.WORKDIR, previous_dir)
        self.assertEqual(agent.REQUEST_TIMEOUT, previous_timeout)

    def test_classification_and_corrected_execution_scores_are_separate(self):
        results = [{"status": "PASS", "elapsed_seconds": 2.5, "expected_action": "read",
                    "trace": {"raw_action": {"a": "status", "p": ""}, "corrected": True}}]
        summary = agent.benchmark_summary(results)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["raw_classification_matched"], 0)
        self.assertEqual(summary["corrected"], 1)

    def test_interruption_keeps_partial_report_and_restores_directory(self):
        previous_dir, previous_timeout = agent.WORKDIR, agent.REQUEST_TIMEOUT
        with patch.object(agent, "plan_action", side_effect=KeyboardInterrupt), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report = agent.run_benchmark("http://fake-planner")
        self.assertTrue(report["interrupted"])
        saved = json.loads((Path(report["working_directory"]) / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["interrupted"])
        self.assertEqual(agent.WORKDIR, previous_dir)
        self.assertEqual(agent.REQUEST_TIMEOUT, previous_timeout)

    def test_cli_one_line_dispatch_and_exit_codes(self):
        for failed, skipped, interrupted, expected in [(0, 0, False, 0), (1, 0, False, 1), (0, 1, False, 1), (1, 0, True, 130)]:
            report = {"summary": {"failed": failed, "skipped": skipped}, "interrupted": interrupted}
            with patch.object(agent.sys, "argv", ["e850-agent", "--benchmark"]), \
                 patch.object(agent, "WORKDIR", agent.WORKDIR), \
                 patch.object(agent, "run_benchmark", return_value=report) as benchmark:
                with self.assertRaises(SystemExit) as result:
                    agent.main()
                self.assertEqual(result.exception.code, expected)
                benchmark.assert_called_once()

    def test_bad_shell_quoting_does_not_break_summary_report(self):
        results = [{"status": "FAIL", "elapsed_seconds": 1, "expected_action": "sh", "expected_parameter": "echo OK",
                    "trace": {"raw_action": {"a": "sh", "p": "echo '"}}}]
        summary = agent.benchmark_summary(results)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["raw_action_arguments_matched"], 0)

    def natural_oracle_run(self, execute=None):
        factory = agent.natural_benchmark_cases
        choices = {}
        def cases(root):
            items = factory(root)
            for case in items:
                choices[case["prompt"]] = {"a": case["action"], "p": case.get("filename", case.get("command", ""))}
            return items
        with patch.object(agent, "natural_benchmark_cases", side_effect=cases), \
             patch.object(agent, "plan_action", side_effect=lambda p, e: (choices[p], {})), \
             patch.object(agent, "execute", side_effect=execute or agent.execute), \
             patch.object(agent, "ground_action", side_effect=AssertionError("Natural benchmark must not ground requests")), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return agent.run_benchmark("http://fake-planner", natural=True)

    def test_natural_suite_has_no_literal_commands_and_verifies_real_changes(self):
        report = self.natural_oracle_run()
        self.assertEqual(len(report["results"]), 15)
        self.assertEqual(report["summary"]["passed"], 15,
                         [(i["id"], i.get("error")) for i in report["results"] if i["status"] != "PASS"])
        self.assertFalse(report["request_grounding_enabled"])
        self.assertEqual(report["suite"], "natural")
        self.assertEqual(report["summary"]["corrected"], 0)
        for item in report["results"]:
            self.assertIsNone(agent.explicit_shell_command(item["prompt"]))
        root = Path(report["working_directory"])
        self.assertEqual((root / "note.txt").read_bytes(), (root / "backup.txt").read_bytes())
        self.assertFalse((root / "rename-source.txt").exists())
        self.assertTrue((root / "renamed.txt").is_file())

    def test_natural_suite_rejects_claimed_copy_success_without_copy(self):
        original = agent.execute
        def fake(name, args):
            if "backup.txt" in args.get("command", ""):
                return {"exit_code": 0, "timed_out": False, "output": "copied"}
            return original(name, args)
        report = self.natural_oracle_run(fake)
        by_id = {i["id"]: i for i in report["results"]}
        self.assertEqual(by_id["natural_copy"]["status"], "FAIL")
        self.assertEqual(by_id["natural_read_copy"]["status"], "SKIP")

    def test_natural_benchmark_does_not_correct_bad_model_selection(self):
        with patch.object(agent, "plan_action", return_value=({"a": "status", "p": ""}, {})), \
             patch.object(agent, "execute") as execute, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report = agent.run_benchmark("http://fake-planner", natural=True)
        self.assertEqual(report["summary"]["passed"], 0)
        self.assertEqual(report["summary"]["corrected"], 0)
        self.assertGreater(report["summary"]["execution_blocked"], 0)
        execute.assert_not_called()

    def test_natural_guard_accepts_documented_equivalent_and_blocks_escape(self):
        with tempfile.TemporaryDirectory(prefix="e850-benchmark-") as folder, patch.object(agent, "WORKDIR", Path(folder)):
            root = Path(folder)
            case = next(c for c in agent.natural_benchmark_cases(root) if c["id"] == "natural_copy")
            agent.guard_benchmark_action(case, root, case["tool"], {"command": case["accepted_commands"][-1]})
            for command in [case["command"] + " & echo bad", 'cp note.txt ../backup.txt',
                            'cp "$(echo note.txt)" backup.txt', 'copy note.txt %TEMP%/backup.txt']:
                with self.assertRaises(ValueError):
                    agent.guard_benchmark_action(case, root, case["tool"], {"command": command})

    def test_natural_cli_dispatch(self):
        report = {"summary": {"failed": 0, "skipped": 0}, "interrupted": False}
        with patch.object(agent.sys, "argv", ["e850-agent", "--benchmark-natural"]), \
             patch.object(agent, "run_benchmark", return_value=report) as benchmark:
            with self.assertRaises(SystemExit) as result:
                agent.main()
            self.assertEqual(result.exception.code, 0)
            self.assertTrue(benchmark.call_args.kwargs["natural"])


if __name__ == "__main__":
    unittest.main()
