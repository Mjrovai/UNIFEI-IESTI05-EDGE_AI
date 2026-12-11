
from pathlib import Path

previous_cpu = None


def get_system_metrics():
    global previous_cpu

    metrics = {
        "ram_used": None,
        "ram_total": None,
        "ram_percent": None,
        "swap_percent": None,
        "cpu_percent": None,
        "cpu_temp": None
    }

    # Memoria RAM e swap
    try:
        memory = {}

        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            memory[key] = int(value.split()[0])

        total = memory["MemTotal"]
        used = total - memory["MemAvailable"]

        metrics["ram_total"] = round(total / 1024)
        metrics["ram_used"] = round(used / 1024)
        metrics["ram_percent"] = round(100 * used / total, 1)

        swap_total = memory["SwapTotal"]
        swap_used = swap_total - memory["SwapFree"]

        metrics["swap_percent"] = (
            round(100 * swap_used / swap_total, 1)
            if swap_total else 0
        )

    except Exception as error:
        print(f"ERRO RAM: {error}", flush=True)

    # Utilizacao instantanea da CPU
    try:
        line = Path("/proc/stat").read_text().splitlines()[0]
        values = list(map(int, line.split()[1:9]))

        total = sum(values)
        idle = values[3] + values[4]

        if previous_cpu is not None:
            delta_total = total - previous_cpu[0]
            delta_idle = idle - previous_cpu[1]

            if delta_total > 0:
                metrics["cpu_percent"] = round(
                    100 * (1 - delta_idle / delta_total), 1
                )

        previous_cpu = (total, idle)

    except Exception as error:
        print(f"ERRO CPU: {error}", flush=True)

    # Temperatura interna do processador
    try:
        temperatures = []

        for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
            name = (zone / "type").read_text().strip()

            if "cpuss" in name.lower():
                temp = float((zone / "temp").read_text()) / 1000
                temperatures.append(temp)

        if temperatures:
            metrics["cpu_temp"] = round(max(temperatures), 1)

    except Exception as error:
        print(f"ERRO TERMICO: {error}", flush=True)

    return metrics
