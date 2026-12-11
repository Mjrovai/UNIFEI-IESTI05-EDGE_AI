#include "Arduino_RouterBridge.h"
#include "Arduino_LED_Matrix.h"   // bundled with the UNO Q core (as in Lab W12)
#include <DHT.h>

#define DHTPIN  2
#define DHTPIN2 4      // DHT22 #2
#define DHTTYPE DHT22

const int BTN_PIN  = 3;   // button 1: next plant
const int BTN2_PIN = 5;   // button 2: watered
const int LDR_PIN  = A0;  // LDR divider: LDR to 3.3 V, 4k7 to GND
const int ADC_BITS = 12;  // ADC resolution; light_classes in config.yaml are in these counts (0-4095)
const int NUM_PLANTS = 3; // must match the number of plants in config.yaml
const int LED_R  = 9;    // red   = alert
const int LED_Y   = 10;   // amber = attention
const int LED_G   = 11;   // green = ok

DHT dht(DHTPIN, DHTTYPE);     // #1: ambient temperature and humidity
DHT dht2(DHTPIN2, DHTTYPE);   // #2: its humidity stands in for soil moisture (simulated)

unsigned long lastReading = 0;
const unsigned long READING_PERIOD_MS = 30000;
bool reading_now = false;   // set by a button: take a reading on the next loop pass

// ── Button state with debounce ──────────────────────────────
const unsigned long DEBOUNCE_MS = 50;

// Button 1 (D3): selects the next plant. (Lab: toggled water_state.)
int  plant_index = 0;
int  last_btn_reading = HIGH;
int  btn_state        = HIGH;
unsigned long last_debounce_time = 0;

void updateButton() {
  int reading = digitalRead(BTN_PIN);
  if (reading != last_btn_reading) {
    last_debounce_time = millis();
  }
  if ((millis() - last_debounce_time) > DEBOUNCE_MS) {
    if (reading != btn_state) {
      btn_state = reading;
      if (btn_state == LOW) {            // falling edge = press
        plant_index = (plant_index + 1) % NUM_PLANTS;
        Serial.print("[btn] plant_index -> ");
        Serial.println(plant_index);
        showPlant();                     // matrix shows the new plant number
        reading_now = true;              // measure and report now, so the new plant shows its state at once
      }
    }
  }
  last_btn_reading = reading;
}

// Button 2 (D5): "watered" event. Same debounce logic, own state variables.
bool watered = false;
int  last_btn2_reading = HIGH;
int  btn2_state        = HIGH;
unsigned long last_debounce2_time = 0;

void updateButton2() {
  int reading = digitalRead(BTN2_PIN);
  if (reading != last_btn2_reading) {
    last_debounce2_time = millis();
  }
  if ((millis() - last_debounce2_time) > DEBOUNCE_MS) {
    if (reading != btn2_state) {
      btn2_state = reading;
      if (btn2_state == LOW) {           // falling edge = press
        watered = true;                  // cleared after the event is sent
        reading_now = true;              // send it now, not at the next 30 s reading
        Serial.println("[btn] watered");
      }
    }
  }
  last_btn2_reading = reading;
}

// Current LED state.
bool led_r_on = false, led_y_on = false, led_g_on = false;

void setLEDs(bool r, bool y, bool g) {
  led_r_on = r; led_y_on = y; led_g_on = g;
  digitalWrite(LED_R, r ? HIGH : LOW);
  digitalWrite(LED_Y, y ? HIGH : LOW);
  digitalWrite(LED_G, g ? HIGH : LOW);
}

// ── LED matrix (second actuator type): shows the selected plant ──
// 8 rows x 13 columns, 0 = off, 1 = on. Row 0 is the top row, column 0 the left column.
// Adapted from the Lab W12 / agentic chapter sketch (read from a summary of the page:
// CHECK against Section 7 of the chapter and your Lab W12 sketch).
ArduinoLEDMatrix matrix;
uint8_t frame[8][13];

void clearFrame() { memset(frame, 0, sizeof(frame)); }

// Single place that sends the frame to the matrix. If the image shows up mirrored
// or flipped on the board, fix the orientation here (see the chapter's note).
void drawFrame() { matrix.renderBitmap(frame, 8, 13); }

// Minimal 3x5 font for digits 0-9 (one row per entry, 3 bits per row), drawn at rows 1-5, columns 5-7.
const uint8_t DIGIT_FONT[10][5] = {
  {0b111,0b101,0b101,0b101,0b111}, // 0
  {0b010,0b110,0b010,0b010,0b111}, // 1
  {0b111,0b001,0b111,0b100,0b111}, // 2
  {0b111,0b001,0b111,0b001,0b111}, // 3
  {0b101,0b101,0b111,0b001,0b001}, // 4
  {0b111,0b100,0b111,0b001,0b111}, // 5
  {0b111,0b100,0b111,0b101,0b111}, // 6
  {0b111,0b001,0b010,0b010,0b010}, // 7
  {0b111,0b101,0b111,0b101,0b111}, // 8
  {0b111,0b101,0b111,0b001,0b111}, // 9
};

void showDigit(int d) {
  clearFrame();
  if (d < 0 || d > 9) { drawFrame(); return; }
  for (int row = 0; row < 5; row++) {
    for (int col = 0; col < 3; col++) {
      if ((DIGIT_FONT[d][row] >> (2 - col)) & 1) frame[row + 1][col + 5] = 1;
    }
  }
  drawFrame();
}

// The matrix always shows which plant is selected (1..NUM_PLANTS). The LEDs show the status.
void showPlant() { showDigit(plant_index + 1); }

