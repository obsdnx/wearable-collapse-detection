#pragma once

// I2C pins chosen from the board selected in Arduino IDE.
#if defined(ARDUINO_XIAO_ESP32C3)
#define PIN_SDA 10  // D10
#define PIN_SCL 9   // D9 (also the BOOT pin: fine, I2C idles high)
#else
#define PIN_SDA 18
#define PIN_SCL 5
#endif
#define SERIAL_BAUD 115200
#define STATUS_REPORT_MS 10000U

// TCP stream for one recorder on the same Wi-Fi network (same code and token as the
// fall detector: wifi_stream.h is a link to fall_detection/wifi_stream.h).
// Credentials belong in secrets.h (gitignored): copy secrets.example.h.
#define WIFI_HOSTNAME "xiao-heart-rate"
#define WIFI_STREAM_PORT 8766            // fall detector uses 8765
#define WIFI_RETRY_MS 3000U
#define WIFI_AUTH_TIMEOUT_MS 1000U
#define WIFI_SEND_TIMEOUT_MS 2000U
#define WIFI_MODEM_SLEEP 0
