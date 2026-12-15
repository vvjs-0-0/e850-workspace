import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from e850_files_fast import run


class FastFilesTests(unittest.TestCase):
    def test_supported_commands_work_with_no_model_or_http(self):
        with tempfile.TemporaryDirectory() as folder, patch(
                "urllib.request.urlopen", side_effect=AssertionError("HTTP is forbidden in fast mode")):
            root = Path(folder)
            (root / "nested").mkdir()
            (root / "nested/todo.txt").write_bytes(b"TODO\n")
            (root / "note.txt").write_bytes(b"NOTE\n")
            for prompt, function in (
                ("todo.txt 파일을 찾아서 읽어 줘.", "read_file"),
                ("note.txt를 \"지난 회의.txt\"로 복사해 줘", "copy_file"),
                ("\"지난 회의.txt\"를 renamed.txt로 이름 바꿔 줘", "move_file"),
                ("note.txt에 \"  확인 완료  \"를 추가해 줘", "append_file"),
                ("new.txt에 \"첫 줄\"을 새로 저장해 줘", "write_file"),
                ("archive 폴더 만들어 줘", "create_directory"),
                ("archive 폴더 목록 보여 줘", "list_directory"),
                ("현재 폴더 목록 보여 줘", "list_directory"),
            ):
                with self.subTest(prompt=prompt):
                    result = run(root, prompt)
                    self.assertTrue(result["ok"], result)
                    self.assertTrue(any(event["name"] == function and event["result"]["ok"]
                                        for event in result["events"]), result)
            self.assertEqual((root / "note.txt").read_bytes(), "NOTE\n  확인 완료  \n".encode())
            self.assertEqual((root / "renamed.txt").read_bytes(), b"NOTE\n")
            self.assertFalse((root / "지난 회의.txt").exists())
            self.assertEqual((root / "new.txt").read_bytes(), "첫 줄\n".encode())

    def test_ambiguous_and_unsupported_requests_leave_files_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "sub").mkdir()
            (root / "a.txt").write_bytes(b"ROOT\n")
            (root / "sub/a.txt").write_bytes(b"SUB\n")
            for prompt in (
                "a.txt를 읽어 줘", "a.txt에 \"NO\"를 추가해 줘", "absent.txt에 \"NO\"를 추가해 줘",
                "./a.txt에 \"NO\"를 새로 저장해 줘", "./a.txt를 a.txt로 복사해 줘",
                "../a.txt를 읽어 줘", "./a.txt를 복사하지 마", "./a.txt를 삭제해 줘",
                "./a.txt를 b.txt로 복사해 주고 c.txt도 만들어 줘", "아까 그 파일을 읽어 줘",
            ):
                with self.subTest(prompt=prompt):
                    self.assertFalse(run(root, prompt)["ok"])
            self.assertEqual((root / "a.txt").read_bytes(), b"ROOT\n")
            self.assertEqual((root / "sub/a.txt").read_bytes(), b"SUB\n")
            self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob("*")),
                             ["a.txt", "sub", "sub/a.txt"])


if __name__ == "__main__":
    unittest.main()
