
#pragma once
#include <Arduino.h>

// ---- Bosch BMP280/BME280 compensation (floating-point version from the datasheet) ----
struct BaroCalib {
  uint16_t T1; int16_t T2, T3;
  uint16_t P1; int16_t P2, P3, P4, P5, P6, P7, P8, P9;
  uint8_t H1; int16_t H2; uint8_t H3; int16_t H4, H5; int8_t H6;
};

inline double baroTempC(const BaroCalib& c, int32_t adcT, double& tFine) {
  double v1 = (adcT / 16384.0 - c.T1 / 1024.0) * c.T2;
  double d = adcT / 131072.0 - c.T1 / 8192.0;
  double v2 = d * d * c.T3;
  tFine = v1 + v2;
  return tFine / 5120.0;
}

inline double baroPressurePa(const BaroCalib& c, int32_t adcP, double tFine) {
  double v1 = tFine / 2.0 - 64000.0;
  double v2 = v1 * v1 * c.P6 / 32768.0;
  v2 = v2 + v1 * c.P5 * 2.0;
  v2 = v2 / 4.0 + c.P4 * 65536.0;
  v1 = (c.P3 * v1 * v1 / 524288.0 + c.P2 * v1) / 524288.0;
  v1 = (1.0 + v1 / 32768.0) * c.P1;
  if (v1 == 0) return NAN;
  double p = 1048576.0 - adcP;
  p = (p - v2 / 4096.0) * 6250.0 / v1;
  v1 = c.P9 * p * p / 2147483648.0;
  v2 = p * c.P8 / 32768.0;
  return p + (v1 + v2 + c.P7) / 16.0;
}

inline double baroHumidity(const BaroCalib& c, int32_t adcH, double tFine) {
  double h = tFine - 76800.0;
  h = (adcH - (c.H4 * 64.0 + c.H5 / 16384.0 * h)) *
      (c.H2 / 65536.0 * (1.0 + c.H6 / 67108864.0 * h * (1.0 + c.H3 / 67108864.0 * h)));
  h = h * (1.0 - c.H1 * h / 524288.0);
  return h < 0 ? 0 : (h > 100 ? 100 : h);
}
