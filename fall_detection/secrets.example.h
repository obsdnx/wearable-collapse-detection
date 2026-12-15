#pragma once
// Copy to secrets.h and fill in locally. Never commit secrets.h.
#define WIFI_SSID "your-hotspot-name"
#define WIFI_PASSWORD "your-hotspot-password"
// Recorders must send this before receiving data. Generate one, e.g. python3 -c "import secrets; print(secrets.token_urlsafe(18))"
#define STREAM_TOKEN "replace-with-a-random-token"
