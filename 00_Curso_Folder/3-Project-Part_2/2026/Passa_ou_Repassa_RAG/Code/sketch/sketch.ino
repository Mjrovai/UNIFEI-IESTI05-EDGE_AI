#include "Arduino_RouterBridge.h"
#include "Arduino_LED_Matrix.h"
#include <cstring>
#include <vector>

namespace {
constexpr uint8_t LED_GREEN = 2;
constexpr uint8_t LED_YELLOW = 3;
constexpr uint8_t LED_RED = 4;
constexpr uint8_t BUTTON_J1 = 5;
constexpr uint8_t BUTTON_J2 = 6;
constexpr uint8_t POT_PIN = A0;
constexpr size_t MATRIX_ROWS = 8;
constexpr size_t MATRIX_COLS = 13;
constexpr size_t FRAME_SIZE = MATRIX_ROWS * MATRIX_COLS;
constexpr unsigned long DEBOUNCE_MS = 50;
constexpr unsigned long PLAYER_FLASH_MS = 800;
constexpr unsigned long PLAYER_FLASH_INTERVAL_MS = 100;
constexpr size_t POT_SAMPLE_COUNT = 16;
constexpr uint16_t POT_ADC_HYSTERESIS = 20;

enum DisplayMode : uint8_t {
  MODE_OPEN = 0,
  MODE_LOCKED = 1,
  MODE_CORRECT = 2,
  MODE_WRONG = 3,
  MODE_FINISHED = 4,
  MODE_SELECTION = 5,
  MODE_GENERATING = 6
};

struct ButtonState {
  uint8_t pin;
  uint8_t player;
  bool stableState;
  bool lastRawState;
  unsigned long lastChange;
};

struct Glyph {
  char character;
  const char *rows[7];
};

Arduino_LED_Matrix matrix;
uint8_t frame[FRAME_SIZE] = {0};
ButtonState buttons[] = {
    {BUTTON_J1, 1, HIGH, HIGH, 0},
    {BUTTON_J2, 2, HIGH, HIGH, 0},
};
const Glyph glyphs[] = {
    {'A', {"01110", "10001", "10001", "11111", "10001", "10001", "10001"}},
    {'B', {"11110", "10001", "10001", "11110", "10001", "10001", "11110"}},
    {'C', {"01111", "10000", "10000", "10000", "10000", "10000", "01111"}},
    {'D', {"11110", "10001", "10001", "10001", "10001", "10001", "11110"}},
    {'1', {"00100", "01100", "00100", "00100", "00100", "00100", "01110"}},
    {'2', {"01110", "10001", "00001", "00010", "00100", "01000", "11111"}},
    {'?', {"01110", "10001", "00001", "00010", "00100", "00000", "00100"}},
    {'X', {"10001", "10001", "01010", "00100", "01010", "10001", "10001"}},
    {'Y', {"00001", "00010", "00010", "10100", "10100", "01000", "01000"}},
};

volatile uint8_t requestedMode = MODE_OPEN;
volatile uint8_t requestedPlayer = 0;
volatile uint8_t requestedOption = 0;
volatile uint32_t requestedGeneration = 0;

uint8_t displayMode = MODE_OPEN;
uint8_t answererPlayer = 0;
uint8_t selectedOption = 0;
uint32_t seenGeneration = 0;
unsigned long displayStartedAt = 0;
uint16_t potSamples[POT_SAMPLE_COUNT] = {0};
uint32_t potSampleSum = 0;
size_t potSampleIndex = 0;
volatile uint8_t potOption = 0;
volatile uint16_t potReading = 0;
volatile bool potReadingValid = false;
uint8_t lastReportedPotOption = 0;
}  // namespace

void drawFrame(std::vector<uint8_t> nextFrame) {
  const size_t count = min(nextFrame.size(), FRAME_SIZE);
  if (count > 0) {
    memcpy(frame, nextFrame.data(), count);
  }
  if (count < FRAME_SIZE) {
    memset(frame + count, 0, FRAME_SIZE - count);
  }
}