// ── Watering feedback: drop animation on the matrix (non-blocking) ──
// The MPU calls "water_drop" over the Bridge after a successful watering (button or agent).
// The Bridge callback only sets a flag; drawing happens in loop() through updateDrop(),
// so the matrix is never touched from the Bridge thread. Uses millis(), not delay().
const unsigned long DROP_MS = 2000;
volatile bool drop_requested = false;
bool drop_active = false;
unsigned long drop_until = 0;

// Drop shape over all 8 rows, columns 3..9: pointed top, round bottom.
//   ......#......
//   .....###.....
//   ....#####....
//   ...#######...
//   ...#######...
//   ...#######...
//   ....#####....
//   .....###.....
const uint8_t DROP_SHAPE[8][2] = {   // {first column, last column} lit in each row
  {6, 6}, {5, 7}, {4, 8}, {3, 9}, {3, 9}, {3, 9}, {4, 8}, {5, 7}
};

void drawDrop() {
  clearFrame();
  for (int row = 0; row < 8; row++) {
    for (int col = DROP_SHAPE[row][0]; col <= DROP_SHAPE[row][1]; col++) frame[row][col] = 1;
  }
  drawFrame();
}

void water_drop() { drop_requested = true; }   // Bridge callback: only sets the flag

void updateDrop() {
  if (drop_requested) {
    drop_requested = false;
    drop_active = true;
    drop_until = millis() + DROP_MS;
    drawDrop();
  } else if (drop_active && (long)(millis() - drop_until) >= 0) {
    drop_active = false;
    showPlant();                     // back to the plant number
  }
}

// Print float as "X.YY" without depending on dtostrf or printf-float support.
void printFloat2(float v) {
  if (isnan(v)) { Serial.print("nan"); return; }
  if (v < 0)    { Serial.print("-"); v = -v; }
  int whole = (int)v;
  int frac  = (int)((v - whole) * 100.0f + 0.5f);
  if (frac >= 100) { whole++; frac -= 100; }
  Serial.print(whole);
  Serial.print(".");
  if (frac < 10) Serial.print("0");
  Serial.print(frac);
}

void setup() {
  pinMode(LED_R, OUTPUT);
  pinMode(LED_Y, OUTPUT);
  pinMode(LED_G, OUTPUT);
  pinMode(BTN_PIN, INPUT_PULLUP);
  pinMode(BTN2_PIN, INPUT_PULLUP);

  Serial.begin(115200);
  analogReadResolution(ADC_BITS);
  dht.begin();
  dht2.begin();
  matrix.begin();
  showPlant();
  Bridge.begin();
  Bridge.provide_safe("water_drop", water_drop);   // MPU -> MCU: show the watering drop

  // boot blink
  for (int i = 0; i < 3; i++) {
    setLEDs(true, true, true);  delay(150);
    setLEDs(false, false, false); delay(150);
  }
  setLEDs(false, false, true);  // green = ready
}

void loop() {
  updateButton();   // poll buttons every loop pass
  updateButton2();
  updateDrop();     // non-blocking watering animation

  if (!reading_now && millis() - lastReading < READING_PERIOD_MS) return;
  reading_now = false;
  lastReading = millis();

  float temp_c       = dht.readTemperature();
  float humidity_pct = dht.readHumidity();
  float soil_hum_pct = dht2.readHumidity();   // air humidity of sensor #2, used as SIMULATED soil moisture
  int   ldr_adc      = analogRead(LDR_PIN);   // raw ADC; the MPU classifies it as low / average / bright

  if (isnan(temp_c) || isnan(humidity_pct) || isnan(soil_hum_pct)) {
    Serial.println("DHT22 read failed");
    setLEDs(true, true, false);  // R+Y = sensor error
    return;
  }

  Serial.print("Reporting: ");
  printFloat2(temp_c);       Serial.print("C, ");
  printFloat2(humidity_pct); Serial.print("%, soil_sim=");
  printFloat2(soil_hum_pct); Serial.print("%, ldr=");
  Serial.print(ldr_adc);     Serial.print(", plant=");
  Serial.print(plant_index); Serial.print(", watered=");
  Serial.println(watered ? "yes" : "no");

  setLEDs(true, true, true);   // all three on = waiting for the MPU

  // Bridge.call() returns an RpcCall object — do NOT assign to String or use >>.
  // Use .result(var) to extract the return value: returns true on success.
  float level_f = -1.0f;
  // Only primitives cross the bridge. The MPU converts the raw values and applies the rules.
  RpcCall rpc = Bridge.call("report", temp_c, humidity_pct, soil_hum_pct,
                            (float)ldr_adc, (float)plant_index, watered);

  if (rpc.result(level_f)) {
    watered = false;                        // "watered" event delivered; clear it
    int level = (int)(level_f + 0.5f);   // 0 = ok, 1 = attention, 2 = alert

    Serial.print("[result] level=");
    Serial.println(level);

    if      (level == 0) setLEDs(false, false, true);   // green  — ok
    else if (level == 1) setLEDs(false, true,  false);  // yellow — attention
    else if (level == 2) setLEDs(true,  false, false);  // red    — alert
    else                     setLEDs(true,  false, true);   // R+G    — unexpected
  } else {
    Serial.print("[rpc error] code=");
    Serial.println(rpc.getErrorCode());
    Serial.print("[rpc error] msg=");
    Serial.println(rpc.getErrorMessage());
    setLEDs(true, false, true);   // R+G = RPC-level error
  }
}