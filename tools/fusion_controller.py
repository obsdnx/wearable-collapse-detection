#!/usr/bin/env python3
"""Fusion controller: combines fall-detector + heart-rate readings and fires Telegram alerts.

Rules (all thresholds are CLI flags):

  1. FALL + still afterwards + abnormal HR
       The fall detector reports a fall state (IMPACT / FREE FALL).  If the
       wearer stays still (accel_g < --still-g) for --still-s seconds and
       either (a) BPM < --bpm-low, (b) BPM > --bpm-high, or (c) no HR
       reading for --hr-missing-s, the alert fires immediately (no check-in).
       Otherwise (normal HR, or HR not yet missing long enough) it fires a
       30-second "are you OK?" check-in after the still window.

  2. Fall + no response to check-in
       Wearer has 30 s to reply "OK" via Telegram.  Silence → loved ones alerted.

  3. HR-only emergency
       BPM below --bpm-low for --hr-low-s seconds continuously (no fall
       required) → check-in fires.

Usage:
    .venv/bin/python tools/fusion_controller.py          # reads bridge + alerts.json
    .venv/bin/python tools/fusion_controller.py --dry-run  # print actions, no Telegram
"""

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import alerts as alerts_mod  # noqa: E402  (alerts.py in same directory)

BRIDGE_URL = 'http://127.0.0.1:8771/api/status'
POLL_S = 0.5

# ── state machine ─────────────────────────────────────────────────────────────
# IDLE → FALL_DETECTED → STILL_CONFIRMING → ALERTING (→ idle after check-in)
# IDLE → LOW_HR_ACCUMULATING → ALERTING


class FusionController:
    def __init__(self, args, alert_manager, status_fn=None, dry_run=False):
        """
        status_fn: optional callable() → BridgeStatus dict.
        If None, polls BRIDGE_URL over HTTP (standalone mode).
        """
        self.a = args
        self.mgr = alert_manager
        self.status_fn = status_fn
        self.dry_run = dry_run

        self._lock = threading.Lock()
        self._state = 'IDLE'
        self._log: list = []
        self._fall_at: float | None = None  # monotonic time of last fall event
        self._still_since: float | None = None
        self._low_hr_since: float | None = None
        self._last_status: dict = {}

    # ── external interface (for bridge to read) ────────────────────────────────

    def alarm_status(self) -> dict:
        with self._lock:
            mgr_st = self.mgr.status()
            return {
                'state': mgr_st['state'].upper() if mgr_st['state'] != 'idle' else self._state,
                'seconds_left': mgr_st['seconds_left'],
                'telegram': mgr_st['telegram'],
                'log': mgr_st['log'] + [{'age': 0, 'text': t} for t in self._log[-3:]],
            }

    def respond(self, answer: str):
        """Call from the bridge when wearer responds via dashboard."""
        self.mgr.respond(answer, 'dashboard')

    def send_test_message(self) -> str | None:
        """Send a test Telegram message to all configured chats. Returns error string or None."""
        if self.dry_run:
            return 'dry-run mode: no message sent'
        sender = self.mgr.sender
        if not sender:
            return 'Telegram not configured (run tools/alerts.py setup)'
        cfg = self.mgr
        chats = ([cfg.wearer] if cfg.wearer else []) + (cfg.contacts or [])
        if not chats:
            return 'No Telegram chats configured (run tools/alerts.py setup)'
        try:
            for chat_id in chats:
                sender.send(chat_id, '✅ Test message from Collapse Detector — alerts are working.')
            return None
        except Exception as e:
            return str(e)

    def telegram_configured(self) -> bool:
        return bool(self.mgr.sender and self.mgr.wearer and self.mgr.contacts)

    # ── main loop ─────────────────────────────────────────────────────────────

    def run(self):
        import json
        import urllib.request

        while True:
            try:
                if self.status_fn is not None:
                    status = self.status_fn()
                else:
                    with urllib.request.urlopen(BRIDGE_URL, timeout=2) as r:
                        status = json.loads(r.read())
                self._tick(status)
            except Exception:
                pass
            time.sleep(POLL_S)
            self.mgr.tick()

    def _tick(self, status: dict):
        now = time.monotonic()
        fall = status.get('fall') or {}
        heart = status.get('heart') or {}

        fall_state = (fall.get('state') or '').upper()
        accel_g = fall.get('accel_g') or 0.0
        fall_connected = bool(fall.get('connected'))

        bpm = heart.get('bpm')
        hr_connected = bool(heart.get('connected') and heart.get('streaming'))
        finger = heart.get('finger', False)

        with self._lock:
            self._last_status = status
            mgr_state = self.mgr.status()['state']

            # ── detect fall event ──────────────────────────────────────────────
            is_fall = fall_connected and any(
                kw in fall_state for kw in ('IMPACT', 'FREE FALL', 'FREE_FALL', 'FALL')
            )
            if is_fall and self._fall_at is None:
                self._fall_at = now
                self._still_since = None
                self._note(f'Fall detected (state={fall_state}, accel={accel_g:.2f} g)')
                self._state = 'FALL_DETECTED'

            # ── track stillness after fall ─────────────────────────────────────
            # accel_g is the vector magnitude, so resting = ~1 g.
            # "still" means deviation from 1 g is small, not accel < threshold.
            if self._fall_at is not None and mgr_state == 'idle':
                moving = abs(accel_g - 1.0) > self.a.still_g
                if moving:
                    self._still_since = None
                else:
                    if self._still_since is None:
                        self._still_since = now
                    still_duration = now - self._still_since
                    if still_duration >= self.a.still_s:
                        # Confirmed collapse — check HR
                        hr_bad = (
                            (isinstance(bpm, (int, float)) and bpm < self.a.bpm_low)
                            or (isinstance(bpm, (int, float)) and bpm > self.a.bpm_high)
                            or (
                                hr_connected
                                and not finger
                                and now - self._fall_at >= self.a.hr_missing_s
                            )
                        )
                        if hr_bad:
                            self._fire(
                                f'Collapse confirmed: still {still_duration:.0f} s, '
                                f'BPM {bpm if bpm else "(no reading)"}',
                                immediate=True,
                            )
                        else:
                            self._fire(
                                f'Collapse confirmed: still {still_duration:.0f} s after fall',
                                immediate=False,
                            )
                        self._fall_at = None
                        self._still_since = None

            # ── abandon a fall event if the person clearly got up ─────────────
            if (
                self._fall_at is not None
                and now - self._fall_at > self.a.fall_timeout_s
                and mgr_state == 'idle'
            ):
                self._note('Fall not confirmed (person moved or timeout); resetting')
                self._fall_at = None
                self._still_since = None
                self._state = 'IDLE'

            # ── HR-only low BPM accumulation ───────────────────────────────────
            if (
                self._fall_at is None
                and mgr_state == 'idle'
                and hr_connected
                and isinstance(bpm, (int, float))
            ):
                if bpm < self.a.bpm_low:
                    if self._low_hr_since is None:
                        self._low_hr_since = now
                        self._note(f'Low HR started: {bpm:.0f} bpm (< {self.a.bpm_low})')
                    elif now - self._low_hr_since >= self.a.hr_low_s:
                        self._fire(
                            f'HR {bpm:.0f} bpm for >{now - self._low_hr_since:.0f} s continuously',
                            immediate=False,
                        )
                        self._low_hr_since = None
                else:
                    if self._low_hr_since is not None:
                        self._note(f'Low HR cleared: now {bpm:.0f} bpm')
                    self._low_hr_since = None

    def _fire(self, reason: str, immediate: bool):
        self._state = 'ALERTING'
        self._note(f'Alert: {reason}')
        if self.dry_run:
            print(
                f'[DRY RUN] Would fire alert ({("immediate" if immediate else "check-in")}): {reason}'
            )
            return
        if immediate:
            # Bypass check-in: escalate directly
            self.mgr.trigger(reason)
            # Immediately mark as no-response so it escalates
            self.mgr.respond('', 'fusion (immediate)')
        else:
            self.mgr.trigger(reason)

    def _note(self, text: str):
        ts = time.strftime('%H:%M:%S')
        print(f'[fusion {ts}] {text}', flush=True)
        self._log.append(text)
        del self._log[:-10]


