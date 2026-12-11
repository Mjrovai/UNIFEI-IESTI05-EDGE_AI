"""Data logging for the Virtual Garden: sensor readings (CSV) and command history (JSON lines).

Logging must never break the app: every write catches OS errors, prints a single warning
and returns False. Files are rotated once (name + ".1") when they pass max_bytes, so the
board's disk cannot fill up (a reading every 30 s is about 250 KB per day).
"""
import csv
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SENSOR_FIELDS = ["timestamp", "plant", "temp_c", "air_humidity_pct", "soil_pct",
                 "ldr_adc", "light", "level", "alerts", "watered"]


def _rotate_if_big(path: Path, max_bytes: int) -> None:
    if path.exists() and path.stat().st_size > max_bytes:
        path.replace(path.with_name(path.name + ".1"))


class SensorLog:
    """One CSV row per reading, with a header. Thread-safe."""

    def __init__(self, path: Path, max_bytes: int = 5_000_000) -> None:
        self.path = Path(path)
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._warned = False

    def append(self, row: Dict[str, Any]) -> bool:
        """Write one reading. `row` uses SENSOR_FIELDS (missing keys are left empty)."""
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                _rotate_if_big(self.path, self.max_bytes)
                new_file = not self.path.exists() or self.path.stat().st_size == 0
                with open(self.path, "a", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=SENSOR_FIELDS, extrasaction="ignore")
                    if new_file:
                        w.writeheader()
                    w.writerow(row)
                return True
            except OSError as e:
                if not self._warned:
                    print(f"[datalog] cannot write {self.path}: {e} (logging disabled until it works)")
                    self._warned = True
                return False


class CommandLog:
    """Command history: one JSON object per line (questions to the agent and waterings)."""

    def __init__(self, path: Path, max_bytes: int = 5_000_000) -> None:
        self.path = Path(path)
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._warned = False

    def append(self, record: Dict[str, Any]) -> bool:
        """Write one command. A "type" ("ask" or "water") and a "t" (epoch s) are added."""
        record = {"t": round(time.time()), **record}
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                _rotate_if_big(self.path, self.max_bytes)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                return True
            except OSError as e:
                if not self._warned:
                    print(f"[datalog] cannot write {self.path}: {e} (logging disabled until it works)")
                    self._warned = True
                return False

    def tail(self, n: int, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        """Last n records (oldest first), optionally only of one type. Bad lines are skipped."""
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out: List[Dict[str, Any]] = []
        for line in lines:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and (kind is None or rec.get("type") == kind):
                out.append(rec)
        return out[-n:]


def now_iso() -> str:
    """Local time, second resolution, for the CSV."""
    return time.strftime("%Y-%m-%dT%H:%M:%S")
