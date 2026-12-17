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
#ifndef WIFI_HOSTNAME
#define WIFI_HOSTNAME "esp32-fall-sensor"
#endif
#ifndef STREAM_TOKEN
#define STREAM_TOKEN "" // empty: no recorder authentication (old behaviour)
#endif

// Plain-language reason for the last failed connection attempt.
inline const char *describeWifiFailure(uint8_t reason) {
    switch (reason) {
    case 0:
        return "";
    case 201:
        return "network not found (wrong name, router off, or 5 GHz only)";
    case 210:
    case 211:
        return "network found but its security mode is not supported";
    case 15:
    case 202:
    case 204:
        return "wrong password";
    case 2:
    case 203:
        return "router refused the connection";
    case 200:
        return "signal lost";
    default:
        return "other";
    }
}

// One recorder at a time. With STREAM_TOKEN set, a client must send "<token>\n" within
// WIFI_AUTH_TIMEOUT_MS before any data is sent; an unauthenticated client is replaced by
// the next connection, so it cannot occupy the slot. One bounded pending buffer: socket
// writes never wait for a slow recorder, and sampling/detection continue locally.
class WifiStream {
public:
    void begin(const char *csvHeader) {
        header = csvHeader;
        if (strlen(WIFI_SSID) == 0) {
            Serial.println("# Wi-Fi disabled: create secrets.h to enable streaming.");
            return;
        }
        enabled = true;
        WiFi.persistent(false);
        WiFi.setHostname(WIFI_HOSTNAME);
        WiFi.mode(WIFI_STA);
        WiFi.setAutoReconnect(true);
        WiFi.setSleep(WIFI_MODEM_SLEEP != 0);
        WiFi.onEvent([](WiFiEvent_t,
                        WiFiEventInfo_t info) { lastReason() = info.wifi_sta_disconnected.reason; },
                     ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
        listNetworks();
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        lastRetryAt = millis();
        Serial.println("# Wi-Fi connecting; detection continues independently.");
    }

    bool connected() const { return enabled && WiFi.status() == WL_CONNECTED; }
    const char *failure() const { return enabled ? describeWifiFailure(lastReason()) : "disabled"; }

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
                Serial.printf("# Wi-Fi retrying \"%s\"; last failure: %s (code %u)\n", WIFI_SSID,
                              describeWifiFailure(lastReason()), lastReason());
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
            if (client.fd() >= 0 && authed) {
                incoming.stop(); // one authenticated recorder at a time
            } else {
                if (client.fd() >= 0) closeClient(); // unauthenticated client loses the slot
                client = incoming;
                dropped = 0;
                tokenLen = 0;
                acceptedAt = now;
                authed = strlen(STREAM_TOKEN) == 0;
                if (authed) startStream(now);
            }
        }
        if (client.fd() >= 0 && !authed) {
            checkToken(now);
            return;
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
            queuedAt = now; // progress: the stall timer counts from the last successful send
            if (offset == length) length = offset = 0;
        } else if (sent == 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
            closeClient();
        }
    }

    // Appends to the pending buffer, so a status or AI line queued in the same loop as a
    // sample is no longer lost. Drops (and later reports) lines only when the buffer is full.
    void publish(const char *line, uint32_t now) {
        if (client.fd() < 0 || !authed) return;
        if (offset != 0) { // move the unsent part to the front to make room
            memmove(pending, pending + offset, length - offset);
            length -= offset;
            offset = 0;
        }
        size_t room = sizeof(pending) - length;
        int count = dropped ? snprintf(pending + length, room,
                                       "# Wi-Fi dropped %lu frames while busy\n%s\n",
                                       static_cast<unsigned long>(dropped), line)
                            : snprintf(pending + length, room, "%s\n", line);
        if (count < 0 || static_cast<size_t>(count) >= room) {
            ++dropped;
            return;
        }
        if (length == 0) queuedAt = now;
        length += static_cast<size_t>(count);
        dropped = 0;
    }

private:
    static volatile uint8_t &lastReason() {
        static volatile uint8_t reason = 0;
        return reason;
    }

    // Shows what the ESP32 can actually see; only 2.4 GHz networks appear.
    void listNetworks() {
        int count = WiFi.scanNetworks();
        bool found = false;
        Serial.printf("# Wi-Fi scan: %d networks visible (2.4 GHz only)\n", count);
        for (int i = 0; i < count; ++i) {
            bool match = WiFi.SSID(i) == WIFI_SSID;
            found |= match;
            if (match || i < 8) {
                Serial.printf("#   %s\"%s\" signal %d dBm, channel %d, security %d\n",
                              match ? "-> " : "", WiFi.SSID(i).c_str(), WiFi.RSSI(i),
                              WiFi.channel(i), static_cast<int>(WiFi.encryptionType(i)));
            }
        }
        if (!found) {
            Serial.printf("# \"%s\" NOT visible: check the network name in secrets.h and that "
                          "the router broadcasts on 2.4 GHz.\n",
                          WIFI_SSID);
        }
        WiFi.scanDelete();
    }

    NetworkServer server{WIFI_STREAM_PORT};
    NetworkClient client;
    const char *header = "";
    char pending[1536]{}; // a few samples plus status/AI lines
    size_t length = 0, offset = 0;
    uint32_t queuedAt = 0, lastRetryAt = 0, dropped = 0;
    bool enabled = false, listening = false;

    char token[48]{};
    size_t tokenLen = 0;
    uint32_t acceptedAt = 0;
    bool authed = false;

    void closeClient() {
        client.stop();
        length = offset = 0;
        authed = false;
    }

    void startStream(uint32_t now) {
        length = snprintf(pending, sizeof(pending), "%s\n", header);
        offset = 0;
        queuedAt = now;
        Serial.println("# Wi-Fi recorder connected.");
    }

    // Reads the token line without blocking; constant-time comparison.
    void checkToken(uint32_t now) {
        char c;
        while (::recv(client.fd(), &c, 1, MSG_DONTWAIT) == 1) {
            if (c == '\r') continue;
            if (c != '\n') {
                if (tokenLen < sizeof(token) - 1) token[tokenLen++] = c;
                continue;
            }
            const char *expected = STREAM_TOKEN;
            size_t n = strlen(expected);
            uint8_t diff = tokenLen != n;
            for (size_t i = 0; i < n; ++i)
                diff |= uint8_t(i < tokenLen ? token[i] : 0) ^ uint8_t(expected[i]);
            if (diff) {
                Serial.println("# Wi-Fi: rejected a client with the wrong token.");
                closeClient();
                return;
            }
            authed = true;
            startStream(now);
            return;
        }
        if (uint32_t(now - acceptedAt) >= WIFI_AUTH_TIMEOUT_MS) {
            Serial.println("# Wi-Fi: rejected a client that sent no token.");
            closeClient();
        }
    }
};
