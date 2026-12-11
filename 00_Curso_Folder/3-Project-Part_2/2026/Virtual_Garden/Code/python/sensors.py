"""Conversion of raw sensor values.

The MCU only sends raw readings; the conversions live here so they can be
tuned in config.yaml and tested without hardware.
"""


def humidity_to_soil_pct(humidity_pct, dry_pct, wet_pct):
    """Map the simulated-soil DHT22 humidity to 0-100 % soil moisture (linear, clamped)."""
    if wet_pct == dry_pct:
        raise ValueError("dry and wet humidity must differ")
    pct = (humidity_pct - dry_pct) / (wet_pct - dry_pct) * 100.0
    return max(0.0, min(100.0, pct))


def light_class(adc, classes):
    """Name of the highest light category whose min_adc <= adc; None if adc is None.

    The LDR reading is classified directly in raw ADC counts (no lux conversion):
    the thresholds are calibrated for this circuit (LDR + Rf divider), see config.yaml.
    """
    if adc is None:
        return None
    name = None
    for c in sorted(classes, key=lambda c: c["min_adc"]):
        if adc >= c["min_adc"]:
            name = c["name"]
    return name


def light_rank(name, classes):
    """Position of a category in ascending light order (0 = lowest); None if unknown."""
    order = [c["name"] for c in sorted(classes, key=lambda c: c["min_adc"])]
    return order.index(name) if name in order else None
