"""Funcoes auxiliares de rede, telemetria do sistema e limpeza de texto."""
import json
import os
import re
import socket
import struct


def discover_host_ip() -> str:
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as f:
            for line in f.readlines()[1:]:
                parts = line.strip().split()
                if len(parts) >= 3 and parts[1] == "00000000":
                    gw_hex = int(parts[2], 16)
                    return socket.inet_ntoa(struct.pack("<L", gw_hex))
    except OSError:
        pass
    return "127.0.0.1"


def get_system_metrics() -> dict:
    ram_avail_mb = None
    soc_temp_c = None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    ram_avail_mb = round(int(line.split()[1]) / 1024.0, 1)
                    break
    except OSError:
        pass

    for zone in ("/sys/class/hwmon/hwmon0/temp1_input", "/sys/class/thermal/thermal_zone0/temp"):
        if os.path.exists(zone):
            try:
                with open(zone, "r", encoding="utf-8") as f:
                    val = int(f.read().strip())
                    soc_temp_c = round(val / 1000.0 if val > 200 else float(val), 1)
                    break
            except (OSError, ValueError):
                continue

    return {"ram_available_mb": ram_avail_mb, "soc_temp_c": soc_temp_c}


def extract_json_object(raw_text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("Nenhum objeto JSON encontrado na resposta.")
        return json.loads(match.group(0))
