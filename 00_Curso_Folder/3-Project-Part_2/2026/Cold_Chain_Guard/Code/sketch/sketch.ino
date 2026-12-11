#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>
#include <DHT.h>
#include <math.h>

#define DHT_PIN     2
#define DHT_TYPE    DHT22
#define DOOR_PIN    3
#define LED_RED     9
#define LED_YELLOW  10
#define LED_GREEN   11

const unsigned long HEARTBEAT_MS   = 120000;
const unsigned long SENSOR_POLL_MS = 2000;
const unsigned long DOOR_TICK_MS   = 1000; // Atualiza dashboard a cada 1s enquanto aberta
const unsigned long DEBOUNCE_MS    = 50;

DHT dht(DHT_PIN, DHT_TYPE);
Arduino_LED_Matrix matrix;

bool lastRawDoorState          = HIGH;
bool stableDoorOpen            = false;
unsigned long lastDebounceTime = 0;
unsigned long doorOpenStartMs  = 0;
unsigned long lastDoorTickMs   = 0;
int lastDoorTier               = 0;

unsigned long lastEvalMs = 0;
unsigned long lastPollMs = 0;
float cachedTempC        = NAN;
float cachedHumPct       = NAN;
float lastSentTemp       = -999.0f;
float lastSentHum        = -999.0f;
int lastAppliedRisk      = 0;

uint8_t ICON_OK[8][13] = {
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,1,0,0},
  {0,0,0,0,0,0,0,0,0,1,1,0,0},
  {0,0,0,0,0,0,0,0,1,1,0,0,0},
  {0,0,1,0,0,0,0,1,1,0,0,0,0},
  {0,0,1,1,0,0,1,1,0,0,0,0,0},
  {0,0,0,1,1,1,1,0,0,0,0,0,0},
  {0,0,0,0,1,1,0,0,0,0,0,0,0}
};

uint8_t ICON_WARN[8][13] = {
  {0,0,0,0,0,0,1,0,0,0,0,0,0},
  {0,0,0,0,0,1,1,1,0,0,0,0,0},
  {0,0,0,0,1,0,1,0,1,0,0,0,0},
  {0,0,0,1,0,0,1,0,0,1,0,0,0},
  {0,0,1,0,0,0,1,0,0,0,1,0,0},
  {0,1,0,0,0,0,0,0,0,0,0,1,0},
  {1,1,1,1,1,1,1,1,1,1,1,1,1},
  {0,0,0,0,0,0,0,0,0,0,0,0,0}
};

uint8_t ICON_CRIT[8][13] = {
  {0,0,1,0,0,0,0,0,0,0,1,0,0},
  {0,0,0,1,0,0,0,0,0,1,0,0,0},
  {0,0,0,0,1,0,0,0,1,0,0,0,0},
  {0,0,0,0,0,1,0,1,0,0,0,0,0},
  {0,0,0,0,0,0,1,0,0,0,0,0,0},
  {0,0,0,0,0,1,0,1,0,0,0,0,0},
  {0,0,0,0,1,0,0,0,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,0,1,0,0,0}
};

uint8_t ICON_DOOR[8][13] = {
  {0,0,0,1,1,1,1,1,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,1,0,0,0,0},
  {0,0,0,1,0,0,0,1,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,1,0,0,0,0},
  {0,0,0,1,0,0,0,0,1,0,0,0,0},
  {0,0,0,1,1,1,1,1,1,0,0,0,0}
};

uint8_t ICON_THINK[8][13] = {
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,1,1,0,1,1,0,1,1,0,0,0},
  {0,0,1,1,0,1,1,0,1,1,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,0,0,0},
  {0,0,0,0,0,0,0,0,0,0,0,0,0}
};

void applyRiskVisuals(int riskCode) {
  lastAppliedRisk = riskCode;
  digitalWrite(LED_RED,    riskCode == 2 ? HIGH : LOW);
  digitalWrite(LED_YELLOW, riskCode == 1 ? HIGH : LOW);
  digitalWrite(LED_GREEN,  riskCode == 0 ? HIGH : LOW);

  if (riskCode == 2)      matrix.renderBitmap(ICON_CRIT, 8, 13);
  else if (riskCode == 1) matrix.renderBitmap(ICON_WARN, 8, 13);
  else                    matrix.renderBitmap(ICON_OK, 8, 13);
}

void set_risk_visuals(int riskCode) {
  applyRiskVisuals(riskCode);
  lastEvalMs = millis();
}

int localMeatRisk(float tempC, float humPct, bool doorOpen, int doorOpenSec) {
  int risk = 0;

  if (isnan(tempC) || tempC < -40.0f || tempC < -1.0f || tempC > 4.0f) {
    risk = max(risk, 2);
  } else if (tempC < 0.0f || tempC > 2.0f) {
    risk = max(risk, 1);
  }

  if (!isnan(humPct)) {
    if (humPct >= 88.0f)      risk = max(risk, 2);
    else if (humPct >= 80.0f) risk = max(risk, 1);
  }

  if (doorOpen) {
    if (doorOpenSec >= 45)      risk = max(risk, 2);
    else if (doorOpenSec >= 20) risk = max(risk, 1);
  }
  return risk;
}

int getDoorOpenSeconds() {
  if (!stableDoorOpen || doorOpenStartMs == 0) return 0;
  return (int)((millis() - doorOpenStartMs) / 1000UL);
}

