# 5. Alarm and Telegram

[← Home](Home.md)

## Flow

1. A fall is detected (rules or AI) → the page shows a full-screen **ARE YOU OK?** with a
   30 s countdown, the page beeps and the Mac plays an alarm.
2. Telegram asks the wearer, with buttons **I'm OK** and **I need help**. Replying with a
   message containing "ok" also works, as does the page's button.
3. **I'm OK** → cancelled, nobody else is contacted.
4. **No answer in 30 s**, or **I need help** → every loved one gets
   "⚠ <name> may have fallen at HH:MM and has not responded. Please check on them."

Repeat detections do not restart a running check, and new checks are ignored for 60 s
after one ends. Only the wearer's Telegram account can cancel. Sends run in the
background so a slow network never delays detection.

## Setup

1. Telegram → **@BotFather** → `/newbot` → copy the token.
2. The wearer and each loved one open the bot and press **Start**.
3. `.venv/bin/python tools/alerts.py setup --token <token> --name <wearer's name>` and choose
   who is the wearer and who are loved ones. This writes `alerts.json` (gitignored).
4. Restart `tools/collect.py`; it prints `Telegram alerts: on`.

## Privacy

Messages contain only the time and "may have fallen" — no sensor or health data. Telegram
is a cloud service; a self-hosted push service (for example ntfy) would keep alerts on your
own infrastructure. Keep the bot token secret; `/revoke` in BotFather replaces it.

Tests: `tests/test_alerts.py` (OK cancels, no answer escalates, help escalates, only the
wearer can cancel, no restart during a check, works without Telegram).
