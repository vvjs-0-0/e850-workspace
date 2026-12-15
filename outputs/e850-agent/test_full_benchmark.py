from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from e850_files_hybrid import Session
import full_benchmark
import hybrid_benchmark


class FullBenchmarkTests(unittest.TestCase):
    def test_sampling_rate_is_compared_by_value_and_unit(self):
        step = full_benchmark.Turn("샘플링 레이트는?", rate_hz=48000)
        for answer in ("48000 Hz", "48,000 Hz", "48 kHz", "48킬로헤르츠"):
            self.assertFalse(full_benchmark.check_turn(step, True, answer, []))
        self.assertTrue(full_benchmark.check_turn(step, True, "16,000 Hz", []))

    def test_report_persists_and_counts_verified_fast_work_and_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            selected = tuple(case for case in full_benchmark.cases() if case.name in {"local-append", "outside-workspace"})

            def unexpected_model(*_):
                self.fail("local cases must not call a model")

            with patch("full_benchmark.cases", return_value=selected), patch("full_benchmark.report_directory", return_value=output):
                summary = full_benchmark.run(Session, unexpected_model, progress=lambda _: None)
            report, = output.glob("*/report.json")
            self.assertIn('"model_calls": 0', summary)
            formatted = hybrid_benchmark.format_saved_report(report, roots={output.resolve()})
            self.assertIn("정상 요청 완료: 1/1", formatted)
            self.assertIn("예상대로 거절: 1/1", formatted)
            self.assertIn("즉시 처리: 1/1", formatted)

    def test_success_message_without_actual_copy_fails(self):
        class FalseSuccess:
            def __init__(self, _root, **_options):
                pass

            def turn(self, _prompt):
                return True, "복사 완료: reserve.csv"

        with tempfile.TemporaryDirectory() as directory:
            case = next(case for case in full_benchmark.cases() if case.name == "copy")
            row = full_benchmark.run_case(Path(directory), case, FalseSuccess, None, progress=lambda _: None)
            self.assertFalse(row["passed"])
            self.assertIn("root/reserve.csv", " ".join(row["errors"]))


if __name__ == "__main__":
    unittest.main()
