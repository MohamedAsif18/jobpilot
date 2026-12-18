import unittest

from pilot import DEMO_JOB, alert, decide, handle, match, open_state, queue, scan

CFG = {"titles": ["Oracle Database Administrator"], "locations": ["Bengaluru"],
       "skills": ["Oracle RAC", "RMAN", "Data Guard", "SQL"],
       "watch_skills": ["GoldenGate"], "chat_id": 7, "owner_id": 7,
       "boards": []}
COMPANY = {"board": "example", "name": "Example"}
NOW = 1_000

class Bot:
    def __init__(self):
        self.calls = []
    def call(self, method, **kwargs):
        self.calls.append((method, kwargs))

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.db = open_state(":memory:")
        self.addCleanup(self.db.close)

    def put(self, demo=True):
        item = match(DEMO_JOB, COMPANY, CFG, demo=demo)
        return item, queue(self.db, item, NOW)

    def callback(self, token, action="approve", user=7, chat=7, kind="private"):
        return {"callback_query": {"id": "q", "from": {"id": user},
            "message": {"chat": {"id": chat, "type": kind}},
            "data": action + ":" + token}}

    def test_match_explains_evidence_and_gaps(self):
        item, token = self.put()
        msg, buttons = alert(item, token)
        self.assertIn("Oracle RAC, RMAN, Data Guard", msg)
        self.assertIn("GoldenGate", msg)
        self.assertIn("DEMO ONLY", msg)
        self.assertTrue(buttons["inline_keyboard"][0][0]["callback_data"].startswith("approve:"))

    def test_filters_unrelated_jobs_and_non_https_links(self):
        self.assertIsNone(match(dict(DEMO_JOB, title="Marketing Manager"), COMPANY, CFG))
        self.assertIsNone(match(dict(DEMO_JOB, absolute_url="http://example.com"), COMPANY, CFG))
        self.assertIsNone(match(dict(DEMO_JOB, location={"name": "London"}), COMPANY, CFG))

    def test_sql_does_not_match_plsql(self):
        cfg = dict(CFG, skills=["SQL"])
        self.assertIsNone(match(dict(DEMO_JOB, content="PL/SQL"), COMPANY, cfg))

    def test_duplicate_posting_is_not_requeued(self):
        item, _ = self.put()
        self.assertIsNone(queue(self.db, item, NOW))

    def test_expiry_and_one_time_approval(self):
        _, token = self.put()
        self.assertEqual(decide(self.db, token, "approve", NOW + 86400, True)[0], "expired")
        self.assertEqual(decide(self.db, token, "approve", NOW + 1, True)[0], "demo_receipt")
        self.assertEqual(decide(self.db, token, "approve", NOW + 2, True)[0], "already_handled")

    def test_skip_is_final(self):
        _, token = self.put()
        self.assertEqual(decide(self.db, token, "skip", NOW + 1, True)[0], "skipped")
        self.assertEqual(decide(self.db, token, "approve", NOW + 2, True)[0], "already_handled")

    def test_live_mode_cannot_submit(self):
        item, token = self.put(False)
        _, buttons = alert(item, token)
        self.assertTrue(buttons["inline_keyboard"][0][0]["callback_data"].startswith("review:"))
        self.assertEqual(decide(self.db, token, "approve", NOW + 1, False)[0], "invalid")
        self.assertEqual(decide(self.db, token, "approve", NOW + 1, True)[0], "invalid")
        self.assertEqual(decide(self.db, token, "review", NOW + 1, False)[0], "needs_you")

    def test_callback_checks_sender_chat_and_mode(self):
        _, token = self.put()
        bot = Bot()
        for update in (self.callback(token, user=8), self.callback(token, chat=8),
                       self.callback(token, kind="group")):
            handle(self.db, bot, update, CFG, True, NOW + 1)
        self.assertEqual([call[1]["text"] for call in bot.calls], ["Not authorized"] * 3)
        handle(self.db, bot, self.callback(token), CFG, True, NOW + 1)
        self.assertEqual(bot.calls[-1][0], "sendMessage")
        self.assertIn("Nothing was sent", bot.calls[-1][1]["text"])

    def test_scan_sends_only_one_alert(self):
        bot = Bot()
        self.assertEqual(scan(self.db, CFG, bot, True), 1)
        self.assertEqual(scan(self.db, CFG, bot, True), 0)
        self.assertEqual(len(bot.calls), 1)

if __name__ == "__main__":
    unittest.main()
