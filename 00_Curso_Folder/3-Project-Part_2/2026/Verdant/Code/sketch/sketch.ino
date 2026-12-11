// =============================================================================
//  Verdant - Smart Greenhouse Assistant
//  MCU side (Arduino UNO Q, STM32U585 / Zephyr Arduino core)
//
//  Responsibilities (and nothing else):
//    1. read the sensors every 2 s (AHT20 + BMP280 on I2C, optional DHT22)
//    2. drive three LEDs (simulated pump / fan / grow light) and the 8x13 matrix
//    3. apply the *local* safety policy when the MPU is absent or silent
//    4. publish one compact JSON telemetry line to the MPU over Bridge RPC
//    5. accept one compact CSV actuator command from the MPU
//
//  Why hand-written I2C drivers instead of Adafruit libraries:
//    * the UNO Q runs the Zephyr-based Arduino core, and third-party sensor
//      libraries are not guaranteed to build against it;
//    * the two chips live on one module and need only a handful of registers;
//    * a ~120-line driver is auditable, and it removes `sketch.yaml` dependency
//      drift entirely (only Arduino_RouterBridge is required).
//
//  Why the command payload is CSV and not JSON:
//    the MCU has no JSON library by default. A fixed 8-field CSV is parsed in
//    ~20 lines, is smaller on the wire, and cannot be ambiguous. The MCU->MPU
//    direction *is* JSON because Python parses it for free.
//
//  Safety: this firmware never depends on the MPU. If the MPU stops sending
//  commands for COMMAND_TTL_MS, the local threshold policy takes over.
// =============================================================================

#include <Arduino.h>
#include <Wire.h>
#include <cstring>
#include <Arduino_LED_Matrix.h>
#include <Arduino_RouterBridge.h>

// -----------------------------------------------------------------------------
// Build configuration
// -----------------------------------------------------------------------------
// O UNO Q tem dois controladores I2C: `Wire` (headers A4/A5) e `Wire1` (Qwiic),
// mas a atribuição varia entre revisões de placa e de core. Em vez de apostar num
// deles, o firmware sonda os dois no boot e usa aquele onde o sensor responder.
// `I2C_BUS` continua sendo usado em todo o arquivo: o define resolve para o
// barramento escolhido em tempo de execução.
static auto i2cBus = &Wire;  // tipo deduzido: nao depende do nome da classe do core
#define I2C_BUS (*i2cBus)
#define ENABLE_DHT22 0          // 1 = also read the optional DHT22 on PIN_DHT
#define USE_PWM 1               // 1 = dim the LEDs with analogWrite()
// 1 = MODO DE TESTE DE FIACAO: mantem os tres LEDs acesos em 100%, ignorando a
// politica. Serve para provar a ligacao (pino -> resistor -> LED -> GND) sem
// depender de sensor. UM LED QUE NAO ACENDE AQUI ESTA LIGADO ERRADO.
// PARA GRAVAR A DEMO, VOLTE ESTE VALOR PARA 0.
#define LED_HOLD_TEST 0
#define LED_HOLD_BRIGHTNESS 100 // %

#define PIN_LED_PUMP 5          // green  - irrigation pump (simulated)
#define PIN_LED_FAN 6           // amber  - ventilation fan (simulated)
#define PIN_LED_LIGHT 9         // blue   - grow light (simulated)
#define PIN_BUTTON 4            // push button to GND, internal pull-up
#define PIN_DHT 2               // only used when ENABLE_DHT22

static const uint32_t SAMPLE_PERIOD_MS = 2000;
static const uint32_t COMMAND_TTL_MS = 30000;   // remote authority window
static const uint32_t TELEMETRY_MIN_GAP_MS = 1500;
static const uint8_t FW_VERSION_MAJOR = 1;
static const uint8_t FW_VERSION_MINOR = 0;

// Local safety policy (mirrors config.yaml -> safety). Deliberately duplicated:
// the MCU must be able to act alone, so it cannot read the YAML from the MPU.
static const float LOCAL_RH_DRY_PCT = 35.0f;
static const float LOCAL_VPD_DRY_KPA = 1.6f;
static const float LOCAL_TEMP_FAN_C = 30.0f;
static const float LOCAL_HEAT_ALERT_C = 34.0f;
static const float LOCAL_RH_WET_PCT = 85.0f;
static const float LOCAL_COLD_C = 12.0f;
static const uint8_t LOCAL_CONFIRM = 3;