void setLeds(bool green, bool yellow, bool red) {
  digitalWrite(LED_GREEN, green ? HIGH : LOW);
  digitalWrite(LED_YELLOW, yellow ? HIGH : LOW);
  digitalWrite(LED_RED, red ? HIGH : LOW);
}

void setGameState(int mode, int player, int option) {
  requestedPlayer = static_cast<uint8_t>(player);
  requestedOption = static_cast<uint8_t>(option % 4);
  requestedMode = static_cast<uint8_t>(mode);
  requestedGeneration++;
}

int getPotOption() {
  return static_cast<int>(potOption);
}

int getPotReading() {
  return potReadingValid ? static_cast<int>(potReading) : -1;
}

void drawGlyph(char character) {
  memset(frame, 0, FRAME_SIZE);
  const Glyph *glyph = nullptr;
  for (const Glyph &candidate : glyphs) {
    if (candidate.character == character) {
      glyph = &candidate;
      break;
    }
  }
  if (glyph == nullptr) {
    return;
  }

  constexpr size_t LEFT = 4;
  for (size_t row = 0; row < 7; row++) {
    for (size_t column = 0; column < 5; column++) {
      if (glyph->rows[row][column] == '1') {
        frame[row * MATRIX_COLS + LEFT + column] = 7;
      }
    }
  }
}

char optionLetter(uint8_t option) {
  static const char letters[] = {'A', 'B', 'C', 'D'};
  return letters[option % 4];
}

uint8_t optionForAnalog(uint16_t value) {
  if (value > 1023) {
    value = 1023;
  }
  return static_cast<uint8_t>(value / 256);
}

uint8_t stableOptionForAnalog(uint16_t value, uint8_t currentOption) {
  while (currentOption < 3 &&
         value >= (currentOption + 1) * 256 + POT_ADC_HYSTERESIS) {
    currentOption++;
  }
  while (currentOption > 0 &&
         value < currentOption * 256 - POT_ADC_HYSTERESIS) {
    currentOption--;
  }
  return currentOption;
}

void updatePotentiometer() {
  const int rawReading = analogRead(POT_PIN);
  if (rawReading < 0 || rawReading > 1023) {
    potReadingValid = false;
    return;
  }
  const uint16_t reading = static_cast<uint16_t>(rawReading);
  potReading = reading;
  potReadingValid = true;
  potSampleSum -= potSamples[potSampleIndex];
  potSamples[potSampleIndex] = reading;
  potSampleSum += reading;
  potSampleIndex = (potSampleIndex + 1) % POT_SAMPLE_COUNT;

  const uint16_t filteredReading =
      static_cast<uint16_t>(potSampleSum / POT_SAMPLE_COUNT);
  const uint8_t nextOption =
      stableOptionForAnalog(filteredReading, potOption);
  if (nextOption != potOption) {
    potOption = nextOption;
    if (displayMode == MODE_LOCKED) {
      selectedOption = potOption;
    }
  }
  if (nextOption != lastReportedPotOption) {
    lastReportedPotOption = potOption;
    Bridge.notify("pot_change", static_cast<int>(potOption));
  }
}

void processButton(ButtonState &button, unsigned long now) {
  const bool rawState = digitalRead(button.pin);
  if (rawState != button.lastRawState) {
    button.lastRawState = rawState;
    button.lastChange = now;
  }
  if (now - button.lastChange < DEBOUNCE_MS ||
      rawState == button.stableState) {
    return;
  }

  button.stableState = rawState;
  if (button.stableState != LOW) {
    return;
  }

  if (displayMode == MODE_LOCKED) {
    if (answererPlayer == button.player) {
      Bridge.notify("confirm_answer", static_cast<int>(button.player));
    }
    return;
  }
  if (displayMode != MODE_OPEN) {
    return;
  }

  bool claimed = false;
  if (Bridge.call("button_pressed", static_cast<int>(button.player),
                  static_cast<int>(potOption))
          .result(claimed) &&
      claimed) {
    answererPlayer = button.player;
    selectedOption = potOption;
    displayMode = MODE_LOCKED;
    displayStartedAt = now;
    lastReportedPotOption = potOption;
  }
}

