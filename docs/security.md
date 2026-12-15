# Security assessment

Method from *Practical IoT Hacking* (Chantzis et al., No Starch Press, 2021): threat
model first, then test each layer of our own device the way an attacker would —
physical/firmware, network, web interface — fix what is feasible and record the rest.
All tests were run on 15 Dec 2026 against our own ESP32 (ESP32-D0WD-V3) and Mac.

## Threat model

| Asset | Why it matters |
| --- | --- |
| Motion stream and recordings | Health-related data (UK GDPR special category); reveals activity and falls |
| Fall alerts | A blocked or faked alert defeats the safety purpose |
| Wi-Fi credentials in the firmware | Give access to the whole home network |
| Recording page | Can start/stop recordings and shows live data |

| Attacker | Access |
| --- | --- |
| Someone on the same Wi-Fi (guest, compromised device) | Network |
| Someone holding the device for a minute | Physical: USB port, flash chip, JTAG |
| A malicious web page open in the user's browser | Browser (CSRF, clickjacking) |

Entry points: Wi-Fi TCP port 8765, USB serial (output only, no command parser), ESP32
download mode over USB, JTAG pins, recording page on port 8000.

Design decisions that limit impact: detection and the alarm run on the ESP32, so a
network attack cannot stop a fall being detected; no cloud service; recordings never
leave the Mac; Wi-Fi credentials are not stored in NVS (`WiFi.persistent(false)`).

## Tests and results

| # | Layer | Test (book technique) | Before | After |
| --- | --- | --- | --- | --- |
| 1 | Network | Port scan of the ESP32 | Only 8765 open (no telnet, HTTP, OTA, MQTT) ✅ | unchanged ✅ |
| 2 | Network | Eavesdrop: connect to 8765 from another host | **Full live stream, no credentials** ❌ | 0 bytes without the token; 0 bytes with a wrong token ✅ |
| 3 | Network | Denial of service: occupy the single recorder slot first | **Real recorder received 0 bytes** ❌ | Unauthenticated clients are replaced by the next connection; real recorder received 29,922 bytes while an attacker held a connection ✅ |
| 4 | Firmware | Dump flash over USB (`esptool read-flash`), search for secrets | **Wi-Fi name and password in plain text**, readable in ~90 s ❌ | Not fixed (see below) |
| 5 | Firmware | Read security eFuses (`espefuse summary`) | Flash encryption off, secure boot off, JTAG enabled | Not changed (irreversible eFuses) |
| 6 | Firmware | NVS partition dump | No credentials stored ✅ | ✅ |
| 7 | Web | Request page and API without the key | 403 ✅ | 403 ✅ |
| 8 | Web | Key leakage | Key in URL: browser history, screenshots, screen recordings ❌ | Key moved to an `HttpOnly; SameSite=Strict` cookie and removed from the address bar (303 redirect) ✅ |
| 9 | Web | Clickjacking, content injection, fingerprinting | No CSP/frame headers; `Server` revealed Python version ❌ | CSP (`frame-ancestors 'none'`, `default-src 'none'`), `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, generic `Server` ✅ |
| 10 | Web | XSS via device messages and labels | Device text rendered with `textContent`/escaping; labels sanitised before becoming folder names ✅ | ✅ |
| 11 | Web | CSRF on Record/Stop | Key required on every request ✅ | `SameSite=Strict` cookie + JSON bodies ✅ |

## Mitigations implemented

- **Stream authentication.** `STREAM_TOKEN` (random, in the gitignored `secrets.h`) must be
  sent within 1 s of connecting; until then the client receives nothing. Comparison is
  constant-time. An unauthenticated client cannot hold the slot. The recorders read the
  token from `secrets.h`; the network search only checks which host answers and never
  sends the token to other hosts.
- **Web page hardening:** cookie instead of URL key, security headers, no version banner.
- **Secrets hygiene:** `secrets.h` gitignored; a real password found in `secrets.example.h`
  was reverted before committing; staged changes are scanned for credentials before each commit.
- **Tests:** token parsing, token-first handshake and the web headers/cookie flow are unit-tested.

## Residual risks and production fixes

| Risk | Production fix |
| --- | --- |
| Wi-Fi password readable from flash (test 4) | Enable ESP32 **flash encryption** and **Secure Boot v2** (one-way eFuse changes — not done on the development board); give the device its own IoT/guest network so a leak cannot reach personal devices |
| JTAG and USB download mode open | Disable JTAG and download mode via eFuse in production |
| Stream is not encrypted: someone with the Wi-Fi key can sniff it (e.g. ARP spoofing) | TLS with a device certificate, or send only events (not raw motion) to the phone over BLE with pairing |
| Token in the firmware is extractable with physical access | Per-device token in encrypted flash; rotate if a device is lost |
| Page served over HTTP on the LAN | Bind to localhost by default (current default without `--phone`); TLS for remote viewing |
| Malicious firmware could be flashed over USB | Secure Boot v2 (signed images only) |

## Reproduce

```sh
# Firmware layer (device on USB)
esptool --port <port> --baud 115200 read-flash 0x10000 0xE8000 app.bin
espefuse --port <port> summary
# Network layer (device on Wi-Fi)
nc -z <esp32-ip> 8765            # port check
nc <esp32-ip> 8765 < /dev/null   # eavesdrop attempt: 0 bytes without the token
```