// -----------------------------------------------------------------------------
// Glyphs: 8 rows x 13 columns, '#' = lit. Converted to the library's 104-byte
// frame format at boot, which keeps the source readable and reviewable.
// Order must match python/policy.py (GLYPH_*).
// -----------------------------------------------------------------------------
enum Glyph {
  GLYPH_OK = 0,
  GLYPH_DRY = 1,
  GLYPH_HOT = 2,
  GLYPH_COLD = 3,
  GLYPH_HUMID = 4,
  GLYPH_STORM = 5,
  GLYPH_SENSOR_FAULT = 6,
  GLYPH_THINKING = 7,
  GLYPH_COUNT = 8
};

static const char *GLYPH_ART[GLYPH_COUNT][8] = {
    // 0 - OK (check)
    {".............", "...........#.", "..........##.", ".........##..",
     "..#.....##...", "...#...##....", "....###......", "............."},
    // 1 - DRY (sun)
    {"......#......", "#.....#.....#", ".#...###...#.", "..#########..",
     "..#########..", ".#...###...#.", "#.....#.....#", "......#......"},
    // 2 - HOT (flame)
    {"......#......", ".....###.....", "....#####....", "...#######...",
     "...##.#.##...", "..#########..", "..#########..", "...#######..."},
    // 3 - COLD (snowflake)
    {"#.....#.....#", ".#...#.#...#.", "..#.#...#.#..", "...#######...",
     "..#.#...#.#..", ".#...#.#...#.", "#.....#.....#", "............."},
    // 4 - HUMID (drop)
    {"......#......", ".....###.....", "....#####....", "...#######...",
     "...#######...", "...#######...", "....#####....", ".....###....."},
    // 5 - STORM (cloud + bolt)
    {".............", "...#####.....", "..#######....", ".#########...",
     "..####.#.....", ".....#.#.....", "....##.......", "....#........"},
    // 6 - SENSOR FAULT (X)
    {".............", ".##.......##.", "..##.....##..", "...##...##...",
     "....##.##....", "...##...##...", "..##.....##..", ".##.......##."},
    // 7 - THINKING (animated, overwritten every frame; placeholder here)
    {".............", ".......###...", ".............", "....######...",
     ".............", ".....####....", ".............", "............."},
};

Arduino_LED_Matrix matrix;
uint8_t frames[GLYPH_COUNT][104];

// -----------------------------------------------------------------------------
// Runtime state
// -----------------------------------------------------------------------------
struct Sensors {
  float tAht = NAN;
  float rhAht = NAN;
  float tBmp = NAN;
  float pBmp = NAN;
  float tDht = NAN;
  float rhDht = NAN;
  bool ahtOk = false;
  bool bmpOk = false;
  bool dhtOk = false;
};

struct ActuatorState {
  bool pump = false;
  uint8_t pumpMinutes = 0;
  bool fan = false;
  uint8_t fanPct = 0;
  bool light = false;
  uint8_t lightPct = 0;
  uint8_t glyph = GLYPH_OK;
};

Sensors sensors;
ActuatorState act;
ActuatorState actPending;          // requested by the MPU or by local policy

static uint32_t lastSampleMs = 0;
static uint32_t lastTelemetryMs = 0;
static uint32_t lastCommandMs = 0;
static uint32_t pumpUntilMs = 0;
static bool remoteSeen = false;

static uint8_t buttons = 0;
static bool localMode = false;      // long press disables MPU authority
static bool thinkingActive = false;
static uint32_t lastMatrixMs = 0;
static uint8_t thinkingFrame = 0;

static uint8_t confirmDry = 0, confirmHot = 0, confirmWet = 0, confirmCold = 0;
static char faultCode[20] = "";

// Diagnóstico do barramento I2C (vai nos campos 4 e 5 da telemetria).
static uint8_t i2cDeviceCount = 0;
static uint8_t i2cFirstAddress = 0;

// =============================================================================
//  AHT20 driver (I2C 0x38)
// =============================================================================
static const uint8_t AHT20_ADDR = 0x38;

static uint8_t ahtCrc8(const uint8_t *data, uint8_t len) {
  uint8_t crc = 0xFF;
  for (uint8_t i = 0; i < len; i++) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; bit++) {
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x31) : (uint8_t)(crc << 1);
    }
  }
  return crc;
}

static bool ahtBegin() {
  I2C_BUS.begin();
  delay(40);
  I2C_BUS.beginTransmission(AHT20_ADDR);
  uint8_t status = 0;
  if (I2C_BUS.requestFrom((int)AHT20_ADDR, 1) == 1) {
    status = I2C_BUS.read();
  }
  if ((status & 0x08) == 0) {  // not calibrated -> initialise
    I2C_BUS.beginTransmission(AHT20_ADDR);
    I2C_BUS.write(0xBE);
    I2C_BUS.write(0x08);
    I2C_BUS.write(0x00);
    if (I2C_BUS.endTransmission() != 0) return false;
    delay(10);
  }
  return true;
}

