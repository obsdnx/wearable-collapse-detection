# 6. Machine-learning pipeline

[← Home](Home.md)

## Why SisFall

Our own data had only a few falls followed by real stillness — too few to train on. SisFall
(Sucerquia et al., *Sensors* 2017) has 38 people (15 aged 60–75), 1,798 simulated falls and
2,706 daily activities, recorded at the waist at 200 Hz, including fainting falls. Our own
recordings are kept as an unseen test set.

## Reproduce

```sh
git clone --depth 1 https://github.com/Fall-Prevention-Team/sisfallData.git .context/datasets/sisfall
python3.11 -m venv .context/ml-venv && .context/ml-venv/bin/pip install -r requirements-ml.txt
.context/ml-venv/bin/python tools/fall_model.py      # train, validate, test on own data
.context/ml-venv/bin/python tools/export_tree.py     # writes fall_detection/fall_model.h
.context/ml-venv/bin/python tools/check_ai_port.py   # C++ vs Python on own recordings
.context/ml-venv/bin/python tools/model_figures.py   # docs/figures/
```

(scikit-learn has no wheels for the newest Python yet, hence 3.11; the mirror above is
unofficial.)

## Steps in `tools/fall_model.py`

1. Convert raw counts to g (±16 g, 13-bit) and °/s (±2000 °/s, 16-bit); 2-sample average,
   then resample 200 → 104 Hz.
2. Stage A candidates: peaks ≥ 1.8 g (keeps 99.8% of SisFall falls) → 4,647 events
   (1,790 falls, 2,857 normal).
3. Ten orientation-independent features per event (see [Detection algorithms](3-Detection-algorithms.md)).
4. Models: random forest (200 trees), depth-4 decision tree, impact-only forest; balanced
   class weights.
5. Validation: five-fold GroupKFold **by person** — test people never appear in training.
6. Train on all of SisFall and test on our LSM6DSOX recordings.

## Results

| Model | SisFall falls / activities ignored | Own falls (of 18) | Own false alarms (of 13) |
| --- | --- | --- | --- |
| Rules (firmware) | – | 2 | 0 |
| Random forest | 99.2% / 99.3% | 10 | 1 |
| **Decision tree, depth 4 (deployed)** | 99.2% / 99.1% | 11 | 2 |
| Random forest, impact only | 92.0% / 90.4% | 16 | 2 |

The impact-only model catches more of our falls but would alarm on roughly one in ten
everyday jolts, so it was rejected: an alert must be believable. The tree was deployed for
its size (13 leaves, no library) and speed (0.56 ms).
