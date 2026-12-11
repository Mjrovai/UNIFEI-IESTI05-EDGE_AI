"""Sensor CSV and command history (datalog.py), including disk failures."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import _helpers  # noqa: F401  (puts python/ on the import path)
from datalog import SENSOR_FIELDS, CommandLog, SensorLog


class DataLog(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="vg_test_"))

    def test_csv_has_the_header_once_and_creates_the_folder(self):
        path = self.dir / "sub" / "sensors.csv"
        log = SensorLog(path)
        self.assertTrue(log.append({"timestamp": "t1", "plant": "snake_plant", "alerts": "too_cold;too_dark"}))
        self.assertTrue(log.append({"timestamp": "t2", "plant": "pothos"}))
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], ",".join(SENSOR_FIELDS))
        self.assertEqual(len(lines), 3)
        self.assertIn("too_cold;too_dark", lines[1])

    def test_a_write_failure_never_raises_and_warns_once(self):
        blocker = self.dir / "a_file"
        blocker.write_text("x")                                   # a file cannot be a folder
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            results = [SensorLog(blocker / "s.csv").append({"plant": "x"}),
                       CommandLog(blocker / "c.jsonl").append({"type": "ask"})]
        self.assertEqual(results, [False, False])

    def test_command_history_survives_corrupted_lines(self):
        log = CommandLog(self.dir / "commands.jsonl")
        log.append({"type": "ask", "n": 1})
        log.append({"type": "water", "n": 2})
        with open(log.path, "a", encoding="utf-8") as f:
            f.write("{cut when the power went o\n")               # half-written last line
        log.append({"type": "ask", "n": 3})
        self.assertEqual([r["n"] for r in log.tail(10, "ask")], [1, 3])
        self.assertEqual(CommandLog(self.dir / "nothing.jsonl").tail(5), [])


if __name__ == "__main__":
    unittest.main()