static bool ahtRead(float &tempC, float &rhPct) {
  I2C_BUS.beginTransmission(AHT20_ADDR);
  I2C_BUS.write(0xAC);
  I2C_BUS.write(0x33);
  I2C_BUS.write(0x00);
  if (I2C_BUS.endTransmission() != 0) return false;

  delay(80);  // measurement time from the datasheet

  if (I2C_BUS.requestFrom((int)AHT20_ADDR, 7) != 7) return false;
  uint8_t data[7];
  for (uint8_t i = 0; i < 7; i++) data[i] = I2C_BUS.read();

  if (data[0] & 0x80) return false;                      // still busy
  if (ahtCrc8(data, 6) != data[6]) return false;         // corrupted frame

  uint32_t rawHumidity = ((uint32_t)data[1] << 12) | ((uint32_t)data[2] << 4) | (data[3] >> 4);
  uint32_t rawTemp = (((uint32_t)data[3] & 0x0F) << 16) | ((uint32_t)data[4] << 8) | data[5];

  rhPct = (float)rawHumidity * 100.0f / 1048576.0f;
  tempC = (float)rawTemp * 200.0f / 1048576.0f - 50.0f;
  return !isnan(tempC) && !isnan(rhPct) && rhPct >= 0.0f && rhPct <= 100.0f;
}

// =============================================================================
//  BMP280 driver (I2C 0x76 or 0x77)
// =============================================================================
static uint8_t bmpAddr = 0x76;
static bool bmpReady = false;

static uint16_t digT1 = 0;
static int16_t digT2 = 0, digT3 = 0;
static uint16_t digP1 = 0;
static int16_t digP2 = 0, digP3 = 0, digP4 = 0, digP5 = 0, digP6 = 0, digP7 = 0,
               digP8 = 0, digP9 = 0;
static int32_t tFine = 0;

static bool bmpWrite(uint8_t reg, uint8_t value) {
  I2C_BUS.beginTransmission(bmpAddr);
  I2C_BUS.write(reg);
  I2C_BUS.write(value);
  return I2C_BUS.endTransmission() == 0;
}

static bool bmpRead(uint8_t reg, uint8_t *buffer, uint8_t length) {
  I2C_BUS.beginTransmission(bmpAddr);
  I2C_BUS.write(reg);
  if (I2C_BUS.endTransmission() != 0) return false;
  if (I2C_BUS.requestFrom((int)bmpAddr, (int)length) != length) return false;
  for (uint8_t i = 0; i < length; i++) buffer[i] = I2C_BUS.read();
  return true;
}

static bool bmpBegin() {
  const uint8_t candidates[2] = {0x76, 0x77};
  for (uint8_t i = 0; i < 2; i++) {
    bmpAddr = candidates[i];
    uint8_t id = 0;
    if (bmpRead(0xD0, &id, 1) && (id == 0x58 || id == 0x56 || id == 0x57)) {
      break;
    }
    if (i == 1) return false;
  }

  uint8_t calib[24];
  if (!bmpRead(0x88, calib, 24)) return false;

  digT1 = (uint16_t)(calib[0] | (calib[1] << 8));
  digT2 = (int16_t)(calib[2] | (calib[3] << 8));
  digT3 = (int16_t)(calib[4] | (calib[5] << 8));
  digP1 = (uint16_t)(calib[6] | (calib[7] << 8));
  digP2 = (int16_t)(calib[8] | (calib[9] << 8));
  digP3 = (int16_t)(calib[10] | (calib[11] << 8));
  digP4 = (int16_t)(calib[12] | (calib[13] << 8));
  digP5 = (int16_t)(calib[14] | (calib[15] << 8));
  digP6 = (int16_t)(calib[16] | (calib[17] << 8));
  digP7 = (int16_t)(calib[18] | (calib[19] << 8));
  digP8 = (int16_t)(calib[20] | (calib[21] << 8));
  digP9 = (int16_t)(calib[22] | (calib[23] << 8));

  if (!bmpWrite(0xF5, 0x40)) return false;  // standby 125 ms, filter off
  if (!bmpWrite(0xF4, 0x27)) return false;  // temp x1, press x1, normal mode
  delay(10);
  bmpReady = true;
  return true;
}

