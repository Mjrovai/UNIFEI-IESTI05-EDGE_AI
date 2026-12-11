
#include "Arduino_RouterBridge.h"
#include "Arduino_LED_Matrix.h"
#include <DHT.h>
#include <Wire.h>
#include "baro.h"


#define DHT_PIN    2
#define DHT_TYPE   DHT22
#define BTN_PIN    3
#define LED_RED    9
#define LED_YEL    10
#define LED_GRN    11

const unsigned long PUSH_MS     = 5000;     
const unsigned long FALLBACK_MS = 300000;   
const float HOT_C     = 25.0;               
const float HUMID_PCT = 70.0;


const char* PIC_CHECK[8] = {
  ".............", "..........#..", ".........#...", "........#....",
  "..#....#.....", "...#..#......", "....##.......", "............."};
const char* PIC_EXCL[8] = {
  "......#......", "......#......", "......#......", "......#......",
  "......#......", ".............", "......#......", "............."};
const char* PIC_X[8] = {
  "...#.....#...", "....#...#....", ".....#.#.....", "......#......",
  ".....#.#.....", "....#...#....", "...#.....#...", "............."};
const char* PIC_THINK1[8] = {
  ".............", ".............", ".............", "...#.........",
  ".............", ".............", ".............", "............."};
const char* PIC_THINK2[8] = {
  ".............", ".............", ".............", "...#..#......",
  ".............", ".............", ".............", "............."};
const char* PIC_THINK3[8] = {
  ".............", ".............", ".............", "...#..#..#...",
  ".............", ".............", ".............", "............."};
const char* PIC_ERROR[8] = {
  ".............", "....#####....", "...#.....#...", "........#....",
  ".......#.....", "......#......", ".............", "......#......"};

ArduinoLEDMatrix matrix;
DHT dht(DHT_PIN, DHT_TYPE);
enum BaroKind { BARO_NONE, BARO_BMP280, BARO_BME280 };
BaroKind baro = BARO_NONE;
uint8_t baroAddr = 0;
uint8_t frame[8][13];


volatile int state = 3;                 
volatile unsigned long lastVerdictMs = 0;
volatile bool stateChanged = true;
bool standingWater = false;
bool urgent = true;                     
bool fallbackMode = false;
float tempC = NAN, humPct = NAN, pressHpa = NAN;
unsigned long lastPush = 0, lastAnim = 0, blinkUntil = 0;
int animStep = 0, blinksLeft = 0;

void draw(const char* pic[8], bool cornerDot) {
  for (int r = 0; r < 8; r++)
    for (int c = 0; c < 13; c++)
      frame[r][c] = (pic && pic[r][c] == '#') ? 1 : 0;
  if (cornerDot) frame[0][0] = 1;
  matrix.renderBitmap(frame, 8, 13);
}

void setLeds(bool r, bool y, bool g) {
  digitalWrite(LED_RED, r);
  digitalWrite(LED_YEL, y);
  digitalWrite(LED_GRN, g);
}

void startAlert(int n) { blinksLeft = n * 2; blinkUntil = 0; }   

void set_state(int code) {
  if (code != state && code == 2) startAlert(3);
  state = code;
  if (code >= 0 && code <= 2) lastVerdictMs = millis();
  fallbackMode = false;
  stateChanged = true;
}

int localRisk() {
  if (isnan(tempC) || isnan(humPct)) return standingWater ? 1 : 0;
  bool hotHumid = tempC >= HOT_C && humPct >= HUMID_PCT;
  if (standingWater && hotHumid) return 2;
  if (standingWater || hotHumid) return 1;
  return 0;
}

void showState() {
  switch (state) {
    case 0:  setLeds(LOW, LOW, HIGH); draw(PIC_CHECK, fallbackMode); break;
    case 1:  setLeds(LOW, HIGH, LOW); draw(PIC_EXCL, fallbackMode);  break;
    case 2:  setLeds(HIGH, LOW, LOW); draw(PIC_X, fallbackMode);     break;
    case 3:  setLeds(HIGH, HIGH, HIGH);                               break;  // animated in loop
    default: setLeds(LOW, LOW, LOW);  draw(PIC_ERROR, false);        break;
  }
}


BaroCalib cal;

bool i2cRead(uint8_t addr, uint8_t reg, uint8_t* buf, uint8_t n) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom(addr, n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = Wire.read();
  return true;
}

