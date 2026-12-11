"""Preview do balanco hidrico: roda 24 h e mostra o comportamento do estimador.

Script de apoio a decisao (nao faz parte do App). Remove depois de decidir.

Modelo (estimador de teor de agua no substrato, 0-100 % da agua disponivel):

    dW/dt = -alpha * VPD  +  beta * pump_active  - gamma * (W/100)

    alpha  %/h por kPa   transpiracao proporcional ao VPD
    beta   %/h           recarga quando a bomba esta ligada
    gamma  %/h           evaporacao direta do substrato

Calibracao usada (vaso de 5 L, tomate, 1,2 L de agua disponivel):
    transpiracao ~1,0 L/dia a VPD medio de 1,0 kPa -> alpha = 3,5 %/h/kPa
    bomba de 0,1 L/min -> 1 min repoe ~8,3 % -> beta = 500 %/h
    evaporacao de fundo -> gamma = 0,5 %/h
"""

from __future__ import annotations

import math

ALPHA = 3.5      # %/h por kPa
BETA = 500.0     # %/h com a bomba ligada
GAMMA = 0.5      # %/h de evaporacao de fundo
W_START = 72.0   # logo apos uma rega
PUMP_THRESHOLD = 35.0
PUMP_RELEASE = 55.0
PUMP_MINUTES = 3.0


def vpd_of_hour(hour: float) -> float:
    """Curva diurna plausivel: VPD baixo de madrugada, pico no inicio da tarde."""
    temp = 21.5 + 7.5 * max(0.0, math.sin(math.pi * (hour - 6.0) / 18.0))
    rh = 78.0 - 26.0 * max(0.0, math.sin(math.pi * (hour - 6.0) / 18.0))
    es = 0.6108 * math.exp(17.27 * temp / (temp + 237.3))
    return max(0.05, es * (1.0 - rh / 100.0))


def simulate(pump_minutes: float = PUMP_MINUTES, hours: int = 24, step_min: float = 1.0) -> dict:
    w = W_START
    pumping_until = -1.0
    pumped_total = 0.0
    events = 0
    min_w = 100.0
    rows = []

    for minute in range(int(hours * 60)):
        hour = (minute / 60.0) % 24.0
        vpd = vpd_of_hour(hour)
        dt_h = step_min / 60.0

        pump_on = minute < pumping_until
        dw = -ALPHA * vpd * dt_h + (BETA * dt_h if pump_on else 0.0) - GAMMA * (w / 100.0) * dt_h
        w = max(0.0, min(100.0, w + dw))

        # politica com histerese (mesma logica do policy.py)
        if not pump_on and w < PUMP_THRESHOLD and pumping_until < minute - 30:
            pumping_until = minute + pump_minutes
            pumped_total += pump_minutes
            events += 1

        min_w = min(min_w, w)
        if minute % 60 == 0:
            rows.append(
                {
                    "hora": int(hour),
                    "vpd": round(vpd, 2),
                    "W": round(w, 1),
                    "bomba": "ON" if pump_on else "",
                    "min_acum": round(pumped_total, 1),
                }
            )
    return {"rows": rows, "events": events, "minutes": pumped_total, "min_w": min_w}


def main() -> None:
    print(f"Calibracao: alpha={ALPHA} %/h/kPa  beta={BETA} %/h  gamma={GAMMA} %/h")
    for pulse in (3.0, 5.0, 8.0):
        result = simulate(pump_minutes=pulse)
        print(
            f"\n=== pulso de {pulse:.0f} min | eventos/dia={result['events']} "
            f"| total={result['minutes']:.0f} min/dia | W minimo={result['min_w']:.1f} %"
        )
        if pulse == 5.0:
            print("hora  VPD    W%    bomba  min_acum")
            for row in result["rows"]:
                print(f"{row['hora']:>3}h  {row['vpd']:>4}  {row['W']:>5}  {row['bomba']:<5}  {row['min_acum']:>6}")


if __name__ == "__main__":
    main()