static bool bmpReadValues(float &tempC, float &pressureHpa) {
  if (!bmpReady) return false;
  uint8_t raw[6];
  if (!bmpRead(0xF7, raw, 6)) return false;

  int32_t adcP = ((int32_t)raw[0] << 12) | ((int32_t)raw[1] << 4) | (raw[2] >> 4);
  int32_t adcT = ((int32_t)raw[3] << 12) | ((int32_t)raw[4] << 4) | (raw[5] >> 4);
  if (adcT == 0x80000 || adcP == 0x80000) return false;  // sensor skipped

  // --- temperature (Bosch integer reference implementation) ---
  int32_t var1 = ((((adcT >> 3) - ((int32_t)digT1 << 1))) * ((int32_t)digT2)) >> 11;
  int32_t var2 = (((((adcT >> 4) - ((int32_t)digT1)) *
                    ((adcT >> 4) - ((int32_t)digT1))) >> 12) *
                  ((int32_t)digT3)) >> 14;
  tFine = var1 + var2;
  int32_t t = (tFine * 5 + 128) >> 8;  // 0.01 degC
  tempC = (float)t / 100.0f;

  // --- pressure (64-bit intermediate, returns Pa in Q24.8) ---
  int64_t pVar1 = ((int64_t)tFine) - 128000;
  int64_t pVar2 = pVar1 * pVar1 * (int64_t)digP6;
  pVar2 = pVar2 + ((pVar1 * (int64_t)digP5) << 17);
  pVar2 = pVar2 + (((int64_t)digP4) << 35);
  pVar1 = ((pVar1 * pVar1 * (int64_t)digP3) >> 8) + ((pVar1 * (int64_t)digP2) << 12);
  pVar1 = (((((int64_t)1) << 47) + pVar1)) * ((int64_t)digP1) >> 33;
  if (pVar1 == 0) return false;
  int64_t p = 1048576 - adcP;
  p = (((p << 31) - pVar2) * 3125) / pVar1;
  pVar1 = (((int64_t)digP9) * (p >> 13) * (p >> 13)) >> 25;
  pVar2 = (((int64_t)digP8) * p) >> 19;
  p = ((p + pVar1 + pVar2) >> 8) + (((int64_t)digP7) << 4);

  pressureHpa = ((float)p / 256.0f) / 100.0f;
  return pressureHpa > 300.0f && pressureHpa < 1100.0f;
}

// =============================================================================
//  DHT22 driver (EXPERIMENTAL, disabled by default)
//
//  The UNO Q Zephyr core does not provide pulseIn(), so the protocol is
//  bit-banged with micros(). The DHT22 needs ~1 us resolution, which Zephyr
//  scheduling may not guarantee: it works on some boards and not others. Keep it
//  disabled (ENABLE_DHT22 0) unless you measure it working on your unit; the
//  system is designed to run on AHT20 + BMP280 alone.
// =============================================================================
#if ENABLE_DHT22
static bool dhtRead(float &tempC, float &rhPct) {
  uint8_t data[5] = {0, 0, 0, 0, 0};

  pinMode(PIN_DHT, OUTPUT);
  digitalWrite(PIN_DHT, LOW);
  delay(2);
  pinMode(PIN_DHT, INPUT_PULLUP);

  // Wait for the sensor's response: 80 us low then 80 us high.
  uint32_t start = micros();
  while (digitalRead(PIN_DHT) == HIGH) {
    if (micros() - start > 200) return false;
  }
  start = micros();
  while (digitalRead(PIN_DHT) == LOW) {
    if (micros() - start > 200) return false;
  }
  start = micros();
  while (digitalRead(PIN_DHT) == HIGH) {
    if (micros() - start > 200) return false;
  }

  for (uint8_t i = 0; i < 40; i++) {
    start = micros();
    while (digitalRead(PIN_DHT) == LOW) {
      if (micros() - start > 90) return false;
    }
    uint32_t highStart = micros();
    while (digitalRead(PIN_DHT) == HIGH) {
      if (micros() - highStart > 120) return false;
    }
    uint32_t highTime = micros() - highStart;
    data[i / 8] <<= 1;
    if (highTime > 45) data[i / 8] |= 1;  // ~70 us = 1, ~26 us = 0
  }

  uint8_t sum = data[0] + data[1] + data[2] + data[3];
  if (sum != data[4]) return false;

  int16_t rawT = ((int16_t)data[2] << 8) | data[3];
  if (rawT & 0x8000) rawT = -(rawT & 0x7FFF);
  tempC = (float)rawT / 10.0f;
  rhPct = (float)(((uint16_t)data[0] << 8) | data[1]) / 10.0f;
  return rhPct >= 0.0f && rhPct <= 100.0f;
}
#endif

// =============================================================================
//  Actuator helpers
// =============================================================================
static void ledWrite(uint8_t pin, uint8_t pct) {
  pct = pct > 100 ? 100 : pct;
#if USE_PWM
  // analogWrite() sets the pin function itself on the Zephyr core; calling
  // pinMode() on a PWM pin is known to disturb neighbouring GPIOs on some
  // UNO Q firmware revisions, so it is intentionally omitted.
  analogWrite(pin, (int)(pct * 255 / 100));
#else
  digitalWrite(pin, pct > 0 ? HIGH : LOW);
#endif
}

