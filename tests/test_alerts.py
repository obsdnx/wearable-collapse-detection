import time
import unittest

from tools.alerts import RESOLVED_HOLD_S, AlertManager


class FakeSender:
    def __init__(self):
        self.sent = []

    def send(self, chat_id, text, buttons=None):
        self.sent.append((chat_id, text, buttons))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def wait_for(sender, n):  # messages are sent from background threads
    deadline = time.time() + 2
    while len(sender.sent) < n and time.time() < deadline:
        time.sleep(0.01)
    return sender.sent


CONFIG = {'name': 'Ana', 'wearer_chat_id': 1, 'contact_chat_ids': [2, 3], 'response_s': 30}


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.sender, self.clock = FakeSender(), Clock()
        self.m = AlertManager(CONFIG, self.sender, self.clock)

    def test_ok_cancels_without_alerting_contacts(self):
        self.assertTrue(self.m.trigger('rules'))
        first = wait_for(self.sender, 1)[0]
        self.assertEqual(first[0], '1')
        self.assertTrue(first[2])  # OK / help buttons
        self.m.on_telegram('1', 'ok')
        sent = wait_for(self.sender, 2)
        self.assertEqual(self.m.status()['state'], 'ok')
        self.assertEqual({chat for chat, _, _ in sent}, {'1'})

    def test_no_answer_escalates_to_every_contact(self):
        self.m.trigger('AI')
        self.clock.t += 29
        self.m.tick()
        self.assertEqual(self.m.status()['state'], 'checking')
        self.clock.t += 2
        self.m.tick()
        sent = wait_for(self.sender, 3)
        self.assertEqual(self.m.status()['state'], 'escalated')
        alerts = [text for chat, text, _ in sent if chat in ('2', '3')]
        self.assertEqual(len(alerts), 2)
        self.assertIn('Ana', alerts[0])
        self.assertNotIn(' g', alerts[0])  # no sensor data in messages

    def test_help_escalates_immediately(self):
        self.m.trigger('rules')
        self.m.respond('help', 'page')
        wait_for(self.sender, 3)
        self.assertEqual(self.m.status()['state'], 'escalated')

    def test_only_the_wearer_can_cancel(self):
        self.m.trigger('rules')
        self.m.on_telegram('999', 'ok')
        self.assertEqual(self.m.status()['state'], 'checking')

    def test_repeat_detections_do_not_restart_the_check(self):
        self.assertTrue(self.m.trigger('rules'))
        self.assertFalse(self.m.trigger('AI'))
        self.m.respond('ok', 'page')
        self.clock.t += RESOLVED_HOLD_S - 1
        self.assertFalse(self.m.trigger('rules'))
        self.clock.t += 2
        self.assertTrue(self.m.trigger('rules'))

    def test_works_without_telegram(self):
        m = AlertManager({}, None, self.clock)
        self.assertFalse(m.telegram_ready)
        m.trigger('rules')
        self.clock.t += 31
        m.tick()
        self.assertEqual(m.status()['state'], 'escalated')


if __name__ == '__main__':
    unittest.main()
