# Montagem — Verdant (passo a passo)

**Tempo: 25 minutos.** Faça tudo com a placa **desligada** e só energize no passo 6.

## Peças

| Qtd | Peça |
|---|---|
| 1 | Arduino UNO Q 4 GB + protoboard |
| 1 | Módulo AHT20 + BMP280 (4 pinos: VCC, GND, SDA, SCL) |
| 3 | LED 5 mm (verde, âmbar, vermelho ou azul) |
| 3 | Resistor 220 Ω (o de 280 Ω serve) |
| 1 | Push button 4 pernas |
| 1 | Resistor 10 kΩ — **não usar** (só para o DHT22 opcional) |
| 12–20 | Jumpers macho-macho |
| 1 | Cabo USB-C de dados + fonte ≥ 2,5 A |

---

## 1. Alimentação do módulo (2 fios)

```
módulo VCC  ── jumper ──►  3V3  (barra de alimentação da protoboard)
módulo GND  ── jumper ──►  GND
```

⚠️ **3V3, nunca 5 V.** O MCU é 3,3 V e os pinos A0/A1 não toleram 5 V.

## 2. I2C do módulo (2 fios)

```
módulo SDA  ── jumper ──►  A4
módulo SCL  ── jumper ──►  A5
```

- Leia o **nome impresso** na placa do módulo, não a posição do pino (a ordem varia entre fabricantes).
- Fios curtos (10–15 cm). Fio comprido em I2C é fonte de erro silencioso.
- Se você inverter SDA/SCL, **nada queima** — só não funciona. É o primeiro teste a fazer.

## 3. Os três LEDs (cada um: pino → resistor → LED → GND)

```
D5  ──[220 Ω]──  |>|  ──►  GND     LED verde   = bomba
D6  ──[220 Ω]──  |>|  ──►  GND     LED âmbar   = ventoinha
D9  ──[220 Ω]──  |>|  ──►  GND     LED azul/vermelho = luz de cultivo
```

**Modo de teste de fiação.** Com `#define LED_HOLD_TEST 1` (padrão no topo de
`sketch.ino`), os três LEDs ficam **acesos em 100%**, ignorando a política. É o
jeito de provar a ligação sem depender de sensor: **LED que não acende aqui está
ligado errado**. Antes de gravar a demonstração, volte para `LED_HOLD_TEST 0`.

Além disso, todo boot roda um autoteste sequencial (verde → âmbar → azul, 250 ms
cada), que isola qual canal está com problema.

Polaridade do LED:

| Perna | Nome | Vai para |
|---|---|---|
| **mais longa** | ânodo (+) | resistor, que vai ao pino D5/D6/D9 |
| **mais curta**, lado chanfrado | cátodo (−) | GND |

- O resistor pode ficar de qualquer lado da série (entre pino e LED, ou entre LED e GND).
- Se o LED **não acender**, inverta as pernas: ele não queima em 3 V, mas fica apagado ao contrário.

## 4. Botão

```
D4  ──►  perna 1 do botão
GND ──►  perna 3 (a diagonal da perna 1)
```

- Botão de 4 pernas: as pernas **da mesma lateral** são o mesmo contato. Use **pernas na diagonal** para garantir que o outro par faça a ligação.
- `INPUT_PULLUP` no firmware → **não precisa de resistor**. Não use o 10 kΩ aqui.

## 5. Sensor na altura da copa

- Espete um espeto de churrasco (ou arame grosso) na terra do vaso.
- Prenda o módulo no topo com fita dupla-face, a **~35 cm do chão** e a 10–15 cm da folhagem.
- Passe o cabo de jumpers pela lateral do vaso e prenda com fita, com folga — para o vaso não puxar o sensor.
- A placa e a protoboard ficam **na mesa, ao lado** do vaso, nunca dentro de uma caixa junto com a planta.

## 6. Conferência antes de energizar

- [ ] Nenhum jumper ligando 5V a qualquer pino do MCU.
- [ ] Todos os GND vão para o **mesmo** barramento GND (referência comum).
- [ ] Pernas do LED não se encostando entre si.
- [ ] Nenhum fio solto atravessando a protoboard.
- [ ] Módulo com o nome dos pinos conferido (VCC/GND/SDA/SCL).

## 7. Energizar e validar

1. Ligue o cabo USB-C **de dados** no PC e a fonte.
2. Rode a varredura I2C (não precisa de `i2cdetect`):

```bash
cd ~/ArduinoApps/verdant_greenhouse
python3 scripts/i2c_scan.py
```

Esperado:

```
0x38  AHT20 (temperatura/umidade)
0x76  BMP280 / BME280 (pressao)

OK: AHT20 presente.
OK: BMP280 presente.
```

Se não aparecer nada: leia a mensagem do script (ele imprime o checklist) e tente `--bus 0`.

## 8. Subir o sistema

```bash
arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse
sleep 20
arduino-app-cli app logs ~/ArduinoApps/verdant_greenhouse | tail -25
```

Esperado no log: `[verdant] AHT20=ok BMP280=ok`.

## 9. Teste funcional em 3 minutos

| Teste | Como | Esperado |
|---|---|---|
| Matriz viva | olhar a matriz 8×13 | um glifo aceso |
| Sensor de temperatura | aproximar o secador quente 30 s a 25 cm | T sobe 2–5 °C no dashboard |
| Sensor de umidade | copo sobre o sensor por 30 s | RH sobe 15–25 % |
| Bomba (LED verde) | `curl -s localhost:<PORTA>/api/irrigate/5` | LED verde acende e o orçamento cai |
| Botão | toque curto | matriz mostra animação de "pensando" |
| Modo local | toque longo | LEDs param de obedecer ao MPU |

---

## Erros mais comuns (em ordem de frequência)

| Sintoma | Causa | Correção |
|---|---|---|
| `i2c_scan` não acha nada | SDA/SCL trocados | inverter os dois fios |
| Acha 0x38 mas não 0x76 | jumper solto no módulo | reencaixar; testar continuidade |
| LED sempre aceso | perna longa direto no pino, sem resistor? | conferir a série |
| LED nunca acende | invertido | girar 180° |
| Botão dispara sozinho | pernas do mesmo lado | usar pernas na diagonal |
| Leituras malucas de temperatura | módulo perto da placa aquecida | afastar 10 cm |
| App não inicia: `.cache: permission denied` | dono da pasta | `sudo chown -R arduino:arduino ~/ArduinoApps/verdant_greenhouse` |