static void applyActuators() {
#if LED_HOLD_TEST
  // Modo de teste de fiacao: os tres canais ficam em brilho fixo. Se um LED nao
  // acender, o defeito e fisico (perna invertida, resistor aberto, pino errado).
  ledWrite(PIN_LED_PUMP, LED_HOLD_BRIGHTNESS);
  ledWrite(PIN_LED_FAN, LED_HOLD_BRIGHTNESS);
  ledWrite(PIN_LED_LIGHT, LED_HOLD_BRIGHTNESS);
  return;
#endif
  // Pump is a timed pulse: the LED stays lit while the pulse is active.
  bool pumpActive = act.pump && (int32_t)(pumpUntilMs - millis()) > 0;
  ledWrite(PIN_LED_PUMP, pumpActive ? 100 : 0);
  ledWrite(PIN_LED_FAN, act.fan ? act.fanPct : 0);
  ledWrite(PIN_LED_LIGHT, act.light ? act.lightPct : 0);
}

static void drawGlyph(uint8_t glyph) {
  if (glyph >= GLYPH_COUNT) glyph = GLYPH_OK;
  if (glyph == GLYPH_THINKING) return;  // handled by the animation
  matrix.draw(frames[glyph]);
  act.glyph = glyph;
}

static void drawThinking() {
  // A single line sweeping left to right: cheap, unmistakable "I am working".
  static uint8_t frame[104];
  memset(frame, 0, sizeof(frame));
  uint8_t column = thinkingFrame % 13;
  for (uint8_t row = 0; row < 8; row++) {
    frame[row * 13 + column] = 1;
  }
  // Trail
  uint8_t trail = (column + 12) % 13;
  for (uint8_t row = 1; row < 7; row++) {
    frame[row * 13 + trail] = 1;
  }
  matrix.draw(frame);
  thinkingFrame = (thinkingFrame + 1) % 13;
}

// =============================================================================
//  Local safety policy (runs whenever the MPU is silent)
// =============================================================================
static float estimateVpd(float tempC, float rhPct) {
  if (isnan(tempC) || isnan(rhPct)) return NAN;
  float es = 0.6108f * expf(17.27f * tempC / (tempC + 237.3f));
  float ea = es * rhPct / 100.0f;
  return es - ea > 0 ? es - ea : 0.0f;
}

static void localPolicy() {
  float temp = !isnan(sensors.tAht) ? sensors.tAht : sensors.tBmp;
  float rh = sensors.rhAht;
  float vpd = estimateVpd(temp, rh);

  bool dry = (!isnan(rh) && rh < LOCAL_RH_DRY_PCT) || (!isnan(vpd) && vpd > LOCAL_VPD_DRY_KPA);
  bool hot = (!isnan(temp) && temp > LOCAL_TEMP_FAN_C);
  bool wet = (!isnan(rh) && rh > LOCAL_RH_WET_PCT);
  bool cold = (!isnan(temp) && temp < LOCAL_COLD_C);
  bool fault = (strlen(faultCode) > 0);

  confirmDry = dry ? (confirmDry < 255 ? confirmDry + 1 : 255) : 0;
  confirmHot = hot ? (confirmHot < 255 ? confirmHot + 1 : 255) : 0;
  confirmWet = wet ? (confirmWet < 255 ? confirmWet + 1 : 255) : 0;
  confirmCold = cold ? (confirmCold < 255 ? confirmCold + 1 : 255) : 0;

  actPending.pump = (confirmDry >= LOCAL_CONFIRM) && !fault;
  actPending.pumpMinutes = actPending.pump ? 5 : 0;
  actPending.fan = (confirmHot >= LOCAL_CONFIRM) || (confirmWet >= LOCAL_CONFIRM);
  actPending.fanPct = (confirmHot >= LOCAL_CONFIRM) ? 100 : 70;
  if (!actPending.fan) actPending.fanPct = 0;

  if (fault) {
    actPending.glyph = GLYPH_SENSOR_FAULT;
  } else if (confirmDry >= LOCAL_CONFIRM) {
    actPending.glyph = GLYPH_DRY;
  } else if (confirmWet >= LOCAL_CONFIRM) {
    actPending.glyph = GLYPH_HUMID;
  } else if (confirmHot >= LOCAL_CONFIRM) {
    actPending.glyph = GLYPH_HOT;
  } else if (confirmCold >= LOCAL_CONFIRM) {
    actPending.glyph = GLYPH_COLD;
  } else {
    actPending.glyph = GLYPH_OK;
  }

  if (!isnan(temp) && temp >= LOCAL_HEAT_ALERT_C) {
    actPending.fan = true;
    actPending.fanPct = 100;
    actPending.glyph = GLYPH_HOT;
  }
}

