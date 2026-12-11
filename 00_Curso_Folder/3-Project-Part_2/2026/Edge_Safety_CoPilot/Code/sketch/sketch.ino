#include "Arduino_RouterBridge.h"
#include <stdio.h>

extern "C" void matrixBegin();
extern "C" void matrixWrite(const uint32_t* buf);

// Hardware pinout matching physical breadboard assembly
const pin_size_t PIN_MQ2_A0    = A0;  // MQ-2 analog out via R1=4.7k / R2=4.7k voltage divider (E7)
const pin_size_t PIN_LED_BLUE  = D4;  // Blue LED via R5=4.7k resistor (E32)
const pin_size_t PIN_LED_RED   = D5;  // Red LED via R6=4.7k resistor (E41)
const pin_size_t PIN_TRIG      = D6;  // HC-SR04 TRIG directly on UNO D6
const pin_size_t PIN_ECHO      = D7;  // HC-SR04 ECHO via R3=4.7k / R4=4.7k voltage divider (E20)
const pin_size_t PIN_BUZZER    = D9;  // Passive buzzer (+) via R7=1k resistor (E50)
const pin_size_t PIN_BUZZER_N  = D10; // Optional passive buzzer (-) for differential drive

// LED states
enum LedState : uint8_t {
    LED_NORMAL   = 0,
    LED_WARNING  = 1,
    LED_CRITICAL = 2,
    LED_OFF      = 3
};

// LSB-first 8x13 LED Matrix frames
const uint32_t FRAME_OFF[4]   = { 0x00000000, 0x00000000, 0x00000000, 0x00000000 };
const uint32_t FRAME_OK[4]    = { 0x84A4291E, 0x5211908C, 0x04479242, 0x00000000 };
const uint32_t FRAME_MED[4]   = { 0x60630000, 0x4040000C, 0x007C0410, 0x00000000 };
const uint32_t FRAME_ALERT[4] = { 0x801C00E0, 0x04007003, 0x00380000, 0x00000007 };

// Double-buffered telemetry and diagnostic JSON (keeps RouterBridge 500-byte RPC stack safe)
char g_telemetry_buf[2][192];
volatile uint8_t g_active_buf = 0;
char g_diag_buf[2][224];
volatile uint8_t g_active_diag = 0;

// Shared state between RPC callbacks and loop()
volatile uint8_t g_target_led    = LED_NORMAL;
volatile bool    g_led_dirty     = true;
volatile bool    g_buzzer_active = false;
volatile bool    g_buzzer_dirty  = false;

uint8_t       g_current_led      = LED_NORMAL;
bool          g_buzzer_was_on    = false;
bool          g_buzzer_tone_high = false;
unsigned long g_last_tone_ms     = 0;
unsigned long g_last_sample_ms   = 0;

// Zephyr k_timer passive buzzer driver (replaces fragile core tone())
struct k_timer g_buz_timer;
volatile bool g_buz_phase = false;

// Hardware diagnostics
int           g_echo_idle     = 0;
int           g_echo_pu       = -1; // 1=ECHO pin floating/open, 0=pulled down by divider/GND
uint8_t       g_echo_err      = 1;  // 0=ok, 1=no_rise, 2=stuck_high, 3=out_of_range
unsigned long g_last_pulse_us = 0;
uint32_t      g_n_ok          = 0;
uint32_t      g_n_no_rise     = 0;
uint32_t      g_n_stuck       = 0;
int           g_a0_raw        = 0;
int           g_a0_mv         = 0;
int           g_a0_spread     = 0;

// 3-sample ring buffer for HC-SR04 median filtering
float   g_dist_hist[3]     = { -1.0f, -1.0f, -1.0f };
uint8_t g_dist_idx         = 0;
uint8_t g_consec_timeouts  = 3;

static const char* led_state_name(uint8_t state) {
    switch (state) {
        case LED_NORMAL:   return "normal";
        case LED_WARNING:  return "warning";
        case LED_CRITICAL: return "critical";
        default:           return "off";
    }
}

static void setRGB(bool r, bool g, bool b) {
    // Active LOW on Arduino UNO Q built-in RGB LEDs (LED3 & LED4)
    digitalWrite(LED3_R, r ? LOW : HIGH);
    digitalWrite(LED3_G, g ? LOW : HIGH);
    digitalWrite(LED3_B, b ? LOW : HIGH);
    digitalWrite(LED4_R, r ? LOW : HIGH);
    digitalWrite(LED4_G, g ? LOW : HIGH);
    digitalWrite(LED4_B, b ? LOW : HIGH);
}

static void apply_led_state(uint8_t state) {
    g_current_led = state;
    if (state == LED_NORMAL) {
        digitalWrite(PIN_LED_BLUE, HIGH);
        digitalWrite(PIN_LED_RED, LOW);
        setRGB(false, false, true);
        matrixWrite(FRAME_OK);
    } else if (state == LED_WARNING) {
        digitalWrite(PIN_LED_BLUE, HIGH);
        digitalWrite(PIN_LED_RED, HIGH);
        setRGB(true, true, false);
        matrixWrite(FRAME_MED);
    } else if (state == LED_CRITICAL) {
        digitalWrite(PIN_LED_BLUE, LOW);
        digitalWrite(PIN_LED_RED, HIGH);
        setRGB(true, false, false);
        matrixWrite(FRAME_ALERT);
    } else {
        digitalWrite(PIN_LED_BLUE, LOW);
        digitalWrite(PIN_LED_RED, LOW);
        setRGB(false, false, false);
        matrixWrite(FRAME_OFF);
    }
}

