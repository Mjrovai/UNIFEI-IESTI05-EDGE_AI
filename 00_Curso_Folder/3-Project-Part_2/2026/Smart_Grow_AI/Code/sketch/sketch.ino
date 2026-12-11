
#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>
#include <DHT.h>

#define DHT_PIN 2
#define DHT_TYPE DHT22
#define LED_GREEN 4
#define LED_YELLOW 5
#define LED_RED 6
#define LDR_PIN A0

DHT dht(DHT_PIN, DHT_TYPE);
Arduino_LED_Matrix matrix;

float temperature = NAN;
float humidity = NAN;
int lightValue = 0;

uint8_t frame[104];

const char* patterns[3][8] = {
  {
    "0000000000000",
    "0000000000100",
    "0000000001000",
    "0010000010000",
    "0001000100000",
    "0000101000000",
    "0000010000000",
    "0000000000000"
  },
  {
    "0000000000000",
    "0000000000000",
    "0000000000000",
    "0001001001000",
    "0001001001000",
    "0000000000000",
    "0000000000000",
    "0000000000000"
  },
  {
    "0000000000000",
    "0000001000000",
    "0000001000000",
    "0000001000000",
    "0000001000000",
    "0000000000000",
    "0000001000000",
    "0000000000000"
  }
};

bool setMatrix(int state) {
  if (state < 0 || state > 2) {
    return false;
  }

  for (int y = 0; y < 8; y++) {
    for (int x = 0; x < 13; x++) {
      frame[y * 13 + x] = 
        patterns[state][y][x] == '1';
    }
  }

  matrix.draw(frame);
  return true;
}

float getTemperature() {
  return temperature;
}

float getHumidity() {
  return humidity;
}

int getLight() {
  return lightValue;
}


bool setLeds(bool green, bool yellow, bool red) {
  digitalWrite(LED_GREEN, green);
  digitalWrite(LED_YELLOW, yellow);
  digitalWrite(LED_RED, red);
  return true;
}

void setup() {
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  pinMode(LDR_PIN, INPUT);

  setLeds(false, false, false);

  analogReadResolution(12);
  dht.begin();

  matrix.begin();
  matrix.setGrayscaleBits(1);
  setMatrix(1);

  Bridge.begin();

  Bridge.provide("get_temperature", getTemperature);
  Bridge.provide("get_humidity", getHumidity);
  Bridge.provide("get_light", getLight);
  Bridge.provide("set_leds", setLeds);
  Bridge.provide("set_matrix", setMatrix);
}

void loop() {
  static unsigned long lastRead = 0;

  lightValue = analogRead(LDR_PIN);

  if (millis() - lastRead >= 2500) {
    lastRead = millis();

    temperature = dht.readTemperature();
    humidity = dht.readHumidity();
  }

  delay(50);
}