static void commitPending() {
  if (actPending.pump && actPending.pumpMinutes > 0) {
    pumpUntilMs = millis() + (uint32_t)actPending.pumpMinutes * 60000UL;
  }
  act.pump = actPending.pump;
  act.pumpMinutes = actPending.pumpMinutes;
  act.fan = actPending.fan;
  act.fanPct = actPending.fanPct;
  act.light = actPending.light;
  act.lightPct = actPending.lightPct;
  applyActuators();
  if (!thinkingActive && actPending.glyph != act.glyph) {
    drawGlyph(actPending.glyph);
  }
}

// =============================================================================
//  Bridge providers (MPU -> MCU)
// =============================================================================
// RouterBridge cannot unpack a std::string argument (MsgPack limitation), so the
// command arrives as SEVEN positional integers, in this exact order:
//
//     pump, pumpMinutes, fan, fanPct, light, lightPct, glyph
//
// The Python side builds them with policy.command_args() -> ActuatorCommand.to_args().
static int clampInt(int value, int low, int high) {
  return value < low ? low : (value > high ? high : value);
}

static void applyCommand(int pump, int pumpMinutes, int fan, int fanPct,
                         int light, int lightPct, int glyph) {
  lastCommandMs = millis();
  remoteSeen = true;
  if (localMode) {
    Serial.println("[verdant] comando ignorado: modo local ativo");
    return;
  }

  actPending.pump = pump > 0;
  actPending.pumpMinutes = (uint8_t)clampInt(pumpMinutes, 0, 15);
  actPending.fan = fan > 0;
  actPending.fanPct = (uint8_t)clampInt(fanPct, 0, 100);
  actPending.light = light > 0;
  actPending.lightPct = (uint8_t)clampInt(lightPct, 0, 100);
  actPending.glyph = (uint8_t)clampInt(glyph, 0, GLYPH_COUNT - 1);
  commitPending();
}

static void setThinking(int active) {
  thinkingActive = active > 0;
  if (thinkingActive) {
    thinkingFrame = 0;
  } else {
    drawGlyph(act.glyph);
  }
}

// =============================================================================
//  Telemetry (MCU -> MPU)
//
//  O RouterBridge NÃO transporta strings (nem no notify, nem no provide): o
//  MsgPack do core falha ao empacotar std::string. Por isso a telemetria são
//  8 floats em ordem fixa, e eventos vão num tópico separado com 1 inteiro.
//  O contrato está documentado em python/bridge_proto.py.
//
//    0 t_aht   1 rh_aht   2 t_bmp   3 p_hpa
//    4 t_dht   5 rh_dht   6 mode    7 fault
// =============================================================================
static uint8_t faultCodeInt = 0;  // 0 ok · 1 i2c_error · 2 aht20_offline

static void publishTelemetry() {
  // Campos 4 e 5: DHT22 quando habilitado; senão, diagnóstico do barramento
  // (quantidade de dispositivos e primeiro endereço encontrado).
#if ENABLE_DHT22
  const float field4 = sensors.tDht;
  const float field5 = sensors.rhDht;
#else
  const float field4 = (float)i2cDeviceCount;
  const float field5 = (float)i2cFirstAddress;
#endif
  Bridge.notify("telemetry",
                sensors.tAht, sensors.rhAht,
                sensors.tBmp, sensors.pBmp,
                field4, field5,
                (float)(localMode ? 1 : 0),
                (float)faultCodeInt);
  lastTelemetryMs = millis();
}

// =============================================================================
//  Sampling
// =============================================================================
static void sampleSensors() {
  bool ahtOk = ahtRead(sensors.tAht, sensors.rhAht);
  sensors.ahtOk = ahtOk;
  if (!ahtOk) {
    sensors.tAht = NAN;
    sensors.rhAht = NAN;
  }

  bool bmpOk = bmpReadValues(sensors.tBmp, sensors.pBmp);
  sensors.bmpOk = bmpOk;
  if (!bmpOk) {
    sensors.tBmp = NAN;
    sensors.pBmp = NAN;
    bmpReady = bmpBegin();  // try to recover a bus hiccup
  }

#if ENABLE_DHT22
  bool dhtOk = dhtRead(sensors.tDht, sensors.rhDht);
  sensors.dhtOk = dhtOk;
  if (!dhtOk) {
    sensors.tDht = NAN;
    sensors.rhDht = NAN;
  }
#else
  sensors.dhtOk = false;
#endif

  if (!ahtOk && !bmpOk) {
    snprintf(faultCode, sizeof(faultCode), "i2c_error");
    faultCodeInt = 1;
  } else if (!ahtOk) {
    snprintf(faultCode, sizeof(faultCode), "aht20_offline");
    faultCodeInt = 2;
  } else {
    faultCode[0] = '\0';
    faultCodeInt = 0;
  }
}

