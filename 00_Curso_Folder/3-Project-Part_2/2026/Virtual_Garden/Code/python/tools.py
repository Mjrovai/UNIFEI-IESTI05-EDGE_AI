"""Tools the language model can call (function calling).

Pure Python, no Bridge or HTTP here: everything the tools need is injected by make_tools(),
so they can be tested on the PC. main.py injects the real objects.

  config          the parsed config.yaml
  state           dict kept by main.py.report():
                    state["latest"] = {"ts": time.monotonic(), "plant_idx": int, "temp_c": float,
                                       "air_humidity_pct": float, "ldr_adc": int, "light": str|None,
                                       "level": 0|1|2, "codes": [str]}
                    state["soil"]   = {plant_id: simulated soil % (with watering offset)}
                    state["watered"] = {plant_id: time.monotonic() of the last watering}
  search          search_care_guide(question, plant) -> list of dicts (rag.py)
  water           water_plant(plant_idx, "agent") -> dict (main.py)

Every tool returns a small JSON-serializable dict. A failure is {"error": "..."}: the model
reads it and explains, it never sees a traceback.
"""
import json
import time
from pathlib import Path

LEVEL_NAMES = {0: "ok", 1: "attention", 2: "alert"}   # alerts.py levels
MAX_CHUNK_CHARS = 850   # chunks are <= ~110 words; keeps a tool result small for the context


# Tool schemas (OpenAI "tools" format, as llama-server --jinja expects) live in their own
# file so they are easy to read and edit: one JSON field per line.
with open(Path(__file__).resolve().parent / "tool_schemas.json", encoding="utf-8") as f:
    SCHEMAS = json.load(f)


def make_tools(config, state, search, water):
    plants = config["plants"]

    def selected_idx():
        latest = state.get("latest")
        return int(latest["plant_idx"]) % len(plants) if latest else 0

    def resolve(plant):
        """Plant argument (id or name, any case) -> index in config['plants'], or None."""
        if not plant:
            return selected_idx()
        key = str(plant).strip().lower().replace(" ", "_")
        for i, p in enumerate(plants):
            if key in (p["id"], p["name"].lower().replace(" ", "_")):
                return i
        return None

    def unknown_plant(plant):
        return {"error": f"unknown plant '{plant}'", "valid_ids": [p["id"] for p in plants]}

    def get_plant_status(plant=None):
        """One call with everything needed to answer "how is my plant?": live readings
        (only the selected plant is measured), limits, the alerts the deterministic rules
        found (so the model does not compare numbers itself), last soil value and watering.
        Always about the selected plant: a stray `plant` argument is ignored, because the
        model kept passing a plant the user never named."""
        i = selected_idx()
        p = plants[i]
        temp = {**config["temperature"], **p.get("temperature", {})}
        soil = state.get("soil", {}).get(p["id"])
        last = state.get("watered", {}).get(p["id"])
        out = {
            "plant": p["id"],
            "name": p["name"],
            "limits": {
                "soil_min_pct": p["soil_min_pct"],
                "light_range": [p["light_min"], p["light_max"]],
                "temperature_comfort_c": [temp["comfort_min_c"], temp["comfort_max_c"]],
                "temperature_damage_below_c": temp["damage_c"],
            },
            "soil_moisture_pct": None if soil is None else round(soil),
            "last_watered_s_ago": None if last is None else round(time.monotonic() - last),
        }
        latest = state.get("latest")
        if not latest:
            out["alert_level"] = "unknown"
            out["note"] = "no sensor reading yet"
        else:
            out["age_s"] = round(time.monotonic() - latest["ts"])
            out["readings"] = {
                "air_temperature_c": round(latest["temp_c"], 1),
                "air_humidity_pct": round(latest["air_humidity_pct"]),
                "light": latest["light"],
                "light_adc": latest["ldr_adc"],
            }
            out["alert_level"] = LEVEL_NAMES.get(latest.get("level"), "unknown")
            out["alerts"] = latest.get("codes", [])
            out["note"] = ("soil moisture is simulated; light is a rough category from an LDR "
                           "(light_adc is the raw 12-bit reading, 0-4095); alerts come from fixed rules")
        return out

    def list_plants():
        sel = selected_idx()
        return {"plants": [{"id": p["id"], "name": p["name"], "selected": i == sel}
                           for i, p in enumerate(plants)]}

    def search_care_guide(query, plant=None):
        if plant and resolve(plant) is None:
            return unknown_plant(plant)
        pid = plants[resolve(plant)]["id"] if plant else None
        hits = search(query, pid)
        if not hits:
            return {"results": [], "note": "the guide has nothing on this"}
        return {"results": [{"plant": h["plant"], "section": h["section"],
                             "text": h["text"][:MAX_CHUNK_CHARS]} for h in hits]}

    def activate_watering(plant=None):
        """Waters the selected plant (a stray `plant` argument is ignored, as above)."""
        return water(selected_idx(), "agent")

    dispatch = {"get_plant_status": get_plant_status,
                "list_plants": list_plants,
                "search_care_guide": search_care_guide,
                "activate_watering": activate_watering}

    def call(name, arguments=None):
        """Run one tool call. arguments: dict (already parsed from the model's JSON)."""
        fn = dispatch.get(name)
        if fn is None:
            return {"error": f"unknown tool '{name}'", "valid_tools": sorted(dispatch)}
        try:
            return fn(**(arguments or {}))
        except TypeError as e:          # missing or unexpected argument
            return {"error": f"bad arguments: {e}"}
        except Exception as e:          # a tool must never break the agent loop
            return {"error": f"{type(e).__name__}: {e}"}

    return call
