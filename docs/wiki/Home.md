# Wiki: wearable fall and collapse detection

A belt-worn ESP32 with a 6-axis IMU detects collapses on the device (rules plus a
SisFall-trained decision tree), streams data over Wi-Fi to a recording page on a Mac,
raises an "Are you OK?" alarm and escalates to loved ones over Telegram.
Prototype for coursework; not a medical device.

## Pages

| # | Page | Read it to… |
| --- | --- | --- |
| 1 | [Hardware and wiring](1-Hardware-and-wiring.md) | build or check the device safely |
| 2 | [Firmware](2-Firmware.md) | configure, upload and read the ESP32's status |
| 3 | [Detection algorithms](3-Detection-algorithms.md) | understand the rules and the on-device AI |
| 4 | [Recording and live testing](4-Recording-and-live-testing.md) | collect labelled data and test detection |
| 5 | [Alarm and Telegram](5-Alarm-and-Telegram.md) | set up the "Are you OK?" check and alerts |
| 6 | [Machine-learning pipeline](6-Machine-learning-pipeline.md) | reproduce training, export and verification |
| 7 | [Security and privacy](7-Security-and-privacy.md) | see the threat model and what was tested |
| 8 | [Troubleshooting](8-Troubleshooting.md) | fix uploads, Wi-Fi, power and sensor problems |
| 9 | [Results and limitations](9-Results-and-limitations.md) | see the evidence and its limits |

The [README](../../README.md) is the short version; [report notes](../report-notes.md) hold
the design decisions with evidence.

## System at a glance

```mermaid
flowchart LR
    IMU[IMU] -->|I2C ~104 Hz| ESP[ESP32: rules + AI tree]
    ESP -->|Wi-Fi TCP, token| PAGE[Mac recording page]
    PAGE --> ALARM[Are you OK? alarm]
    ALARM -.->|no answer| TG[Telegram: wearer, then loved ones]
    PAGE --> REC[recordings/ CSV]
    REC --> ML[replay, SisFall model, figures]
```
