import glob


def read_cpu_temp_c() -> float | None:
    """Le a maior temperatura reportada pelas zonas termicas da MPU (em graus Celsius)."""
    temps: list[float] = []
    for path in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = float(f.read().strip())
            temp_c = raw / 1000.0 if raw > 200.0 else raw
            if 0.0 < temp_c < 130.0:
                temps.append(temp_c)
        except (OSError, ValueError):
            continue
    return round(max(temps), 1) if temps else None


def read_ram_usage() -> tuple[float | None, float | None]:
    """Retorna (ram_usada_mb, ram_usada_pct) a partir de /proc/meminfo."""
    mem_total_kb = None
    mem_avail_kb = None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    mem_total_kb = float(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail_kb = float(line.split()[1])
                if mem_total_kb is not None and mem_avail_kb is not None:
                    break
    except (OSError, ValueError, IndexError):
        return None, None

    if not mem_total_kb or mem_avail_kb is None:
        return None, None

    used_kb = max(0.0, mem_total_kb - mem_avail_kb)
    used_mb = round(used_kb / 1024.0, 1)
    used_pct = round((used_kb / mem_total_kb) * 100.0, 1)
    return used_mb, used_pct


def extract_llama_timings(response_json: dict) -> tuple[float, float]:
    """Extrai (prompt_tps, gen_tps) do campo 'timings' retornado pelo llama-server."""
    timings = response_json.get("timings")
    if not isinstance(timings, dict):
        return 0.0, 0.0
    prompt_tps = round(float(timings.get("prompt_per_second") or 0.0), 2)
    gen_tps = round(float(timings.get("predicted_per_second") or 0.0), 2)
    return prompt_tps, gen_tps