bool i2cWrite(uint8_t addr, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

uint16_t u16le(const uint8_t* b) { return (uint16_t)b[0] | ((uint16_t)b[1] << 8); }
int16_t s16le(const uint8_t* b) { return (int16_t)u16le(b); }

void setupBaro() {
  const uint8_t addrs[2] = {0x76, 0x77};
  for (int i = 0; i < 2 && baro == BARO_NONE; i++) {
    uint8_t id = 0;
    if (!i2cRead(addrs[i], 0xD0, &id, 1)) continue;
    if (id == 0x58) baro = BARO_BMP280;
    else if (id == 0x60) baro = BARO_BME280;
    else continue;
    baroAddr = addrs[i];
  }
  if (baro == BARO_NONE) return;

  uint8_t b[24];
  if (!i2cRead(baroAddr, 0x88, b, 24)) { baro = BARO_NONE; return; }
  cal.T1 = u16le(b);      cal.T2 = s16le(b + 2);  cal.T3 = s16le(b + 4);
  cal.P1 = u16le(b + 6);  cal.P2 = s16le(b + 8);  cal.P3 = s16le(b + 10);
  cal.P4 = s16le(b + 12); cal.P5 = s16le(b + 14); cal.P6 = s16le(b + 16);
  cal.P7 = s16le(b + 18); cal.P8 = s16le(b + 20); cal.P9 = s16le(b + 22);

  if (baro == BARO_BME280) {
    uint8_t h1, h[7];
    i2cRead(baroAddr, 0xA1, &h1, 1);
    i2cRead(baroAddr, 0xE1, h, 7);
    cal.H1 = h1;
    cal.H2 = s16le(h);
    cal.H3 = h[2];
    cal.H4 = (int16_t)(((int16_t)(int8_t)h[3] << 4) | (h[4] & 0x0F));
    cal.H5 = (int16_t)(((int16_t)(int8_t)h[5] << 4) | (h[4] >> 4));
    cal.H6 = (int8_t)h[6];
    i2cWrite(baroAddr, 0xF2, 0x01);        
  }
  i2cWrite(baroAddr, 0xF5, 0xA0);          
  i2cWrite(baroAddr, 0xF4, 0x27);          
}
void readBaro(float& pHpa, float& tC, float& hPct) {
  pHpa = tC = hPct = NAN;
  if (baro == BARO_NONE) return;
  uint8_t d[8];
  uint8_t n = baro == BARO_BME280 ? 8 : 6;
  if (!i2cRead(baroAddr, 0xF7, d, n)) return;
  int32_t adcP = ((int32_t)d[0] << 12) | ((int32_t)d[1] << 4) | (d[2] >> 4);
  int32_t adcT = ((int32_t)d[3] << 12) | ((int32_t)d[4] << 4) | (d[5] >> 4);
  double tFine;
  tC = baroTempC(cal, adcT, tFine);
  pHpa = baroPressurePa(cal, adcP, tFine) / 100.0;
  if (baro == BARO_BME280) hPct = baroHumidity(cal, ((int32_t)d[6] << 8) | d[7], tFine);
}

void readSensors() {
  float bp, bt, bh;
  readBaro(bp, bt, bh);
  tempC = dht.readTemperature();     
  humPct = dht.readHumidity();
  if (isnan(tempC)) tempC = bt;       
  if (isnan(humPct)) humPct = bh;     
  pressHpa = bp;
  if (!isnan(pressHpa) && (pressHpa < 300 || pressHpa > 1100)) pressHpa = NAN; 
}

void pushReadings() {
  readSensors();
  float t = isnan(tempC) ? -999.0f : tempC;
  float h = isnan(humPct) ? -999.0f : humPct;
  float p = isnan(pressHpa) ? -999.0f : pressHpa;  
  int ack = 0;
  RpcCall rpc = Bridge.call("push_readings", t, h, p, standingWater, urgent);
  if (rpc.result(ack)) urgent = false;  
}

void handleButton() {
  static bool lastBtn = HIGH;
  bool btn = digitalRead(BTN_PIN);
  if (lastBtn == HIGH && btn == LOW) {
    delay(50);                                     // debounce
    if (digitalRead(BTN_PIN) == LOW) {
      standingWater = !standingWater;
      urgent = true;
      lastPush = millis() - PUSH_MS;               // push now
    }
  }
  lastBtn = btn;
}


void handleAlert() {
  if (blinksLeft <= 0 || millis() < blinkUntil) return;
  blinksLeft--;
  digitalWrite(LED_RED, blinksLeft % 2 ? LOW : HIGH);  
  blinkUntil = millis() + 250;
}

void setup() {
  pinMode(BTN_PIN, INPUT_PULLUP);
  pinMode(LED_RED, OUTPUT);
  pinMode(LED_YEL, OUTPUT);
  pinMode(LED_GRN, OUTPUT);
  matrix.begin();
  dht.begin();
  Wire.begin();
  setupBaro();
  Bridge.begin();
  Bridge.provide_safe("set_state", set_state);
  lastVerdictMs = millis();
  showState();
}

void loop() {
  handleButton();
  handleAlert();

  if (millis() - lastPush >= PUSH_MS) {
    lastPush = millis();
    pushReadings();
  }

 
  if (millis() - lastVerdictMs > FALLBACK_MS) {
    int r = localRisk();
    if (!fallbackMode || r != state) {
      if (r == 2 && state != 2) startAlert(3);
      state = r;
      fallbackMode = true;
      stateChanged = true;
    }
  }

  if (stateChanged) {
    stateChanged = false;
    showState();
  }


  if (state == 3 && millis() - lastAnim > 400) {
    lastAnim = millis();
    const char** pics[3] = {PIC_THINK1, PIC_THINK2, PIC_THINK3};
    draw(pics[animStep++ % 3], false);
  }
}
