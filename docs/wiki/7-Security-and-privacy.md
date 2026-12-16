# 7. Security and privacy

[← Home](Home.md)

Full assessment: [docs/security.md](../security.md) (method: *Practical IoT Hacking*,
Chantzis et al., 2021 — threat model first, then attack each layer of our own device).

## Summary

| Test | Before | After |
| --- | --- | --- |
| Port scan of the ESP32 | only TCP 8765 open | unchanged |
| Eavesdropping on the stream from another device | full live data, no credentials | 0 bytes without the token |
| Occupying the single recorder slot | real recorder blocked | real recorder still receives data |
| Flash dump over USB | Wi-Fi password in plain text | accepted risk: fix needs one-way eFuses (flash encryption, Secure Boot v2) |
| Recording page key | visible in the URL | HttpOnly SameSite cookie; CSP, anti-framing, no version banner |

## Privacy design

* Detection runs on the device; recordings stay on the Mac and are gitignored.
* `secrets.h` (Wi-Fi, stream token) and `alerts.json` (Telegram) are gitignored; staged
  changes are checked for credentials before each commit.
* Telegram messages carry only the time and "may have fallen".
* Health-related data is special-category data under UK GDPR; testing other people would
  need consent and ethics approval. Claiming to detect a medical condition would make the
  product a medical device under MHRA rules, so it is described as a prototype collapse alert.

Residual risks for a product: flash encryption and Secure Boot v2, disabled JTAG, TLS or
paired BLE, and a separate IoT network.
