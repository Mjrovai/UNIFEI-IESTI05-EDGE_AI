"""Helpers: configuration, logging, rule-based fallback, SQLite storage and system metrics."""
from __future__ import annotations

import glob
import json
import logging
import socket
import sqlite3
import struct
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import yaml

APP_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Reading:
    """One set of sensor values pushed by the MCU."""
    temp_c: float | None
    humidity_pct: float | None
    pressure_hpa: float | None          # sea-level pressure (see sea_level_pressure)
    standing_water: bool
    ts: float
    pressure_trend_hpa: float | None = None   # change over about the last hour

    def describe(self) -> str:
        """Compact text used in prompts (short prompts = low latency)."""
        t = f"{self.temp_c:.1f}C" if self.temp_c is not None else "unknown"
        h = f"{self.humidity_pct:.0f}%" if self.humidity_pct is not None else "unknown"
        p = f"{self.pressure_hpa:.0f}hPa" if self.pressure_hpa is not None else "unknown"
        if self.pressure_trend_hpa is not None and abs(self.pressure_trend_hpa) >= 0.5:
            word = "falling" if self.pressure_trend_hpa < 0 else "rising"
            p += f" ({word} {abs(self.pressure_trend_hpa):.1f} in 1h)"
        return (f"temp={t}, humidity={h}, pressure={p}, "
                f"standing water={'yes' if self.standing_water else 'no'}")


def sea_level_pressure(station_hpa: float, altitude_m: float) -> float:
    """Barometric formula: the sensor reads station pressure, which is ~100 hPa lower
    at 850 m (Itajubá). Weather rules of thumb (e.g. < 1005 hPa = rain) use sea level."""
    return station_hpa / (1 - altitude_m / 44330.0) ** 5.255


# ---------- configuration and logging ----------

def load_config(path: Path | None = None) -> dict[str, Any]:
    with open(path or APP_ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(log_file: str) -> logging.Logger:
    path = APP_ROOT / log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(path)],
    )
    return logging.getLogger("monitor")


