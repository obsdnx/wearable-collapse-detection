#pragma once
#include <WiFi.h>
#include <lwip/sockets.h>
#include <cerrno>
#include <cstring>
#include "config.h"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#define WIFI_SSID ""
#define WIFI_PASSWORD ""
#endif

// One bounded pending frame. Socket writes never wait for a slow recorder.
// Whole new frames are dropped when busy; sampling/detection continue locally.
class WifiStream {
public:
    void begin(const char* csvHeader) {
        header = csvHeader;
        if (strlen(WIFI_SSID) == 0) {
            Serial.println("# Wi-Fi disabled: create secrets.h to enable streaming.");
            return;
        }
        enabled = true;
        WiFi.persistent(false);
        WiFi.setHostname("esp32-fall-sensor");
        WiFi.mode(WIFI_STA);
        WiFi.setAutoReconnect(true);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        lastRetryAt = millis();
        Serial.println("# Wi-Fi connecting; detection continues independently.");
    }

    void update(uint32_t now) {
        if (!enabled) return;
        if (WiFi.status() != WL_CONNECTED) {
            if (listening) {
                closeClient();
                server.end();
                listening = false;
                Serial.println("# Wi-Fi disconnected; detection continues.");
            }
            if (uint32_t(now - lastRetryAt) >= WIFI_RETRY_MS) {
                lastRetryAt = now;
                WiFi.reconnect();
                Serial.println("# Wi-Fi retrying connection.");
            }
            return;
        }
        if (!listening) {
            server.begin();
            server.setNoDelay(true);
            listening = true;
            Serial.printf("# Wi-Fi ready: --host %s --tcp-port %u\n",
                          WiFi.localIP().toString().c_str(), WIFI_STREAM_PORT);
        }
        if (client.fd() >= 0 && !client.connected()) closeClient();
        NetworkClient incoming = server.accept();
        if (incoming) {
            if (client.fd() >= 0) {
                incoming.stop(); // one recorder at a time
            } else {
                client = incoming;
                dropped = 0;
                length = snprintf(pending, sizeof(pending), "%s\n", header);
                offset = 0;
                queuedAt = now;
                Serial.println("# Wi-Fi recorder connected.");
            }
        }
        if (client.fd() < 0 || length == 0) return;
        if (uint32_t(now - queuedAt) >= WIFI_SEND_TIMEOUT_MS) {
            Serial.println("# Wi-Fi recorder stalled; closing stream.");
            closeClient();
            return;
        }
        // NetworkClient::write retries internally. Use a single nonblocking
        // send instead and retain the unsent suffix on a partial write.
        int sent = ::send(client.fd(), pending + offset, length - offset, MSG_DONTWAIT);
        if (sent > 0) {
            offset += static_cast<size_t>(sent);
            if (offset == length) length = offset = 0;
        } else if (sent == 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
            closeClient();
        }
    }

    void publish(const char* line, uint32_t now) {
        if (client.fd() < 0) return;
        if (length != 0) {
            ++dropped;
            return;
        }
        int count = dropped
            ? snprintf(pending, sizeof(pending), "# Wi-Fi dropped %lu frames while busy\n%s\n",
                       static_cast<unsigned long>(dropped), line)
            : snprintf(pending, sizeof(pending), "%s\n", line);
        if (count < 0 || static_cast<size_t>(count) >= sizeof(pending)) {
            ++dropped;
            return;
        }
        length = static_cast<size_t>(count);
        offset = 0;
        dropped = 0;
        queuedAt = now;
    }

private:
    NetworkServer server{WIFI_STREAM_PORT};
    NetworkClient client;
    const char* header = "";
    char pending[512]{};
    size_t length = 0, offset = 0;
    uint32_t queuedAt = 0, lastRetryAt = 0, dropped = 0;
    bool enabled = false, listening = false;

    void closeClient() {
        client.stop();
        length = offset = 0;
    }
};