void setup() {
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  pinMode(BUTTON_J1, INPUT_PULLUP);
  pinMode(BUTTON_J2, INPUT_PULLUP);
  analogReadResolution(10);
  setLeds(false, true, false);

  matrix.begin();
  matrix.setGrayscaleBits(3);
  drawGlyph('?');

  bool samplesValid = true;
  for (size_t index = 0; index < POT_SAMPLE_COUNT; index++) {
    const int rawReading = analogRead(POT_PIN);
    if (rawReading < 0 || rawReading > 1023) {
      samplesValid = false;
      potSamples[index] = 0;
      continue;
    }
    potSamples[index] = static_cast<uint16_t>(rawReading);
    potSampleSum += potSamples[index];
  }
  potReadingValid = samplesValid;
  if (samplesValid) {
    potOption = optionForAnalog(
        static_cast<uint16_t>(potSampleSum / POT_SAMPLE_COUNT));
    potReading = static_cast<uint16_t>(potSampleSum / POT_SAMPLE_COUNT);
  }
  selectedOption = potOption;
  lastReportedPotOption = potOption;

  Bridge.begin();
  Bridge.provide("display_frame", drawFrame);
  Bridge.provide_safe("set_leds", setLeds);
  Bridge.provide("set_game_state", setGameState);
  Bridge.provide("get_pot_option", getPotOption);
  Bridge.provide("get_pot_reading", getPotReading);
  Bridge.notify("set_game_state", static_cast<int>(MODE_OPEN), 0,
                static_cast<int>(potOption));
}

void loop() {
  const unsigned long now = millis();

  if (requestedGeneration != seenGeneration) {
    seenGeneration = requestedGeneration;
    const uint8_t incomingMode = requestedMode;
    if (incomingMode == MODE_SELECTION && displayMode == MODE_LOCKED) {
      selectedOption = requestedOption;
      lastReportedPotOption = potOption;
    } else {
      displayMode = incomingMode;
      answererPlayer = requestedPlayer;
      selectedOption = requestedOption;
      displayStartedAt = now;
      if (displayMode == MODE_OPEN) {
        answererPlayer = 0;
        selectedOption = potOption;
        lastReportedPotOption = potOption;
      } else if (displayMode == MODE_LOCKED) {
        lastReportedPotOption = selectedOption;
      }
    }
  }

  processButton(buttons[0], now);
  processButton(buttons[1], now);
  updatePotentiometer();

  const bool waiting = displayMode == MODE_GENERATING ||
                       displayMode == MODE_OPEN || displayMode == MODE_LOCKED;
  setLeds(displayMode == MODE_CORRECT, waiting, displayMode == MODE_WRONG);

  if (displayMode == MODE_GENERATING) {
    drawGlyph('?');
  } else if (displayMode == MODE_OPEN) {
    drawGlyph(optionLetter(potOption));
  } else if (displayMode == MODE_LOCKED) {
    if (now - displayStartedAt < PLAYER_FLASH_MS) {
      const bool visible = (now / PLAYER_FLASH_INTERVAL_MS) % 2 == 0;
      drawGlyph(visible ? (answererPlayer == 1 ? '1' : '2') : ' ');
    } else {
      drawGlyph(optionLetter(selectedOption));
    }
  } else if (displayMode == MODE_CORRECT) {
    drawGlyph('Y');
  } else if (displayMode == MODE_WRONG) {
    drawGlyph('X');
  } else if (displayMode == MODE_FINISHED) {
    drawGlyph(answererPlayer == 1 ? '1' : answererPlayer == 2 ? '2' : '?');
  }

  matrix.draw(frame);
  delay(10);
}