# ── entry point ───────────────────────────────────────────────────────────────


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        '--still-g',
        type=float,
        default=0.15,
        help="accel below this (g) counts as 'still' (default 0.15)",
    )
    p.add_argument(
        '--still-s',
        type=float,
        default=10.0,
        help='seconds still after a fall to confirm collapse (default 10)',
    )
    p.add_argument(
        '--bpm-low',
        type=float,
        default=50.0,
        help='BPM below this is dangerous after a fall (default 50)',
    )
    p.add_argument(
        '--bpm-high',
        type=float,
        default=150.0,
        help='BPM above this is dangerous after a fall (default 150)',
    )
    p.add_argument(
        '--hr-missing-s',
        type=float,
        default=20.0,
        help='seconds with no HR reading after fall → immediate alert (default 20)',
    )
    p.add_argument(
        '--hr-low-s',
        type=float,
        default=60.0,
        help='continuous seconds of low BPM to trigger HR-only alert (default 60)',
    )
    p.add_argument(
        '--fall-timeout-s',
        type=float,
        default=30.0,
        help='abandon fall tracking if unconfirmed after this many seconds (default 30)',
    )
    p.add_argument(
        '--dry-run', action='store_true', help='print what would be sent; do not call Telegram'
    )
    args = p.parse_args()

    cfg = alerts_mod.load_config()
    if not cfg and not args.dry_run:
        print('No alerts.json found. Run once with --dry-run to test, then:')
        print('  .venv/bin/python tools/alerts.py setup --token <your-bot-token>')

    sender = None
    if not args.dry_run and cfg.get('telegram_token'):
        sender = alerts_mod.Telegram(cfg['telegram_token'])
        # Start Telegram reply listener
        mgr_ref: list = []

        def on_reply(chat_id, answer):
            if mgr_ref:
                mgr_ref[0].on_telegram(chat_id, answer)

        stop = threading.Event()
        threading.Thread(target=sender.poll, args=(on_reply, stop), daemon=True).start()

    mgr = alerts_mod.AlertManager(cfg, sender)
    if not args.dry_run and cfg.get('telegram_token'):
        mgr_ref.append(mgr)

    ctrl = FusionController(args, mgr, dry_run=args.dry_run)

    print('Fusion controller running. Polling bridge at', BRIDGE_URL, flush=True)
    print(
        f'Rules: fall+still>{args.still_s}s+accel<{args.still_g}g → alert | '
        f'BPM<{args.bpm_low} for >{args.hr_low_s}s → alert',
        flush=True,
    )
    if args.dry_run:
        print('[DRY RUN] No Telegram messages will be sent.', flush=True)

    ctrl.run()  # blocks forever


if __name__ == '__main__':
    main()
