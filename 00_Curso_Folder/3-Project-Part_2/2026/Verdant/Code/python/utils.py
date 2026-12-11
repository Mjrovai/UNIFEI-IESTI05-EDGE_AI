"""Shared helpers: configuration loading, logging and small numeric utilities.

The App runs inside the Arduino App Lab Python container on the UNO Q. To keep
start-up deterministic (and to survive a board without network access, where
``pip install -r requirements.txt`` would fail), this module only uses the
Python standard library. ``config.yaml`` is therefore parsed by ``load_config``
below instead of PyYAML.

Supported YAML subset (everything this project needs):
    * comments with ``#`` (also after a value, unless inside quotes)
    * nested mappings, 2-space indentation
    * scalar lists written as ``- item``
    * strings (bare or quoted), ints, floats, booleans, ``null``
Lists of mappings are intentionally rejected with a clear error message.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Iterable

LOGGER_NAME = "verdant"

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def setup_logging(level: str = "INFO") -> logging.Logger:
    """Configure the process-wide logger and return it.

    App Lab captures stdout, so a single stream handler with a compact format
    is enough; the timestamp makes latency investigations much easier.
    """
    logger = logging.getLogger(LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    return logger


def get_logger(suffix: str = "") -> logging.Logger:
    """Return a child logger, e.g. ``get_logger("inference")``."""
    base = logging.getLogger(LOGGER_NAME)
    return base.getChild(suffix) if suffix else base


# ---------------------------------------------------------------------------
# Minimal YAML loader
# ---------------------------------------------------------------------------

_KEY_RE = re.compile(r"^(?P<key>[A-Za-z0-9_.\-/]+)\s*:\s*(?P<value>.*)$")


def _strip_comment(text: str) -> str:
    """Remove a trailing ``#`` comment while preserving quoted ``#``."""
    out = []
    quote = ""
    for ch in text:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            continue
        if ch == "#":
            break
        out.append(ch)
    return "".join(out).rstrip()


def _parse_scalar(raw: str) -> Any:
    """Convert a YAML scalar token into a Python value."""
    text = raw.strip()
    if not text:
        return None
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    lowered = text.lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    if lowered in ("null", "none", "~"):
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def parse_yaml_subset(text: str) -> dict:
    """Parse the YAML subset documented in the module docstring."""
    root: dict = {}
    # Each entry is (indent, container dict). The container of the line being
    # processed is the innermost entry with a smaller indent.
    stack: list[tuple[int, dict]] = [(-1, root)]
    # Maps id(placeholder dict) -> (parent dict, key), so a "- item" line can
    # find which key owns it regardless of indentation width.
    list_owners: dict[int, tuple[dict, str]] = {}

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        line = _strip_comment(raw_line)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        content = line.strip()

        # Pop to the innermost container that is shallower than this line.
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        current = stack[-1][1]

        if content == "-" or content.startswith("- "):
            item = content[1:].strip()
            owner = list_owners.get(id(current))
            if owner is None or owner[0] is not current:
                raise ValueError(
                    f"config line {lineno}: list item without a list key: {content!r}"
                )
            _, container, key = owner
            if not isinstance(container.get(key), list):
                container[key] = []
            # Items are scalars only. A "- key: value" line (as found in Arduino
            # sketch.yaml files) is kept as the literal string, which is enough
            # for this project's configuration.
            container[key].append(_parse_scalar(item))
            continue

        match = _KEY_RE.match(content)
        if not match:
            raise ValueError(f"config line {lineno}: cannot parse {content!r}")
        key = match.group("key")
        rest = match.group("value").strip()

        if rest == "":
            # Opens a nested mapping; converted to a list if children are "- ".
            child: dict = {}
            current[key] = child
            stack.append((indent, child))
            list_owners[id(child)] = (child, current, key)
        else:
            current[key] = _parse_scalar(rest)

    return root


def load_config(path: str | os.PathLike) -> dict:
    """Load ``config.yaml`` into a nested ``dict``.

    Falls back to JSON if the file is JSON, which keeps tests simple.
    """
    path = str(path)
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    stripped = text.lstrip()
    if stripped.startswith("{"):
        return json.loads(text)
    return parse_yaml_subset(text)


