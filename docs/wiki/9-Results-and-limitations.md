# 9. Results and limitations

[← Home](Home.md)

## Results

* SisFall, unseen people: deployed tree 99.2% of falls caught, 99.1% of daily activities
  ignored (random forest 99.2% / 99.3%; elderly activities ignored 99.5%).
* End to end per recording on SisFall: deployed tree 98.8% of falls, 1.0% of activities
  alarmed; fainting falls 98.3%; fusing both sensors cut false alarms by a third compared
  with the accelerometer alone ([details](6-Machine-learning-pipeline.md)).
* Own LSM6DSOX recordings (18 fall events, 13 normal recordings): tree 11/18 with 2 false
  alarms; rules 2/18 with none.
* On the ESP32: identical verdicts to Python (12/12), 0.56 ms per decision, sampling
  100.9 Hz (longest gap 19 ms over 90 s), no clipping in 57,392 samples.
* Wi-Fi: connected about 13.5 s after power-on; stream authenticated.
* Alarm: "Are you OK?" countdown, Mac sound and Telegram escalation covered by 6 unit
  tests (`tests/test_alerts.py`); **Test alarm** on the page runs it for real.

Figures: [docs/figures](../figures/).

## Limitations

* One participant performing practice falls onto a mattress; real falls by older people
  differ (SisFall thresholds tuned on young adults lost 10–30 points on elderly data).
* Many own recordings stopped before the post-fall stillness, limiting evaluation.
* Soft collapses below 1.8 g and falls followed by movement can be missed.
* Dropped devices and lying down quickly can look like falls; the "Are you OK?" check
  exists to cancel these.
* Detection requires the sensor to turn with the trunk.
* The stream is authenticated but not encrypted; the Wi-Fi password is readable from flash
  with physical access.
* It does not detect hypoglycaemia; wrist tremor, heart rate and skin conductance are
  future work.
