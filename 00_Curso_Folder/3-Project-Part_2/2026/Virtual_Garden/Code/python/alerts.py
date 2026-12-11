"""Deterministic alert rules. The SLM never decides thresholds; it only explains.

Levels (returned to the MCU): 0 = ok, 1 = attention, 2 = alert.
Escalation: direct sun (too_bright) is an alert, and so are two or more attention
reasons at the same time.
"""

from sensors import light_rank

OK, ATTENTION, ALERT = 0, 1, 2
ATTENTION_CODES = {"too_cold", "too_hot", "too_dark", "light_unknown"}


def evaluate(plant, temp_c, soil_pct, light, light_classes, temp_cfg):
    """Compare one reading with one plant's limits.

    plant: entry of config 'plants'; light: category name (or None if unknown).
    Returns (level, codes): the highest level reached and the list of reasons.
    """
    level, codes = OK, []

    def add(lv, code):
        nonlocal level
        level = max(level, lv)
        codes.append(code)

    if soil_pct < plant["soil_min_pct"]:
        add(ALERT, "soil_dry")

    if temp_c < temp_cfg["damage_c"]:
        add(ALERT, "temp_damage_cold")
    elif temp_c < temp_cfg["comfort_min_c"]:
        add(ATTENTION, "too_cold")
    elif temp_c > temp_cfg["comfort_max_c"]:
        add(ATTENTION, "too_hot")

    rank = light_rank(light, light_classes)
    low = light_rank(plant["light_min"], light_classes)
    high = light_rank(plant["light_max"], light_classes)
    if rank is None:
        add(ATTENTION, "light_unknown")
    elif rank < low:
        add(ATTENTION, "too_dark")
    elif rank > high:
        add(ALERT, "too_bright")           # simulated direct sun

    attention = [c for c in codes if c in ATTENTION_CODES]
    if len(attention) >= 2:
        level = ALERT                      # several problems at once

    return level, codes