static void buzzer_timer_cb(struct k_timer*) {
    g_buz_phase = !g_buz_phase;
    digitalWrite(PIN_BUZZER,   g_buz_phase ? HIGH : LOW);
    digitalWrite(PIN_BUZZER_N, g_buz_phase ? LOW  : HIGH);
}

static void buzzer_start(uint32_t half_us) {
    k_timer_start(&g_buz_timer, K_USEC(half_us), K_USEC(half_us));
}

static void buzzer_stop() {
    k_timer_stop(&g_buz_timer);
    digitalWrite(PIN_BUZZER, LOW);
    digitalWrite(PIN_BUZZER_N, LOW);
}

static const char* echo_err_name(uint8_t err) {
    switch (err) {
        case 0:  return "ok";
        case 1:  return "no_rise";
        case 2:  return "stuck_high";
        default: return "out_of_range";
    }
}

static int read_mq2_raw() {
    long sum = 0;
    int min_v = 1023;
    int max_v = 0;
    for (int i = 0; i < 16; ++i) {
        int v = analogRead(PIN_MQ2_A0);
        if (v < 0) v = 0;
        if (v > 1023) v = 1023;
        sum += v;
        if (v < min_v) min_v = v;
        if (v > max_v) max_v = v;
        if (i < 15) {
            k_busy_wait(1000);
        }
    }
    int raw = (int)(sum / 16);
    g_a0_raw = raw;
    g_a0_mv = (raw * 3300) / 1023;
    g_a0_spread = max_v - min_v;
    return raw;
}

static float measure_hcsr04_once() {
    g_echo_idle = (digitalRead(PIN_ECHO) == HIGH) ? 1 : 0;

    digitalWrite(PIN_TRIG, LOW);
    k_busy_wait(3);
    digitalWrite(PIN_TRIG, HIGH);
    k_busy_wait(12);
    digitalWrite(PIN_TRIG, LOW);

    const unsigned long timeout_us = 25000UL;
    unsigned long wait_start = micros();
    while (digitalRead(PIN_ECHO) == LOW) {
        if ((micros() - wait_start) > timeout_us) {
            g_echo_err = 1;
            g_last_pulse_us = 0;
            g_n_no_rise++;
            pinMode(PIN_ECHO, INPUT_PULLUP);
            k_busy_wait(150);
            g_echo_pu = (digitalRead(PIN_ECHO) == HIGH) ? 1 : 0;
            pinMode(PIN_ECHO, INPUT);
            k_busy_wait(50);
            return -1.0f;
        }
    }

    unsigned long echo_start = micros();
    while (digitalRead(PIN_ECHO) == HIGH) {
        if ((micros() - echo_start) > timeout_us) {
            g_echo_err = 2;
            g_last_pulse_us = timeout_us;
            g_n_stuck++;
            return -1.0f;
        }
    }

    unsigned long duration_us = micros() - echo_start;
    g_last_pulse_us = duration_us;
    float dist_cm = (duration_us * 0.0343f) * 0.5f;
    if (dist_cm < 1.5f || dist_cm > 400.0f) {
        g_echo_err = 3;
        return -1.0f;
    }
    g_echo_err = 0;
    g_echo_pu = 0;
    g_n_ok++;
    return dist_cm;
}

static float filtered_distance_cm(bool& echo_ok) {
    float d = measure_hcsr04_once();
    if (d > 0.0f) {
        g_dist_hist[g_dist_idx] = d;
        g_dist_idx = (g_dist_idx + 1) % 3;
        g_consec_timeouts = 0;
    } else {
        if (g_consec_timeouts < 3) {
            g_consec_timeouts++;
        }
    }

    if (g_consec_timeouts >= 3) {
        for (float &sample : g_dist_hist) sample = -1.0f;
        echo_ok = false;
        return -1.0f;
    }

    float vals[3];
    uint8_t n = 0;
    for (uint8_t i = 0; i < 3; ++i) {
        if (g_dist_hist[i] > 0.0f) {
            vals[n++] = g_dist_hist[i];
        }
    }
    if (n == 0) {
        echo_ok = false;
        return -1.0f;
    }

    // Simple sort for median of 1..3 samples
    for (uint8_t i = 0; i < n; ++i) {
        for (uint8_t j = i + 1; j < n; ++j) {
            if (vals[j] < vals[i]) {
                float tmp = vals[i];
                vals[i] = vals[j];
                vals[j] = tmp;
            }
        }
    }
    echo_ok = true;
    return vals[n / 2];
}

