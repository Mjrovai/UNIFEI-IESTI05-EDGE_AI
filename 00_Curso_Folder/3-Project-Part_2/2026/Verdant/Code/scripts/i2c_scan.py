#!/usr/bin/env python3
"""Varredura I2C usando apenas a biblioteca padrão do Python.

Existe porque `i2cdetect` (pacote i2c-tools) não está instalado no UNO Q, e
instalar depende de rede e de `apt`. Este script fala direto com /dev/i2c-N
pelo ioctl I2C_SLAVE, então funciona em qualquer Debian com o driver i2c-dev.

Uso, na placa:

    python3 scripts/i2c_scan.py            # varre o barramento 1 (A4/A5)
    python3 scripts/i2c_scan.py --bus 0    # se o 1 não mostrar nada
    python3 scripts/i2c_scan.py --all      # varre 0x03..0x77

Saída esperada no Verdant:
    0x38  AHT20        (temperatura e umidade)
    0x76  BMP280       (pressao)  ou 0x77 se o jumper do modulo estiver em 3V3
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import os
import sys

I2C_SLAVE = 0x0703

KNOWN = {
    0x38: "AHT20 (temperatura/umidade)",
    0x39: "APDS-9960 / alternativa",
    0x40: "HTU21 / Si7021",
    0x44: "SHT31",
    0x48: "ADS1115",
    0x68: "DS1307 / MPU6050",
    0x76: "BMP280 / BME280 (pressao)",
    0x77: "BMP280 / BME280 (alt. de endereco)",
    0x3C: "OLED SSD1306",
}


def probe(fd: int, address: int) -> bool:
    """True se o dispositivo respondeu ao endereco."""
    try:
        fcntl.ioctl(fd, I2C_SLAVE, address)
    except OSError:
        return False
    # Um read de 1 byte: ACK do escravo indica dispositivo presente.
    try:
        os.read(fd, 1)
        return True
    except OSError as exc:
        # ENODEV/EREMOTEIO: ninguem respondeu (ou dispositivo sem dado a dar)
        if exc.errno in (errno.ENODEV, errno.EREMOTEIO, errno.EIO):
            return False
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Varredura I2C sem i2c-tools")
    parser.add_argument("--bus", type=int, default=1, help="numero do barramento (padrao: 1)")
    parser.add_argument("--all", action="store_true", help="varre 0x03..0x77 em vez dos enderecos conhecidos")
    args = parser.parse_args()

    path = f"/dev/i2c-{args.bus}"
    if not os.path.exists(path):
        candidates = [p for p in os.listdir("/dev") if p.startswith("i2c-")]
        print(f"ERRO: {path} nao existe. Barramentos disponiveis: {candidates or 'nenhum'}")
        print("Dica: rode com --bus 0, ou verifique se o modulo esta alimentado em 3V3.")
        return 2

    fd = os.open(path, os.O_RDWR)
    targets = range(0x03, 0x78) if args.all else sorted(KNOWN)
    found = []
    try:
        for address in targets:
            if probe(fd, address):
                found.append(address)
                name = KNOWN.get(address, "desconhecido")
                print(f"0x{address:02X}  {name}")
    finally:
        os.close(fd)

    if not found:
        print(f"\nNenhum dispositivo respondeu em {path}.")
        print("Checklist:")
        print("  1. SDA no A4 e SCL no A5 (ou SDA/SCL trocados entre si) — e o erro mais comum")
        print("  2. VCC do modulo em 3V3 (nunca 5 V) e GND para GND")
        print("  3. Jumpers firmes; tente outro par de fios")
        print("  4. Se estiver no conector Qwiic, o barramento e o 0 (--bus 0) ou Wire1 no sketch")
        return 1

    print()
    if 0x38 in found:
        print("OK: AHT20 presente.")
    else:
        print("ATENCAO: AHT20 (0x38) ausente.")
    if 0x76 in found or 0x77 in found:
        print("OK: BMP280 presente.")
    else:
        print("ATENCAO: BMP280 (0x76/0x77) ausente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