// =============================================================================
//  Button
// =============================================================================
static void pollButton() {
  static bool lastReading = HIGH;
  static bool stable = HIGH;
  static uint32_t lastChangeMs = 0;
  static uint32_t pressedAtMs = 0;

  bool reading = digitalRead(PIN_BUTTON);
  if (reading != lastReading) {
    lastReading = reading;
    lastChangeMs = millis();
  }
  if (millis() - lastChangeMs < 30) return;  // debounce
  if (reading == stable) return;

  stable = reading;
  if (stable == LOW) {
    pressedAtMs = millis();
    return;
  }

  uint32_t held = millis() - pressedAtMs;
  if (held >= 1500) {
    localMode = !localMode;
    Bridge.notify("event", localMode ? 3 : 4);  // 3 = modo local, 4 = modo auto
    Serial.println(localMode ? "[verdant] MODO LOCAL" : "[verdant] MODO AUTO");
  } else if (held >= 40) {
    buttons++;
    Bridge.notify("event", 2);  // 2 = advice_request
    Serial.println("[verdant] decisao pedida pelo botao");
  }
}

// =============================================================================
//  I2C bus selection
//
//  Probe both controllers for the two sensor addresses and adopt whichever
//  answers. Transforma "A4/A5 ou Qwiic?" de adivinhação em uma linha de log.
//
//  NOTA: nada de função template aqui. O build de .ino gera protótipos
//  automáticos no topo do arquivo e um `template <typename Bus>` não sobrevive a
//  isso ("'Bus' was not declared in this scope"). A lambda genérica faz o mesmo
//  sem criar símbolo de escopo de arquivo.
// =============================================================================
static void selectI2Cbus() {
  auto hasSensor = [](auto &bus) -> bool {
    const uint8_t addrs[3] = {0x38, 0x76, 0x77};
    for (uint8_t i = 0; i < 3; i++) {
      bus.beginTransmission(addrs[i]);
      if (bus.endTransmission() == 0) return true;  // 0 = ACK
    }
    return false;
  };

  Wire.begin();
  if (hasSensor(Wire)) {
    i2cBus = &Wire;
    Serial.println("[verdant] I2C: usando Wire (headers A4/A5)");
    return;
  }
  Wire1.begin();
  if (hasSensor(Wire1)) {
    i2cBus = &Wire1;
    Serial.println("[verdant] I2C: usando Wire1 (Qwiic)");
    return;
  }
  i2cBus = &Wire;
  Serial.println("[verdant] I2C: NENHUM sensor em Wire nem em Wire1");
  Serial.println("[verdant]      confira VCC=3V3, GND, SDA/SCL e os jumpers");
}

// Varredura completa do barramento escolhido. O resultado vai nos campos 4 e 5
// da telemetria (t_dht/rh_dht, não usados quando o DHT22 está desligado), porque
// a serial do MCU não aparece no log do container: sem isso, "sensor mudo" fica
// sem diagnóstico à distância.
static void scanSelectedBus() {
  i2cDeviceCount = 0;
  i2cFirstAddress = 0;
  for (uint8_t address = 0x03; address <= 0x77; address++) {
    I2C_BUS.beginTransmission(address);
    if (I2C_BUS.endTransmission() == 0) {
      i2cDeviceCount++;
      if (i2cFirstAddress == 0) i2cFirstAddress = address;
    }
  }
  Serial.print("[verdant] I2C scan: ");
  Serial.print(i2cDeviceCount);
  Serial.print(" dispositivo(s), primeiro em 0x");
  Serial.println(i2cFirstAddress, HEX);
}

// =============================================================================
//  I2C diagnostics
//
//  A4/A5 is the classic header bus (`Wire`). The Qwiic connector is a different
//  controller (`Wire1`) on this board, and mixing them up is the most common
//  bring-up mistake: the sketch compiles, runs, and simply reads nothing.
//  This probe turns that silent failure into an explicit instruction.
// =============================================================================
static void diagnoseI2C() {
  const uint8_t addresses[3] = {0x38, 0x76, 0x77};
  uint8_t found = 0;
  for (uint8_t i = 0; i < 3; i++) {
    I2C_BUS.beginTransmission(addresses[i]);
    if (I2C_BUS.endTransmission() == 0) {
      found++;
      Serial.print("[verdant] I2C device found at 0x");
      Serial.println(addresses[i], HEX);
    }
  }
  if (found == 0) {
    Serial.println("[verdant] NENHUM dispositivo I2C respondeu.");
    Serial.println("[verdant]   - confira SDA em A4, SCL em A5, VCC em 3V3 e GND");
    Serial.println("[verdant]   - se estiver usando o conector Qwiic, troque");
    Serial.println("[verdant]     '#define I2C_BUS Wire' por 'Wire1' no topo do sketch");
  }
}

