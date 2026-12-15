import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from e850_files_hybrid import Session
from hybrid_benchmark import format_saved_report, run as run_benchmark, write_report


def model_tool(name, arguments=None):
    return {"choices": [{"message": {"tool_calls": [{"function": {"name": name, "arguments": arguments or {}}}]},
                         "finish_reason": "tool_calls"}]}


class HybridSessionTests(unittest.TestCase):
    def test_recent_recordings_use_real_save_times_and_spoken_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            board = Path(directory).resolve()
            storage = board / "var/lib/e850-headset-recorder"
            storage.mkdir(parents=True)
            for name, timestamp in (("old.wav", 100), ("new.wav", 200), ("ongoing.wav.part", 300)):
                path = storage / name
                path.write_bytes(b"FAKE_WAV")
                os.utime(path, (timestamp, timestamp))
            (board / "sample.wav").write_bytes(b"SAMPLE")
            (board / "note.txt").write_bytes(b"FIRST")
            (storage / "note.txt").write_bytes(b"SECOND")
            complete = unittest.mock.Mock(side_effect=[model_tool("discover", {"kind": "recording", "limit": 2, "open": False}),
                                                        model_tool("open_item", {"number": 2})])
            session = Session(board, search_root=board, completion=complete)
            ok, text = session.turn("헤드셋으로 만든 음성 중 방금 것 두 개만 보여 줄래?")
            self.assertTrue(ok)
            self.assertEqual(session.search.matches, [storage / "new.wav", storage / "old.wav"])
            self.assertNotIn("ongoing", text)
            self.assertNotIn("sample", text)
            self.assertTrue(session.turn("note.txt 파일 찾아줘")[0])
            self.assertIn("SECOND", session.turn("두 번째 파일 읽어줘")[1])
            self.assertEqual(complete.call_count, 2)

    def test_bash_advice_uses_the_text_model_without_file_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def complete(payload, port):
                self.assertEqual(port, 18088)
                self.assertEqual(payload["model"], "e850-analysis")
                self.assertNotIn("exec_shell_command", {tool["function"]["name"] for tool in payload["tools"]})
                self.assertIn("파일 목록", payload["messages"][-1]["content"])
                return {"choices": [{"message": {"content": "`ls -lh`는 파일 목록과 크기를 보여 줘."}, "finish_reason": "stop"}]}

            ok, answer = Session(root, completion=complete).turn("파일 목록을 보는 bash 명령어 알려줘")
            self.assertTrue(ok)
            self.assertIn("ls -lh", answer)
            self.assertEqual(list(root.iterdir()), [])

    def test_unsupported_model_tool_cannot_modify_a_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = Session(root, completion=lambda *_: model_tool("run_shell", {"command": "touch bad.txt"}))
            with self.assertRaises(ValueError):
                client.turn("터미널에서 뭔가 실행해 줘")
            self.assertEqual(list(root.iterdir()), [])

    def test_discovery_does_not_display_ordinary_file_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "meeting-agenda.txt").write_text("VISIBLE_ONLY_AFTER_OPEN", encoding="utf-8")
            complete = unittest.mock.Mock(side_effect=[model_tool("discover", {"kind": "file", "name": "agenda", "open": True}),
                                                        model_tool("open_item", {"number": 1})])
            client = Session(root, search_root=root, completion=complete)
            ok, output = client.turn("이름에 agenda 들어간 자료가 어디에 있어?")
            self.assertTrue(ok)
            self.assertIn("meeting-agenda.txt", output)
            self.assertNotIn("VISIBLE_ONLY_AFTER_OPEN", output)
            self.assertIn("VISIBLE_ONLY_AFTER_OPEN", client.turn("맨 처음 결과를 열어줘")[1])

    def test_numbered_open_summarizes_large_reports_and_previews_other_text(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            case_dir = temp / "e850-natural-hybrid-331legrq"
            case_dir.mkdir()
            report = case_dir / "report.json"
            write_report(report, [{"id": "done", "rejection": False, "passed": True, "seconds": 2.1,
                                  "replies": [{"detail": "X" * 20000}]}], 1)
            self.assertGreater(report.stat().st_size, 16384)
            (case_dir / "big.log").write_bytes(b"a" * 16383 + "한글 이후".encode())
            local = Session(temp, search_root=temp, completion=lambda *_: self.fail("numbered read used the PC"))
            with patch("hybrid_benchmark.tempfile.gettempdir", return_value=directory):
                self.assertTrue(local.turn("report.json 파일 찾아줘")[0])
                ok, summary = local.turn("1번 읽어줘")
                self.assertTrue(ok)
                self.assertIn("정상 요청 완료: 1/1", summary)
                self.assertNotIn("X" * 10, summary)
                self.assertTrue(local.turn("big.log 파일 찾아줘")[0])
                ok, preview = local.turn("1번 읽어줘")
                self.assertTrue(ok)
                self.assertIn("16 KiB 미리보기", preview)
                self.assertTrue(preview.endswith("a" * 16383))

    def test_benchmark_report_survives_removing_temporary_fixtures(self):
        with tempfile.TemporaryDirectory() as directory:
            saved = Path(directory) / "saved"
            case = {"id": "read", "ko": "note.txt 읽어 줘", "initial": {"note.txt": "saved output\n"},
                    "change": {}, "read": "note.txt", "find": None, "operation": None, "followups": {}}
            with patch("hybrid_benchmark.report_directory", return_value=saved), \
                    patch("hybrid_benchmark.cases", return_value=[case]), \
                    patch("hybrid_benchmark.extra_cases", return_value=[]):
                with tempfile.TemporaryDirectory() as scratch, \
                        patch("hybrid_benchmark.tempfile.gettempdir", return_value=scratch):
                    run_benchmark(Session, progress=lambda _line: None)
                self.assertIn("정상 요청 완료: 1/1", format_saved_report())
                self.assertEqual(len(list(saved.glob("*/report.json"))), 1)

    def test_board_search_and_numbered_read_with_workspace_separation(self):
        with tempfile.TemporaryDirectory() as directory:
            board = Path(directory).resolve()
            workdir = board / "root"
            disk = board / "mnt/usb"
            virtual = board / "proc"
            for folder in (workdir, disk, virtual):
                folder.mkdir(parents=True, exist_ok=True)
            (workdir / "local.txt").write_text("LOCAL", encoding="utf-8")
            (disk / "todo.txt").write_text("USB_DATA", encoding="utf-8")
            (virtual / "todo.txt").write_text("VIRTUAL_SHOULD_NOT_MATCH", encoding="utf-8")
            (disk / "recording.wav").write_bytes(b"RIFF\0")
            (disk / "log [1].txt").write_text("LITERAL", encoding="utf-8")
            client = Session(workdir, search_root=board, completion=lambda *_: self.fail("local search must skip the PC"))
            self.assertTrue(client.turn("local.txt 파일을 찾아서 읽어 줘")[0])
            ok, results = client.turn("보드 전체에서 todo.txt 찾아줘")
            self.assertTrue(ok)
            self.assertIn(str(disk / "todo.txt"), results)
            self.assertNotIn(str(virtual / "todo.txt"), results)
            self.assertIn("USB_DATA", client.turn("1번 읽어줘")[1])
            self.assertIn("USB_DATA", client.turn("todo.txt 찾아서 읽어줘")[1])
            self.assertFalse(client.turn('todo.txt에 "WRITE" 추가해줘')[0])
            self.assertEqual((disk / "todo.txt").read_text(encoding="utf-8"), "USB_DATA")
            self.assertIn("recording.wav", client.turn("/찾기 *.wav")[1])
            with self.assertRaises(ValueError):
                client.turn("1번 읽어줘")
            self.assertIn("LITERAL", client.turn('"log [1].txt" 찾아서 읽어줘')[1])

    def test_report_command_reads_saved_results_without_widening_file_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            bench = temp / "e850-natural-hybrid-6ladl6sj"
            bench.mkdir()
            report = bench / "report.json"
            write_report(report, [{"id": "miss", "rejection": False, "passed": False, "seconds": 2.0,
                                  "prompts": ["note.txt 이름을 바꿔줘"], "replies": [{"question": "새 이름 필요"}]}], 1)
            outside = temp / "report.json"
            outside.write_bytes(report.read_bytes())
            session = Session(bench, completion=lambda *_: self.fail("report read must not call the model"))
            with patch("hybrid_benchmark.tempfile.gettempdir", return_value=directory):
                for command in ("/보고서", f"/보고서 {report}", f'"{report.as_posix()}" 출력해줘'):
                    ok, text = session.turn(command)
                    self.assertTrue(ok)
                    self.assertIn("정상 요청 완료: 0/1", text)
                    self.assertIn("새 이름 필요", text)
                with self.assertRaises(ValueError):
                    session.turn(f"/보고서 {outside}")

    def test_clear_commands_skip_model_and_analysis_uses_last_actual_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "logs").mkdir()
            source = root / "logs/audio.log"
            source.write_bytes(b"CARD_OK\n")
            session = Session(root)
            with patch("e850_files_hybrid.ask_pc", return_value=("카드 등록 성공", False, False)) as ask, \
                    patch("e850_files_hybrid.pc_completion", return_value=model_tool("analyze_file")) as plan:
                self.assertTrue(session.turn("audio.log 읽어 줘")[0])
                self.assertFalse(session.turn("absent.log를 읽어 줘")[0])
                ask.assert_not_called()
                plan.assert_not_called()
                ok, message = session.turn("이 로그 요약해 줘")
                self.assertTrue(ok)
                self.assertIn("카드 등록 성공", message)
                ask.assert_called_once_with("logs/audio.log", "CARD_OK\n", "이 로그 요약해 줘", 18088)
                self.assertEqual(source.read_bytes(), b"CARD_OK\n")

    def test_pc_plan_uses_file_tools_and_board_verifies_the_rename(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "draft.txt").write_bytes(b"BOARD_DATA\n")

            def complete(payload, port):
                self.assertEqual(port, 18089)
                self.assertEqual(payload["model"], "e850-file-plan")
                self.assertNotIn("exec_shell_command", {tool["function"]["name"] for tool in payload["tools"]})
                self.assertNotIn("BOARD_DATA", str(payload))
                function = {"name": "move_file", "arguments": '{"source":"draft.txt","destination":"final.txt"}'}
                return {"choices": [{"message": {"tool_calls": [{"function": function}]}, "finish_reason": "tool_calls"}]}

            session = Session(root, completion=complete)
            result = session.file_request("draft.txt의 새 이름은 final.txt로 정했어. 이름 바꿔줘.")
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["route"], "pc_plan")
            self.assertFalse((root / "draft.txt").exists())
            self.assertEqual((root / "final.txt").read_bytes(), b"BOARD_DATA\n")
            self.assertEqual(session.last_read, "final.txt")

    def test_analysis_checks_path_before_model_call(self):
        with tempfile.TemporaryDirectory() as folder, patch("e850_files_hybrid.ask_pc") as ask, \
                patch("e850_files_hybrid.pc_completion", return_value=model_tool("analyze_file")):
            root = Path(folder)
            (root / "logs").mkdir()
            (root / "same.log").write_bytes(b"ONE\n")
            (root / "logs/same.log").write_bytes(b"TWO\n")
            session = Session(root)
            for prompt in ("/분석 same.log", "/분석 ../outside.txt", "이 로그 분석해 줘"):
                with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                    session.turn(prompt)
            ask.assert_not_called()