static void update_telemetry_buffer() {
    int gas_raw = read_mq2_raw();
    int gas_index = (gas_raw * 132) / 100;
    if (gas_index > 1023) gas_index = 1023;

    bool echo_ok = false;
    float dist_cm = filtered_distance_cm(echo_ok);

    char dist_str[16];
    if (echo_ok && dist_cm >= 0.0f) {
        int tenths = (int)(dist_cm * 10.0f + 0.5f);
        snprintf(dist_str, sizeof(dist_str), "%d.%d", tenths / 10, tenths % 10);
    } else {
        snprintf(dist_str, sizeof(dist_str), "-1.0");
    }

    uint8_t next_buf = (g_active_buf == 0) ? 1 : 0;
    snprintf(
        g_telemetry_buf[next_buf],
        sizeof(g_telemetry_buf[next_buf]),
        "{\"gas_raw\":%d,\"gas_index\":%d,\"distance_cm\":%s,\"echo_ok\":%s,\"led_state\":\"%s\",\"buzzer_active\":%s,\"uptime_ms\":%lu}",
        gas_raw,
        gas_index,
        dist_str,
        echo_ok ? "true" : "false",
        led_state_name(g_current_led),
        g_buzzer_active ? "true" : "false",
        millis()
    );
    g_active_buf = next_buf;

    uint8_t next_diag = (g_active_diag == 0) ? 1 : 0;
    snprintf(
        g_diag_buf[next_diag],
        sizeof(g_diag_buf[next_diag]),
        "{\"echo_err\":\"%s\",\"echo_idle\":%d,\"echo_pu\":%d,\"pulse_us\":%lu,\"n_ok\":%lu,\"n_no_rise\":%lu,\"n_stuck\":%lu,\"a0_raw\":%d,\"a0_mv\":%d,\"a0_spread\":%d}",
        echo_err_name(g_echo_err),
        g_echo_idle,
        g_echo_pu,
        g_last_pulse_us,
        (unsigned long)g_n_ok,
        (unsigned long)g_n_no_rise,
        (unsigned long)g_n_stuck,
        g_a0_raw,
        g_a0_mv,
        g_a0_spread
    );
    g_active_diag = next_diag;
}

// --- Ultra-thin Bridge RPC callbacks (500-byte stack safe) ---

String get_telemetry() {
    return String(g_telemetry_buf[g_active_buf]);
}

String get_diag() {
    return String(g_diag_buf[g_active_diag]);
}

String set_led_state(String status) {
    if (status == "normal" || status == "blue" || status == "low" || status == "ok") {
        g_target_led = LED_NORMAL;
    } else if (status == "warning" || status == "yellow" || status == "medium") {
        g_target_led = LED_WARNING;
    } else if (status == "critical" || status == "red" || status == "high") {
        g_target_led = LED_CRITICAL;
    } else if (status == "off") {
        g_target_led = LED_OFF;
    } else {
        return String("invalid");
    }
    g_led_dirty = true;
    return String("ok");
}

String set_buzzer(bool active) {
    g_buzzer_active = active;
    g_buzzer_dirty = true;
    return active ? String("on") : String("off");
}

void setup() {
    pinMode(PIN_TRIG, OUTPUT);
    digitalWrite(PIN_TRIG, LOW);
    pinMode(PIN_ECHO, INPUT);

    pinMode(PIN_LED_BLUE, OUTPUT);
    pinMode(PIN_LED_RED, OUTPUT);
    pinMode(PIN_BUZZER, OUTPUT);
    digitalWrite(PIN_BUZZER, LOW);
    pinMode(PIN_BUZZER_N, OUTPUT);
    digitalWrite(PIN_BUZZER_N, LOW);
    k_timer_init(&g_buz_timer, buzzer_timer_cb, NULL);

    pinMode(LED3_R, OUTPUT); pinMode(LED3_G, OUTPUT); pinMode(LED3_B, OUTPUT);
    pinMode(LED4_R, OUTPUT); pinMode(LED4_G, OUTPUT); pinMode(LED4_B, OUTPUT);

    matrixBegin();
    apply_led_state(LED_NORMAL);
    update_telemetry_buffer();

    Bridge.begin();
    Bridge.provide("get_telemetry", get_telemetry);
    Bridge.provide("get_diag", get_diag);
    Bridge.provide("set_led_state", set_led_state);
    Bridge.provide("set_buzzer", set_buzzer);
}

void loop() {
    unsigned long now = millis();

    if (g_led_dirty) {
        g_led_dirty = false;
        apply_led_state(g_target_led);
    }

    if (g_buzzer_active) {
        if (!g_buzzer_was_on || g_buzzer_dirty || (now - g_last_tone_ms >= 250UL)) {
            g_buzzer_dirty = false;
            g_buzzer_was_on = true;
            g_last_tone_ms = now;
            g_buzzer_tone_high = !g_buzzer_tone_high;
            buzzer_start(g_buzzer_tone_high ? 200 : 300);
        }
    } else if (g_buzzer_was_on || g_buzzer_dirty) {
        g_buzzer_dirty = false;
        g_buzzer_was_on = false;
        buzzer_stop();
    }

    if (now - g_last_sample_ms >= 120UL) {
        g_last_sample_ms = now;
        update_telemetry_buffer();
    }

    delay(10);
}