def config_get(config: dict, dotted: str, default: Any = None) -> Any:
    """Read ``a.b.c`` from a nested dict, returning ``default`` when absent."""
    node: Any = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------


def clamp(value: float, low: float, high: float) -> float:
    """Clamp ``value`` into ``[low, high]``; NaN maps to ``low``."""
    if value != value:  # NaN
        return low
    return max(low, min(high, value))


def is_finite(value: Any) -> bool:
    """True when ``value`` is a finite number (rejects None/NaN/inf/strings)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and abs(number) != float("inf")


def round_or_none(value: Any, digits: int = 2) -> float | None:
    """Round a finite number, otherwise return ``None`` (JSON-safe)."""
    return round(float(value), digits) if is_finite(value) else None


def monotonic_ms() -> float:
    """Milliseconds from a monotonic clock (safe across NTP steps)."""
    return time.monotonic() * 1000.0


def iso_now(tz_offset_hours: float = -3.0) -> str:
    """ISO-8601 timestamp in local time without external dependencies."""
    seconds = time.time() + tz_offset_hours * 3600.0
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds))


def mean(values: Iterable[float]) -> float | None:
    """Arithmetic mean of the finite values, or ``None`` when empty."""
    clean = [float(v) for v in values if is_finite(v)]
    return sum(clean) / len(clean) if clean else None


def ensure_dir(path: str) -> str:
    """Create ``path`` (and parents) if missing; return it."""
    if path:
        os.makedirs(path, exist_ok=True)
    return path


def to_json(payload: Any) -> str:
    """Compact JSON used for the Bridge transport (no spaces, no NaN)."""
    return json.dumps(payload, separators=(",", ":"), default=str, allow_nan=False)


def from_json(text: Any) -> Any:
    """Parse JSON coming from the Bridge, tolerating bytes / already-parsed data."""
    if isinstance(text, (dict, list)):
        return text
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8", errors="replace")
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None

# ---------------------------------------------------------------------------
# Contrato numerico do Bridge (MCU <-> MPU)
#
# O RouterBridge nao transporta std::string em nenhuma direcao, entao a
# telemetria chega como 8 floats e os eventos como 1 inteiro.
#
#   telemetry: t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault
#   event:     1 boot | 2 advice_request | 3 mode_local | 4 mode_auto
# ---------------------------------------------------------------------------
TELEMETRY_ORDER = ("t_aht", "rh_aht", "t_bmp", "p_hpa", "t_dht", "rh_dht", "mode", "fault")

MODES = {0: "auto", 1: "local"}
FAULTS = {0: "", 1: "i2c_error", 2: "aht20_offline"}

EVENTS = {1: "boot", 2: "advice_request", 3: "mode_local", 4: "mode_auto"}


def telemetry_to_dict(values: Sequence[Any]) -> dict[str, Any]:
    """Converte os 8 números do Bridge em um dicionário de observação.

    Tolerante a payloads curtos (firmware antigo): campos ausentes ficam com
    ``None`` e o sistema os trata como sensor indisponível.
    """
    numbers = list(values or [])
    if len(numbers) < len(TELEMETRY_ORDER):
        numbers.extend([None] * (len(TELEMETRY_ORDER) - len(numbers)))

    payload: dict[str, Any] = {}
    for index, field in enumerate(TELEMETRY_ORDER):
        payload[field] = numbers[index]

    payload["mode"] = MODES.get(_as_int(payload.get("mode")), "auto")
    payload["fault"] = FAULTS.get(_as_int(payload.get("fault")), "")
    return payload


def event_to_dict(code: Any) -> dict[str, Any]:
    """Converte o código de evento em um quadro de evento."""
    number = _as_int(code)
    name = EVENTS.get(number, "")
    if name == "mode_local":
        return {"event": "mode_change", "mode": "local"}
    if name == "mode_auto":
        return {"event": "mode_change", "mode": "auto"}
    if name:
        return {"event": name}
    return {"event": "unknown", "code": number}


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