def host_gateway() -> str:
    """IP of the host as seen from the App Lab container (llama-server runs on the host)."""
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if p[1] == "00000000" and int(p[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
    except (OSError, IndexError, ValueError):
        pass
    return "127.0.0.1"


def llm_base_url(cfg: dict[str, Any]) -> str:
    base = cfg["llm"]["base_url"]
    if base == "auto":
        return f"http://{host_gateway()}:{cfg['llm']['port']}"
    return base.rstrip("/")


# ---------- rule-based fallback ----------

def rule_based_risk(r: Reading, cfg: dict[str, Any]) -> str:
    """Same thresholds as the MCU watchdog: used when the model fails."""
    fb = cfg["fallback"]
    hot_humid = (r.temp_c is not None and r.humidity_pct is not None
                 and r.temp_c >= fb["hot_c"] and r.humidity_pct >= fb["humid_pct"])
    if r.standing_water and hot_humid:
        return "high"
    if r.standing_water or hot_humid:
        return "medium"
    return "low"


def risk_facts(r: Reading, cfg: dict[str, Any]) -> str:
    """Threshold facts computed by code, so the model does not have to compare numbers.

    The 0.8B model read thresholds poorly in evaluation v1 (56 % accuracy: it called
    28 C / 80 % "cool and dry"). Code is exact at comparisons; the model then only
    combines the facts and explains them.
    """
    fb = cfg["fallback"]

    def yn(v: bool | None) -> str:
        return "unknown" if v is None else ("yes" if v else "no")

    hot = None if r.temp_c is None else r.temp_c >= fb["hot_c"]
    humid = None if r.humidity_pct is None else r.humidity_pct >= fb["humid_pct"]
    rain = None
    if r.pressure_hpa is not None:
        rain = r.pressure_hpa < fb["low_pressure_hpa"] or (r.pressure_trend_hpa or 0) <= -1.0
    return (f"hot={yn(hot)}, humid={yn(humid)}, "
            f"standing water={yn(r.standing_water)}, rain likely={yn(rain)}")


def prompt_text(r: Reading, cfg: dict[str, Any]) -> str:
    """The user message sent to the model: the reading, plus the facts if enabled."""
    text = r.describe()
    if cfg["prompts"].get("include_facts", True):
        text += " | facts: " + risk_facts(r, cfg)
    return text


def significant_change(old: Reading | None, new: Reading, cfg: dict[str, Any]) -> bool:
    if old is None:
        return True
    lp = cfg["loop"]
    def delta(a, b):
        return abs(a - b) if a is not None and b is not None else 0.0
    return (old.standing_water != new.standing_water
            or delta(old.temp_c, new.temp_c) >= lp["change_temp_c"]
            or delta(old.humidity_pct, new.humidity_pct) >= lp["change_humidity_pct"]
            or delta(old.pressure_hpa, new.pressure_hpa) >= lp["change_pressure_hpa"])


# ---------- system metrics ----------

def system_stats() -> dict[str, float | None]:
    """Memory used (MB) and SoC temperature (C) read from the host /proc and /sys."""
    mem_used = None
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":")
                info[k] = int(v.split()[0])
        mem_used = round((info["MemTotal"] - info["MemAvailable"]) / 1024, 1)
    except (OSError, KeyError, ValueError):
        pass
    temps = []
    for zone in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            temps.append(int(Path(zone).read_text().strip()) / 1000)
        except (OSError, ValueError):
            continue
    return {"mem_used_mb": mem_used, "soc_temp_c": round(max(temps), 1) if temps else None}


# ---------- storage ----------

class DataStore:
    """SQLite log of readings, verdicts (with performance metrics) and user commands."""

    def __init__(self, db_file: str):
        path = APP_ROOT / db_file
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS readings (
                ts REAL, temp_c REAL, humidity_pct REAL, pressure_hpa REAL,
                pressure_trend_hpa REAL, standing_water INTEGER);
            CREATE TABLE IF NOT EXISTS verdicts (
                ts REAL, reading TEXT, risk TEXT, reason TEXT, source TEXT,
                latency_s REAL, prompt_tokens INTEGER, prompt_tps REAL,
                gen_tokens INTEGER, gen_tps REAL, mem_used_mb REAL, soc_temp_c REAL);
            CREATE TABLE IF NOT EXISTS commands (
                ts REAL, kind TEXT, input TEXT, output TEXT, latency_s REAL);
        """)

    def add_reading(self, r: Reading) -> None:
        with self.lock:
            self.con.execute("INSERT INTO readings VALUES (?,?,?,?,?,?)",
                             (r.ts, r.temp_c, r.humidity_pct, r.pressure_hpa,
                              r.pressure_trend_hpa, int(r.standing_water)))
            self.con.commit()

    def add_verdict(self, r: Reading, v: dict[str, Any]) -> None:
        with self.lock:
            self.con.execute(
                "INSERT INTO verdicts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), json.dumps(asdict(r)), v["risk"], v["reason"], v["source"],
                 v.get("latency_s"), v.get("prompt_tokens"), v.get("prompt_tps"),
                 v.get("gen_tokens"), v.get("gen_tps"), v.get("mem_used_mb"), v.get("soc_temp_c")))
            self.con.commit()

    def add_command(self, kind: str, text_in: str, text_out: str, latency_s: float) -> None:
        with self.lock:
            self.con.execute("INSERT INTO commands VALUES (?,?,?,?,?)",
                             (time.time(), kind, text_in, text_out, latency_s))
            self.con.commit()

    def recent(self, table: str, limit: int = 20) -> list[dict[str, Any]]:
        if table not in ("readings", "verdicts", "commands"):
            raise ValueError(table)
        with self.lock:
            cur = self.con.execute(f"SELECT * FROM {table} ORDER BY ts DESC LIMIT ?", (limit,))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def model_averages(self) -> dict[str, Any]:
        with self.lock:
            row = self.con.execute(
                "SELECT COUNT(*), AVG(latency_s), AVG(prompt_tps), AVG(gen_tps), "
                "SUM(source='fallback') FROM verdicts WHERE source != 'manual'").fetchone()
        n, lat, ptps, gtps, fb = row
        r = lambda x: round(x, 2) if x is not None else None
        return {"verdicts": n, "avg_latency_s": r(lat), "avg_prompt_tps": r(ptps),
                "avg_gen_tps": r(gtps), "fallbacks": fb or 0}