// =============================================================================
//  LED self-test (boot)
//
//  Acende cada LED por 250 ms em sequência e depois apaga. Prova a fiação dos
//  três canais sem depender de sensor nenhum — sem isso, "todos apagados" pode
//  ser tanto fiação invertida quanto política mandando 0%.
// =============================================================================
static void ledSelfTest() {
  const uint8_t pins[3] = {PIN_LED_PUMP, PIN_LED_FAN, PIN_LED_LIGHT};
  const char *names[3] = {"verde (bomba D5)", "ambar (ventoinha D6)", "azul (luz D9)"};
  for (uint8_t i = 0; i < 3; i++) {
    Serial.print("[verdant] autoteste LED ");
    Serial.println(names[i]);
    ledWrite(pins[i], 100);
    delay(250);
    ledWrite(pins[i], 0);
    delay(120);
  }
  Serial.println("[verdant] autoteste LED concluido");
}

// =============================================================================
//  Arduino entry points
// =============================================================================
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("[verdant] booting MCU side");

  // Build the glyph frames from the ASCII art.
  for (uint8_t glyph = 0; glyph < GLYPH_COUNT; glyph++) {
    for (uint8_t row = 0; row < 8; row++) {
      if (strlen(GLYPH_ART[glyph][row]) != 13) {
        // Defensive check: a mistyped row would silently draw garbage.
        Serial.print("[verdant] WARN glyph row width != 13 at glyph ");
        Serial.print(glyph);
        Serial.print(" row ");
        Serial.println(row);
      }
      for (uint8_t column = 0; column < 13; column++) {
        frames[glyph][row * 13 + column] = GLYPH_ART[glyph][row][column] == '#' ? 1 : 0;
      }
    }
  }

  matrix.begin();
  matrix.setGrayscaleBits(1);
  matrix.clear();

  pinMode(PIN_BUTTON, INPUT_PULLUP);
#if USE_PWM
  // PWM pins are configured by analogWrite() itself; see ledWrite().
  ledWrite(PIN_LED_PUMP, 0);
  ledWrite(PIN_LED_FAN, 0);
  ledWrite(PIN_LED_LIGHT, 0);
#else
  pinMode(PIN_LED_PUMP, OUTPUT);
  pinMode(PIN_LED_FAN, OUTPUT);
  pinMode(PIN_LED_LIGHT, OUTPUT);
  digitalWrite(PIN_LED_PUMP, LOW);
  digitalWrite(PIN_LED_FAN, LOW);
  digitalWrite(PIN_LED_LIGHT, LOW);
#endif

  selectI2Cbus();  // Wire (A4/A5) ou Wire1 (Qwiic): descobre no boot
  scanSelectedBus();
  ledSelfTest();   // prova a fiação dos 3 LEDs antes de qualquer decisão
#if LED_HOLD_TEST
  Serial.println("[verdant] LED_HOLD_TEST ativo: os 3 LEDs devem ficar ACESOS");
  applyActuators();
#endif
  bool aht = ahtBegin();
  bool bmp = bmpBegin();
  Serial.print("[verdant] AHT20=");
  Serial.print(aht ? "ok" : "fail");
  Serial.print(" BMP280=");
  Serial.println(bmp ? "ok" : "fail");
  if (!aht || !bmp) diagnoseI2C();  if (!aht && !bmp) {
    snprintf(faultCode, sizeof(faultCode), "i2c_error");
    faultCodeInt = 1;
  }

  Bridge.begin();
  Bridge.provide("apply_command", applyCommand);
  Bridge.provide("thinking", setThinking);
  Bridge.notify("event", 1);  // 1 = boot

  drawGlyph(aht || bmp ? GLYPH_OK : GLYPH_SENSOR_FAULT);
  lastSampleMs = millis();
}

void loop() {
  uint32_t now = millis();

  if (now - lastSampleMs >= SAMPLE_PERIOD_MS) {
    lastSampleMs = now;
    sampleSensors();

    bool remoteFresh = remoteSeen && (now - lastCommandMs < COMMAND_TTL_MS) && !localMode;
    if (!remoteFresh) {
      localPolicy();
      commitPending();
    }

    if (now - lastTelemetryMs >= TELEMETRY_MIN_GAP_MS) {
      publishTelemetry();
    }
  }

  pollButton();

  if (thinkingActive && now - lastMatrixMs >= 60) {
    lastMatrixMs = now;
    drawThinking();
  }

  // Re-evaluate the pump window so the LED turns off when the pulse ends.
  static uint32_t lastActuatorMs = 0;
  if (now - lastActuatorMs >= 500) {
    lastActuatorMs = now;
    applyActuators();
  }

  delay(2);
}
