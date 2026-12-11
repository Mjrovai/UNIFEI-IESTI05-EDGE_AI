"""Agronomy and climate math for the Verdant greenhouse assistant.

Everything here is a pure function of its inputs: no I/O, no clock, no global
state. That makes the domain logic exhaustively unit-testable off-device
(``tests/test_agronomy.py``), which matters because the UNO Q has no debugger
attached during a demo.

References
----------
* Saturation vapour pressure: Magnus-Tetens form as used by FAO-56 (Allen et
  al., 1998), ``es(T) = 0.6108 * exp(17.27 * T / (T + 237.3))`` in kPa.
* Vapour Pressure Deficit: ``VPD = es(T) - ea`` with ``ea = es * RH / 100``.
* Dew point: Alduchov & Eskridge (1996) coefficients (243.04 C, 17.625).
* Absolute humidity: ideal-gas form ``AH = 216.7 * ea_hPa / (T + 273.15)``.
* Heat index: Rothfusz (1990) regression, evaluated in Fahrenheit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from utils import clamp, is_finite, mean, round_or_none

# ---------------------------------------------------------------------------
# Individual psychrometric quantities
# ---------------------------------------------------------------------------


def saturation_vapor_pressure_kpa(temp_c: float) -> float:
    """Saturation vapour pressure es(T) in kPa (FAO-56 Magnus form)."""
    return 0.6108 * math.exp(17.27 * temp_c / (temp_c + 237.3))


def vapor_pressure_deficit_kpa(temp_c: float, rh_pct: float) -> float:
    """Vapour Pressure Deficit in kPa.

    VPD is the single most useful greenhouse metric: it describes how hard the
    air pulls water out of the leaves, and it combines temperature and humidity
    in one number. ``VPD <= 0`` (supersaturation) is physically impossible and
    is reported as 0.0.
    """
    rh = clamp(rh_pct, 0.0, 100.0)
    es = saturation_vapor_pressure_kpa(temp_c)
    ea = es * rh / 100.0
    return max(0.0, es - ea)


def dew_point_c(temp_c: float, rh_pct: float) -> float | None:
    """Dew point in degrees Celsius (Alduchov-Eskridge), ``None`` if undefined."""
    rh = clamp(rh_pct, 0.5, 100.0)
    ratio = math.log(rh / 100.0) + (17.625 * temp_c) / (243.04 + temp_c)
    return 243.04 * ratio / (17.625 - ratio)


def absolute_humidity_gm3(temp_c: float, rh_pct: float) -> float:
    """Absolute humidity in g/m^3, i.e. the actual mass of water in the air."""
    es_hpa = 6.112 * math.exp((17.67 * temp_c) / (temp_c + 243.5))
    return 216.7 * (es_hpa * clamp(rh_pct, 0.0, 100.0) / 100.0) / (temp_c + 273.15)


def heat_index_c(temp_c: float, rh_pct: float) -> float:
    """Apparent temperature (Rothfusz regression), only meaningful above ~27 C."""
    t = temp_c * 9.0 / 5.0 + 32.0
    r = clamp(rh_pct, 0.0, 100.0)
    hi_f = (
        -42.379
        + 2.04901523 * t
        + 10.14333127 * r
        - 0.22475541 * t * r
        - 0.00683783 * t * t
        - 0.05481717 * r * r
        + 0.00122874 * t * t * r
        + 0.00085282 * t * r * r
        - 0.00000199 * t * t * r * r
    )
    return (hi_f - 32.0) * 5.0 / 9.0


def pressure_trend(current_hpa: float, past_hpa: float | None) -> tuple[str, float | None]:
    """Classify the barometric tendency against a reference reading ~3 h ago.

    A falling barometer is the cheapest short-range weather forecast available
    to an edge device, and it is what lets the assistant warn about a storm
    before the humidity rises.

    Returns ``(label, delta_hpa)`` with label in {rising, falling, steady,
    unknown}.
    """
    if not (is_finite(current_hpa) and is_finite(past_hpa)):
        return "unknown", None
    delta = float(current_hpa) - float(past_hpa)
    if delta >= 1.0:
        return "rising", delta
    if delta <= -1.0:
        return "falling", delta
    return "steady", delta


# ---------------------------------------------------------------------------
# Sensor cross-validation
# ---------------------------------------------------------------------------


@dataclass
class SensorIssue:
    """A problem detected in the raw sensor stream."""

    code: str
    severity: str  # "info" | "warning" | "critical"
    detail: str
    actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "detail": self.detail,
            "actions": list(self.actions),
        }


def validate_sensors(observation: dict[str, Any], guard: dict[str, Any]) -> list[SensorIssue]:
    """Cross-check the redundant sensors and detect impossible readings.

    Two independent chips measure temperature on the same I2C module (AHT20 and
    BMP280). A large disagreement between them means one of them is wrong, or
    the enclosure is not well mixed; either way the decision layer must not
    trust the aggregate blindly. The optional DHT22 adds a third opinion.

    ``guard`` keys: temp_disagreement_c, rh_disagreement_pct, stale_sensor_s.
    """
    issues: list[SensorIssue] = []
    temp_tol = float(guard.get("temp_disagreement_c", 1.5))
    rh_tol = float(guard.get("rh_disagreement_pct", 8.0))

    t_aht = observation.get("t_aht")
    t_bmp = observation.get("t_bmp")
    t_dht = observation.get("t_dht")

    if not is_finite(t_aht) and not is_finite(t_bmp):
        issues.append(
            SensorIssue(
                code="no_temperature",
                severity="critical",
                detail="Neither AHT20 nor BMP280 returned a temperature reading.",
                actions=["hold_actuators", "alert_dashboard"],
            )
        )
        return issues

    if is_finite(t_aht) and is_finite(t_bmp):
        delta = abs(float(t_aht) - float(t_bmp))
        if delta > 3.0 * temp_tol:
            issues.append(
                SensorIssue(
                    code="sensor_disagreement",
                    severity="critical",
                    detail=(
                        f"AHT20 and BMP280 differ by {delta:.1f} C "
                        f"(tolerance {temp_tol:.1f} C)."
                    ),
                    actions=["trust_i2c_majority", "no_irrigation"],
                )
            )
        elif delta > temp_tol:
            issues.append(
                SensorIssue(
                    code="sensor_drift",
                    severity="warning",
                    detail=f"AHT20/BMP280 temperature delta {delta:.1f} C exceeds tolerance.",
                    actions=["average_with_weight"],
                )
            )

    if is_finite(t_dht) and is_finite(t_aht):
        delta = abs(float(t_dht) - float(t_aht))
        if delta > 3.0:
            issues.append(
                SensorIssue(
                    code="dht22_outlier",
                    severity="warning",
                    detail=f"DHT22 differs from AHT20 by {delta:.1f} C; DHT22 ignored.",
                    actions=["exclude_dht22"],
                )
            )

    rh_aht = observation.get("rh_aht")
    rh_dht = observation.get("rh_dht")
    if is_finite(rh_aht) and is_finite(rh_dht):
        delta = abs(float(rh_aht) - float(rh_dht))
        if delta > 2.0 * rh_tol:
            issues.append(
                SensorIssue(
                    code="humidity_disagreement",
                    severity="critical",
                    detail=f"Humidity sensors differ by {delta:.0f} %RH.",
                    actions=["no_irrigation"],
                )
            )
        elif delta > rh_tol:
            issues.append(
                SensorIssue(
                    code="humidity_drift",
                    severity="warning",
                    detail=f"Humidity delta {delta:.0f} %RH exceeds tolerance.",
                    actions=["average_with_weight"],
                )
            )

    p_hpa = observation.get("p_hpa")
    if is_finite(p_hpa) and not (300.0 < float(p_hpa) < 1100.0):
        issues.append(
            SensorIssue(
                code="pressure_out_of_range",
                severity="warning",
                detail=f"Barometric reading {p_hpa} hPa is outside the physical range.",
                actions=["exclude_pressure"],
            )
        )

    if observation.get("rh_aht") is None and observation.get("rh_dht") is None:
        issues.append(
            SensorIssue(
                code="missing_humidity",
                severity="warning",
                detail="No humidity reading available this cycle.",
                actions=["vpd_unavailable"],
            )
        )

    # The firmware reports its own bus-level faults ("" when healthy). This is the
    # only signal that survives a bus stuck low, where every read returns zero.
    fault = str(observation.get("fault") or observation.get("firmware_state") or "").strip()
    if fault and fault not in ("ok", "none"):
        critical = fault in ("i2c_error", "no_temperature")
        issues.append(
            SensorIssue(
                code=fault,
                severity="critical" if critical else "warning",
                detail=f"Firmware reported fault: {fault}.",
                actions=["hold_actuators", "retry_i2c"] if critical else ["degrade_sensor_set"],
            )
        )

    return issues


# ---------------------------------------------------------------------------
# Derived climate state
# ---------------------------------------------------------------------------


@dataclass
class Climate:
    """Derived climate state for one sampling cycle."""

    temp_c: float | None
    rh_pct: float | None
    pressure_hpa: float | None
    vpd_kpa: float | None
    dew_point_c: float | None
    abs_humidity_gm3: float | None
    heat_index_c: float | None
    temp_spread_c: float | None
    pressure_trend: str = "unknown"
    pressure_delta_hpa: float | None = None
    issues: list[SensorIssue] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "temp_c": round_or_none(self.temp_c, 2),
            "rh_pct": round_or_none(self.rh_pct, 1),
            "pressure_hpa": round_or_none(self.pressure_hpa, 1),
            "vpd_kpa": round_or_none(self.vpd_kpa, 3),
            "dew_point_c": round_or_none(self.dew_point_c, 2),
            "abs_humidity_gm3": round_or_none(self.abs_humidity_gm3, 2),
            "heat_index_c": round_or_none(self.heat_index_c, 2),
            "temp_spread_c": round_or_none(self.temp_spread_c, 2),
            "pressure_trend": self.pressure_trend,
            "pressure_delta_hpa": round_or_none(self.pressure_delta_hpa, 2),
            "issues": [issue.to_dict() for issue in self.issues],
            "sources": dict(self.sources),
        }


def blend_temperatures(observation: dict[str, Any]) -> tuple[float | None, float | None, dict[str, str]]:
    """Fuse the available temperature readings into one trustworthy value.

    Strategy (deliberately simple and explainable, which the report justifies):
    the two I2C chips sit on the same board and are read every cycle, so they
    are averaged when they agree; if they disagree the AHT20 wins because it is
    the lower-noise part; the optional DHT22 only contributes when both I2C
    sensors are unavailable, or when it agrees with them (then it is averaged
    in with a lower weight).
    """
    t_aht = observation.get("t_aht") if is_finite(observation.get("t_aht")) else None
    t_bmp = observation.get("t_bmp") if is_finite(observation.get("t_bmp")) else None
    t_dht = observation.get("t_dht") if is_finite(observation.get("t_dht")) else None
    sources: dict[str, str] = {}

    candidates = [t for t in (t_aht, t_bmp) if t is not None]
    if len(candidates) == 2:
        spread = abs(float(t_aht) - float(t_bmp))
        sources["temp"] = "aht20+bmp280 mean" if spread <= 1.5 else "aht20 (bmp280 outlier)"
        if spread <= 1.5:
            fused = (float(t_aht) + float(t_bmp)) / 2.0
        else:
            fused = float(t_aht)
    elif len(candidates) == 1:
        fused = float(candidates[0])
        sources["temp"] = "aht20" if t_aht is not None else "bmp280"
    elif t_dht is not None:
        fused = float(t_dht)
        sources["temp"] = "dht22 (i2c offline)"
    else:
        fused = None
        sources["temp"] = "unavailable"

    if fused is not None and t_dht is not None and sources["temp"].startswith("aht20"):
        if abs(fused - float(t_dht)) <= 2.0:
            fused = 0.75 * fused + 0.25 * float(t_dht)
            sources["temp"] += " +dht22"

    spread = None
    if t_aht is not None and t_bmp is not None:
        spread = abs(float(t_aht) - float(t_bmp))
    return fused, spread, sources


def blend_humidity(observation: dict[str, Any]) -> tuple[float | None, dict[str, str]]:
    """Fuse humidity readings (AHT20 primary, DHT22 as a sanity check)."""
    rh_aht = observation.get("rh_aht") if is_finite(observation.get("rh_aht")) else None
    rh_dht = observation.get("rh_dht") if is_finite(observation.get("rh_dht")) else None
    sources: dict[str, str] = {}
    if rh_aht is not None and rh_dht is not None and abs(float(rh_aht) - float(rh_dht)) <= 8.0:
        sources["humidity"] = "aht20+dht22 mean"
        return (0.7 * float(rh_aht) + 0.3 * float(rh_dht)), sources
    if rh_aht is not None:
        sources["humidity"] = "aht20"
        return float(rh_aht), sources
    if rh_dht is not None:
        sources["humidity"] = "dht22"
        return float(rh_dht), sources
    sources["humidity"] = "unavailable"
    return None, sources


def derive_climate(
    observation: dict[str, Any],
    pressure_reference_hpa: float | None,
    guard: dict[str, Any],
) -> Climate:
    """Build the full derived :class:`Climate` for one observation."""
    temp_c, spread, sources = blend_temperatures(observation)
    rh_pct, rh_sources = blend_humidity(observation)
    sources.update(rh_sources)

    pressure = observation.get("p_hpa")
    pressure_hpa = float(pressure) if is_finite(pressure) else None

    vpd = None
    dew = None
    abs_h = None
    heat = None
    if temp_c is not None and rh_pct is not None:
        vpd = vapor_pressure_deficit_kpa(temp_c, rh_pct)
        dew = dew_point_c(temp_c, rh_pct)
        abs_h = absolute_humidity_gm3(temp_c, rh_pct)
        heat = heat_index_c(temp_c, rh_pct) if temp_c >= 26.0 else temp_c

    trend, delta = pressure_trend(pressure_hpa, pressure_reference_hpa) if pressure_hpa else ("unknown", None)

    return Climate(
        temp_c=temp_c,
        rh_pct=rh_pct,
        pressure_hpa=pressure_hpa,
        vpd_kpa=vpd,
        dew_point_c=dew,
        abs_humidity_gm3=abs_h,
        heat_index_c=heat,
        temp_spread_c=spread,
        pressure_trend=trend,
        pressure_delta_hpa=delta,
        issues=validate_sensors(observation, guard),
        sources=sources,
    )


# ---------------------------------------------------------------------------
# Assessment against a plant profile
# ---------------------------------------------------------------------------


def band_status(value: float | None, low: float, high: float, margin: float = 0.05) -> str:
    """Classify ``value`` versus ``[low, high]`` as low/ok/high (with a dead band)."""
    if not is_finite(value):
        return "unknown"
    v = float(value)
    span = max(abs(high - low), 1e-6)
    if v < low - margin * span:
        return "low"
    if v > high + margin * span:
        return "high"
    if v < low:
        return "borderline_low"
    if v > high:
        return "borderline_high"
    return "ok"


def deviation(value: float | None, low: float, high: float) -> float:
    """Signed distance outside ``[low, high]`` normalised by the band width.

    0.0 inside the band, -1.0 a full band width below, +1.0 above.
    """
    if not is_finite(value):
        return 0.0
    v = float(value)
    span = max(high - low, 1e-6)
    if v < low:
        return (v - low) / span
    if v > high:
        return (v - high) / span
    return 0.0


def assess_climate(climate: Climate, profile: dict[str, Any]) -> dict[str, Any]:
    """Compare the derived climate with the plant profile target bands."""
    t_low = float(profile.get("temp_min", 18.0))
    t_high = float(profile.get("temp_max", 27.0))
    rh_low = float(profile.get("rh_min", 55.0))
    rh_high = float(profile.get("rh_max", 75.0))
    vpd_low = float(profile.get("vpd_min", 0.4))
    vpd_high = float(profile.get("vpd_max", 1.2))

    temp_status = band_status(climate.temp_c, t_low, t_high)
    rh_status = band_status(climate.rh_pct, rh_low, rh_high)
    vpd_status = band_status(climate.vpd_kpa, vpd_low, vpd_high)

    deviations = {
        "temp": deviation(climate.temp_c, t_low, t_high),
        "rh": deviation(climate.rh_pct, rh_low, rh_high),
        "vpd": deviation(climate.vpd_kpa, vpd_low, vpd_high),
    }
    # VPD is the agronomic bottom line, so it carries the most weight.
    score = clamp(
        abs(deviations["vpd"]) * 0.6
        + abs(deviations["temp"]) * 0.25
        + abs(deviations["rh"]) * 0.15,
        0.0,
        1.0,
    )

    if score >= 0.30 or any(i.severity == "critical" for i in climate.issues):
        severity = "alert"
    elif score >= 0.12 or any(i.severity == "warning" for i in climate.issues):
        severity = "watch"
    else:
        severity = "ok"

    return {
        "plant": profile.get("label", profile.get("key", "plant")),
        "targets": {
            "temp_c": [t_low, t_high],
            "rh_pct": [rh_low, rh_high],
            "vpd_kpa": [vpd_low, vpd_high],
        },
        "status": {"temp": temp_status, "humidity": rh_status, "vpd": vpd_status},
        "deviation": {k: round(v, 3) for k, v in deviations.items()},
        "stress_score": round(score, 3),
        "severity": severity,
    }


def rolling_mean(values: Iterable[float], window: int) -> float | None:
    """Mean of the last ``window`` finite values (used for trend smoothing)."""
    tail = [float(v) for v in list(values)[-window:] if is_finite(v)]
    return mean(tail)
