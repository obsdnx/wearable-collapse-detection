#!/usr/bin/env python3
"""'Are you OK?' check and escalation to loved ones over Telegram.

After a detected fall the wearer gets RESPONSE_S seconds to answer (Telegram button,
a reply containing "ok", or the recording page). No answer, or "I need help", sends a
message to every contact. Messages hold only the time and "may have fallen": no sensor
or health data.

Setup (once):
  1. In Telegram, message @BotFather, send /newbot, copy the bot token.
  2. The wearer and each loved one open the bot and press Start.
  3. .venv/bin/python tools/alerts.py setup --token <bot token>
     lists the chat IDs that pressed Start and writes alerts.json (gitignored).
"""

import argparse
import json
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'alerts.json'
RESPONSE_S = 30
RESOLVED_HOLD_S = 60  # ignore new detections this long after a check ends


def load_config(path=CONFIG):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


class Telegram:
    def __init__(self, token):
        self.base = f'https://api.telegram.org/bot{token}/'

    def call(self, method, http_timeout=10, **params):
        data = urllib.parse.urlencode(
            {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()}
        ).encode()
        with urllib.request.urlopen(self.base + method, data, timeout=http_timeout) as r:
            reply = json.loads(r.read())
        if not reply.get('ok'):
            raise OSError(reply.get('description', 'Telegram error'))
        return reply['result']

    def send(self, chat_id, text, buttons=None):
        params = {'chat_id': chat_id, 'text': text}
        if buttons:
            params['reply_markup'] = {
                'inline_keyboard': [[{'text': t, 'callback_data': d} for t, d in buttons]]
            }
        self.call('sendMessage', **params)

    def poll(self, on_reply, stop):
        """Long-poll for button presses and messages; on_reply(chat_id, 'ok' | 'help')."""
        offset = None
        while not stop.is_set():
            params = {'timeout': 25}  # long poll on Telegram's side
            if offset:
                params['offset'] = offset
            try:
                updates = self.call('getUpdates', http_timeout=35, **params)
            except OSError:
                time.sleep(5)
                continue
            for u in updates:
                offset = u['update_id'] + 1
                if 'callback_query' in u:
                    q = u['callback_query']
                    try:
                        self.call('answerCallbackQuery', callback_query_id=q['id'])
                    except OSError:
                        pass
                    on_reply(str(q['message']['chat']['id']), q.get('data', ''))
                elif 'message' in u:
                    text = u['message'].get('text', '').lower()
                    answer = (
                        'help' if 'help' in text else 'ok' if 'ok' in text or 'fine' in text else ''
                    )
                    if answer:
                        on_reply(str(u['message']['chat']['id']), answer)


class AlertManager:
    """idle -> checking (countdown) -> ok | escalated. Thread-safe; tick() drives timeouts."""

    def __init__(self, config, sender=None, clock=time.time):
        self.name = config.get('name', 'The wearer')
        self.wearer = str(config.get('wearer_chat_id', '') or '')
        self.contacts = [str(c) for c in config.get('contact_chat_ids', [])]
        self.response_s = config.get('response_s', RESPONSE_S)
        self.sender = sender
        self.clock = clock
        self.lock = threading.Lock()
        self.state = 'idle'
        self.deadline = self.resolved_at = 0
        self.log = []  # (time, text) shown on the page

    @property
    def telegram_ready(self):
        return bool(self.sender and self.wearer and self.contacts)

    def _note(self, text):
        self.log.append((self.clock(), text))
        del self.log[:-8]

    def _send(self, chat_id, text, buttons=None):
        """Send in the background so a slow network never blocks detection."""
        if not self.sender or not chat_id:
            return

        def work():
            try:
                self.sender.send(chat_id, text, buttons)
            except OSError as exc:
                with self.lock:
                    self._note(f'Telegram failed: {exc}')

        threading.Thread(target=work, daemon=True).start()

    def trigger(self, source):
        with self.lock:
            now = self.clock()
            if self.state == 'checking' or now - self.resolved_at < RESOLVED_HOLD_S:
                return False
            self.state, self.deadline = 'checking', now + self.response_s
            self._note(f'Possible fall ({source}); asking the wearer')
            self._send(
                self.wearer,
                f'Possible fall detected at {time.strftime("%H:%M")}. Are you OK?',
                [("✅ I'm OK", 'ok'), ('🆘 I need help', 'help')],
            )
            return True

    def respond(self, answer, via):
        with self.lock:
            if self.state != 'checking':
                return
            if answer == 'ok':
                self._finish('ok', f'Wearer is OK ({via}); no one alerted')
                self._send(self.wearer, 'Thanks. No one has been alerted.')
            elif answer == 'help':
                self._escalate(f'wearer asked for help ({via})')

    def on_telegram(self, chat_id, answer):
        if chat_id == self.wearer:
            self.respond(answer, 'Telegram')

    def tick(self):
        with self.lock:
            self._expire(self.clock())
            if self.state == 'checking' and self.clock() >= self.deadline:
                self._escalate(f'no response in {self.response_s} s')

    def _escalate(self, reason):
        self._finish('escalated', f'Loved ones alerted: {reason}')
        text = (
            f'⚠ {self.name} may have fallen at {time.strftime("%H:%M")} and '
            f'{"asked for help" if "help" in reason else "has not responded"}. Please check on them.'
        )
        for chat in self.contacts:
            self._send(chat, text)
        if not self.contacts:
            self._note('No contacts configured: nobody could be messaged')

    def _finish(self, state, note):
        self.state, self.resolved_at = state, self.clock()
        self._note(note)

    def _expire(self, now):
        # A finished check returns to idle so the next fall can raise a new one.
        if self.state in ('ok', 'escalated') and now - self.resolved_at >= RESOLVED_HOLD_S:
            self.state = 'idle'

    def status(self):
        with self.lock:
            now = self.clock()
            self._expire(now)
            return {
                'state': self.state,
                'seconds_left': max(0, round(self.deadline - now))
                if self.state == 'checking'
                else None,
                'telegram': self.telegram_ready,
                'log': [{'age': round(now - t), 'text': x} for t, x in reversed(self.log)],
            }


def setup(token, name):
    bot = Telegram(token)
    chats = {}
    for u in bot.call('getUpdates', http_timeout=15):
        msg = u.get('message') or {}
        chat = msg.get('chat') or {}
        if chat:
            chats[str(chat['id'])] = chat.get('first_name') or chat.get('title') or '?'
    if not chats:
        raise SystemExit(
            'No chats found. Each person must open the bot in Telegram and press Start, then rerun.'
        )
    print('People who pressed Start:')
    ids = list(chats)
    for i, cid in enumerate(ids, 1):
        print(f'  {i}. {chats[cid]} (chat id {cid})')
    wearer = ids[int(input('Number of the WEARER: ')) - 1]
    contacts = [
        ids[int(x) - 1]
        for x in input('Numbers of the LOVED ONES (comma-separated): ').split(',')
        if x.strip()
    ]
    CONFIG.write_text(
        json.dumps(
            {
                'telegram_token': token,
                'name': name,
                'wearer_chat_id': wearer,
                'contact_chat_ids': contacts,
                'response_s': RESPONSE_S,
            },
            indent=2,
        )
        + '\n'
    )
    print(f'Saved {CONFIG} (gitignored). Restart tools/collect.py to use it.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('setup')
    s.add_argument('--token', required=True)
    s.add_argument('--name', default='The wearer', help='name used in messages to loved ones')
    args = p.parse_args()
    setup(args.token, args.name)