void sendDoorRealtimeAlert(bool isOpen, int doorSec, bool persistLog) {
  float sendTemp = isnan(cachedTempC)  ? -99.0f : cachedTempC;
  float sendHum  = isnan(cachedHumPct) ? -1.0f  : cachedHumPct;
  auto rpc = Bridge.call("door_alert", sendTemp, sendHum, isOpen ? 1 : 0, doorSec, persistLog ? 1 : 0);
  float code = -1.0f;
  rpc.result(code);
}

int updateDoorState(int &closedDurationSec) {
  closedDurationSec = 0;
  bool raw = digitalRead(DOOR_PIN);
  if (raw != lastRawDoorState) {
    lastDebounceTime = millis();
    lastRawDoorState = raw;
  }
  if ((millis() - lastDebounceTime) > DEBOUNCE_MS) {
    bool isOpen = (raw == LOW);
    if (isOpen != stableDoorOpen) {
      if (isOpen) {
        stableDoorOpen = true;
        doorOpenStartMs = millis();
        lastDoorTickMs = millis();
        lastDoorTier = 0;
        digitalWrite(LED_BUILTIN, LOW);
        digitalWrite(LED_YELLOW, HIGH);
        digitalWrite(LED_GREEN, LOW);
        matrix.renderBitmap(ICON_DOOR, 8, 13);
        sendDoorRealtimeAlert(true, 0, true);
        Serial.println("[door] ABERTA (alerta imediato sem SLM)");
        return 1;
      } else {
        closedDurationSec = getDoorOpenSeconds();
        stableDoorOpen = false;
        doorOpenStartMs = 0;
        lastDoorTier = 0;
        digitalWrite(LED_BUILTIN, HIGH);
        applyRiskVisuals(localMeatRisk(cachedTempC, cachedHumPct, false, 0));
        sendDoorRealtimeAlert(false, closedDurationSec, true);
        Serial.print("[door] FECHADA apos ");
        Serial.print(closedDurationSec);
        Serial.println("s");
        return 2;
      }
    }
  }
  return 0;
}

void runEvaluation(float tempC, float humPct, bool doorOpenFlag, int doorSec) {
  int immediateRisk = localMeatRisk(tempC, humPct, doorOpenFlag, doorSec);
  applyRiskVisuals(immediateRisk);
  matrix.renderBitmap(ICON_THINK, 8, 13);

  float sendTemp = isnan(tempC)  ? -99.0f : tempC;
  float sendHum  = isnan(humPct) ? -1.0f  : humPct;
  lastSentTemp = sendTemp;
  lastSentHum  = sendHum;
  lastEvalMs   = millis();

  auto rpc = Bridge.call("evaluate", sendTemp, sendHum, doorOpenFlag ? 1 : 0, doorSec);
  float riskCode = -1.0f;

  if (rpc.result(riskCode) && (riskCode == 0.0f || riskCode == 1.0f || riskCode == 2.0f)) {
    applyRiskVisuals((int)riskCode);
  } else {
    applyRiskVisuals(immediateRisk);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(DOOR_PIN, INPUT_PULLUP);
  pinMode(LED_RED, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);

  dht.begin();
  matrix.begin();
  Bridge.begin();
  Bridge.provide_safe("set_risk_visuals", set_risk_visuals);

  cachedTempC  = dht.readTemperature();
  cachedHumPct = dht.readHumidity();
  applyRiskVisuals(0);
  lastEvalMs = millis() - HEARTBEAT_MS + 10000;
}

void loop() {
  unsigned long now = millis();

  // Atualiza cache do DHT22 a cada 2s (respeita limite fisico do sensor)
  if (now - lastPollMs >= SENSOR_POLL_MS) {
    lastPollMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t)) cachedTempC  = t;
    if (!isnan(h)) cachedHumPct = h;
  }

  int closedDurationSec = 0;
  int doorEvent = updateDoorState(closedDurationSec);

  // Caminho critico da porta: 100% tempo real, SEM chamar o SLM enquanto aberta
  if (stableDoorOpen) {
    int doorSec = getDoorOpenSeconds();
    int currentDoorTier = 0;
    if (doorSec >= 45)      currentDoorTier = 2;
    else if (doorSec >= 20) currentDoorTier = 1;

    bool tierEscalated = (currentDoorTier > lastDoorTier);
    if (tierEscalated) {
      lastDoorTier = currentDoorTier;
      applyRiskVisuals(currentDoorTier);
      sendDoorRealtimeAlert(true, doorSec, true);
      lastDoorTickMs = now;
    } else if (now - lastDoorTickMs >= DOOR_TICK_MS) {
      lastDoorTickMs = now;
      sendDoorRealtimeAlert(true, doorSec, false);
    }
    delay(20);
    return;
  }

  // Porta fechada: avaliacao SLM+RAG apenas pos-incidente (>=20s), delta termico ou heartbeat
  bool postDoorIncident = (doorEvent == 2 && closedDurationSec >= 20);
  bool heartbeatDue     = (now - lastEvalMs >= HEARTBEAT_MS);
  bool deltaTrigger     = (!isnan(cachedTempC) && fabs(cachedTempC - lastSentTemp) >= 1.0f) ||
                          (!isnan(cachedHumPct) && fabs(cachedHumPct - lastSentHum) >= 5.0f);

  if (postDoorIncident || heartbeatDue || deltaTrigger) {
    runEvaluation(cachedTempC, cachedHumPct, false, postDoorIncident ? closedDurationSec : 0);
  }

  delay(20);
}
