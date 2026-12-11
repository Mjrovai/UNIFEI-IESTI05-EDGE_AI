#include "Arduino_RouterBridge.h"
#include "Arduino_LED_Matrix.h"
#include <DHT.h>

// ── Pin definitions ─────────────────────────────────────────
#define DHTPIN   2
#define DHTTYPE  DHT22

const int BTN_PIN = 3;
const int LED_R   = 9;   // Red:    full (12) or invalid crate
const int LED_Y   = 10;  // Yellow: half (6)
const int LED_G   = 11;  // Green:  space available (0..5, 7..11)

// ── Objects & global state ──────────────────────────────────
DHT dht(DHTPIN, DHTTYPE);
Arduino_LED_Matrix matrix;

// 8 rows x 13 cols = 104 pixels (grayscale 0..7)
static uint8_t frameBuf[104];
const uint8_t GRID_BRIGHTNESS   = 2;
const uint8_t BOTTLE_BRIGHTNESS = 7;
const uint8_t THINK_BRIGHTNESS  = 5;

volatile uint16_t current_crate_mask = 0;   // 12-bit mask (bit r*4 + c)
volatile int      current_led_mode   = 2;   // 0=Green, 1=Yellow, 2=Red
volatile bool     is_thinking        = false;
volatile bool     button_requested   = false;
volatile bool     matrix_dirty       = true;

// Cached DHT22 readings (read every 2.5s non-blocking)
float last_temp_c   = -999.0f;
float last_humidity = -999.0f;
unsigned long last_dht_ms = 0;
const unsigned long DHT_INTERVAL_MS = 2500;

// Button debounce state
int last_btn_reading = HIGH;
int btn_state        = HIGH;
unsigned long last_debounce_ms = 0;
const unsigned long DEBOUNCE_MS = 50;

// Thinking animation state (column 12)
unsigned long last_anim_ms = 0;
int anim_row = 0;
int anim_dir = 1;

// ── Actuator helpers ────────────────────────────────────────
void applyLEDs(int mode) {
  // Only one LED lit at a time (safe for shared 2.35k parallel cathode resistor)
  digitalWrite(LED_G, mode == 0 ? HIGH : LOW);
  digitalWrite(LED_Y, mode == 1 ? HIGH : LOW);
  digitalWrite(LED_R, mode == 2 ? HIGH : LOW);
}

void renderMatrix(uint16_t mask, bool thinking, int thinkRow) {
  memset(frameBuf, 0, sizeof(frameBuf));

  // 1. Always draw internal 4x3 crate dividers on cols 0..10, rows 0..7
  for (int c = 0; c < 11; c++) {
    frameBuf[2 * 13 + c] = GRID_BRIGHTNESS;
    frameBuf[5 * 13 + c] = GRID_BRIGHTNESS;
  }
  for (int r = 0; r < 8; r++) {
    frameBuf[r * 13 + 2] = GRID_BRIGHTNESS;
    frameBuf[r * 13 + 5] = GRID_BRIGHTNESS;
    frameBuf[r * 13 + 8] = GRID_BRIGHTNESS;
  }

  // 2. Draw occupied 2x2 bottle slots
  for (int r = 0; r < 3; r++) {
    for (int c = 0; c < 4; c++) {
      int bit_idx = r * 4 + c;
      if (mask & (1U << bit_idx)) {
        int r0 = r * 3;
        int c0 = c * 3;
        frameBuf[(r0)     * 13 + (c0)]     = BOTTLE_BRIGHTNESS;
        frameBuf[(r0)     * 13 + (c0 + 1)] = BOTTLE_BRIGHTNESS;
        frameBuf[(r0 + 1) * 13 + (c0)]     = BOTTLE_BRIGHTNESS;
        frameBuf[(r0 + 1) * 13 + (c0 + 1)] = BOTTLE_BRIGHTNESS;
      }
    }
  }

  // 3. Column 12: non-blocking "thinking" indicator while SLM runs
  if (thinking && thinkRow >= 0 && thinkRow < 8) {
    frameBuf[thinkRow * 13 + 12] = THINK_BRIGHTNESS;
  }

  matrix.draw(frameBuf);
}

// ── Bridge RPC exposed functions (called from MPU Python) ───
String rpc_read_dht22() {
  if (isnan(last_temp_c) || isnan(last_humidity) || last_temp_c < -100.0f) {
    return String("ERR");
  }
  return String(last_temp_c, 1) + "," + String(last_humidity, 1);
}

bool rpc_set_crate_state(int mask, int led_mode) {
  if (mask < 0) mask = 0;
  if (mask > 4095) mask = 4095;
  if (led_mode < 0 || led_mode > 2) led_mode = 2;

  current_crate_mask = (uint16_t)mask;
  current_led_mode   = led_mode;
  applyLEDs(led_mode);
  matrix_dirty = true;
  return true;
}

bool rpc_set_thinking(bool active) {
  is_thinking = active;
  matrix_dirty = true;
  return true;
}

bool rpc_consume_button() {
  bool pressed = button_requested;
  button_requested = false;
  return pressed;
}

// ── Polling helpers ─────────────────────────────────────────
void updateButton() {
  int reading = digitalRead(BTN_PIN);
  if (reading != last_btn_reading) {
    last_debounce_ms = millis();
  }
  if ((millis() - last_debounce_ms) > DEBOUNCE_MS) {
    if (reading != btn_state) {
      btn_state = reading;
      if (btn_state == LOW) {
        button_requested = true;
        Serial.println("[MCU] Button pressed -> trigger analysis");
      }
    }
  }
  last_btn_reading = reading;
}

void updateDHT() {
  if (millis() - last_dht_ms < DHT_INTERVAL_MS) return;
  last_dht_ms = millis();

  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t) && !isnan(h)) {
    last_temp_c   = t;
    last_humidity = h;
  }
}

void setup() {
  pinMode(LED_R, OUTPUT);
  pinMode(LED_Y, OUTPUT);
  pinMode(LED_G, OUTPUT);
  pinMode(BTN_PIN, INPUT_PULLUP);

  Serial.begin(115200);
  dht.begin();

  matrix.begin();
  matrix.setGrayscaleBits(3);  // 8 brightness levels (0..7)
  applyLEDs(2);                // Start Red until valid crate detected
  renderMatrix(0, false, -1);

  Bridge.begin();
  Bridge.provide("read_dht22", rpc_read_dht22);
  Bridge.provide("set_crate_state", rpc_set_crate_state);
  Bridge.provide("set_thinking", rpc_set_thinking);
  Bridge.provide("consume_button", rpc_consume_button);
}

void loop() {
  updateButton();
  updateDHT();

  // Animate column 12 while MPU SLM is running
  if (is_thinking && (millis() - last_anim_ms >= 90)) {
    last_anim_ms = millis();
    anim_row += anim_dir;
    if (anim_row >= 7) { anim_row = 7; anim_dir = -1; }
    if (anim_row <= 0) { anim_row = 0; anim_dir = 1; }
    renderMatrix(current_crate_mask, true, anim_row);
    matrix_dirty = false;
  } else if (matrix_dirty) {
    renderMatrix(current_crate_mask, is_thinking, is_thinking ? anim_row : -1);
    matrix_dirty = false;
  }
}
