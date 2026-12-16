# 8. Troubleshooting

[← Home](Home.md)

| Symptom | Cause | Fix |
| --- | --- | --- |
| Upload fails at high speed | USB-serial chip or cable | Upload Speed **115200** |
| Upload fails "port busy" | Serial Monitor open | Close it, upload again |
| Uploading to `/dev/cu.debug-console` fails | Wrong port | Choose `/dev/cu.usbserial-…` |
| Garbage characters in Serial Monitor | Wrong baud | **460800** |
| Board resets when a serial tool connects | This board's auto-reset circuit | Expected; use Wi-Fi to watch without resetting |
| No USB port appears at all | Charge-only cable or damaged USB | Try a data cable; the board may still work over Wi-Fi |
| LED fast flashing / "No … found" | IMU not connected | Check 3V3, GND, SDA 18, SCL 5; run `i2c_scanner` |
| Sensor hot | Short or reversed power | Unplug immediately; discard the sensor |
| LED 2 blinks/s, "network not found" | Network not visible (5 GHz only, wrong name) | Use a 2.4 GHz network; for an iPhone hotspot enable Maximise Compatibility |
| "wrong password" / "router refused" | Credentials or a first-join refusal | Check `secrets.h`; the firmware retries every 3 s |
| Board stops after ~10 s on a power bank | Power bank switches off at low current | Wall charger, or a power bank with low-current mode |
| `last reset: BROWNOUT` | Supply too weak | Better cable or supply |
| Page: "ESP32 not found" | Different network, or board off | Same network as the Mac; check power |
| Falls not detected | Sensor loose, soft landing, or movement after the fall | Strap flat and tight; fall properly; lie still 10 s; 40 s between falls |
| No `# AI:` lines over Wi-Fi | Message dropped in the same loop as a sample | The page runs the AI itself; a firmware fix needs a USB upload |
