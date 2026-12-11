# Wiring and pin assignment

The UNO Q MCU GPIO is 3.3 V: power every sensor from the **3.3 V** pin.

| Component                    | Pin (UNO Q header) | Connection                                                           |
| ---------------------------- | ------------------ | -------------------------------------------------------------------- |
| DHT22 VCC                    | 3.3V               | Positive line in protoboard                                          |
| DHT22 DATA                   | D2                 | Direct connection on the board pin                                   |
| DHT22 GND                    | GND                | GND line                                                             |
| Push button (standing water) | D3                 | other leg to GND (internal pull-up)                                  |
| Red LED (high)               | D9                 | anode → D9, cathode → 4k7 Ω → GND                                    |
| Yellow LED (medium)          | D10                | anode → D10, cathode → 4k7 Ω → GND                                   |
| Green LED (low)              | D11                | anode → D11, cathode → 4k7 Ω → GND                                   |
| GY-BMP280 / GY-BME280 VCC    | 3.3V               | do not use 5 V                                                       |
| GY-BMP280 / GY-BME280 GND    | GND                | GND line                                                             |
| GY-BMP280 / GY-BME280 SDA    | SDA (header)       | I2C data                                                             |
| GY-BMP280 / GY-BME280 SCL    | SCL (header)       | I2C clock; address 0x76 (SDO to GND) or 0x77, detected automatically |
| LED matrix                   | onboard            | no wiring                                                            |

## Matrix and LED states

| State (`set_state`) | LEDs                          | Matrix                        |
| ------------------- | ----------------------------- | ----------------------------- |
| 0 low               | green                         | ✓                             |
| 1 medium            | yellow                        | !                             |
| 2 high              | red (blinks 3 times on entry) | X                             |
| 3 thinking          | all three                     | animated dots                 |
| −1 error            | off                           | ?                             |
| MCU fallback        | by local rule                 | icon + dot in top-left corner |
