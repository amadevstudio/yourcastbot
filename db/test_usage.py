"""Usage ledger: one row per delivered chat, a download shared, counts per episode, old rows go."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db import usage


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, 'test.sqlite')

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_download_is_shared_by_the_chats_that_got_it(self):
        usage.record_deliveries([101, 102, 102], 'circle', 'https://cdn.example/ep1.mp3',
                                downloaded_mb=30, database=self.db)
        rows = usage.per_user(0, database=self.db)
        self.assertEqual(set(rows), {101, 102})
        self.assertAlmostEqual(rows[101]['mb'], 15)
        self.assertEqual(rows[101]['circle'], 1)
        self.assertEqual(rows[101]['rec'], 0)

    def test_episodes_are_counted_once_per_window(self):
        now = time.time()
        for link in ('https://a/1.mp3', 'https://a/2.mp3', 'https://a/1.mp3'):
            usage.record_deliveries([101], 'rec', link, database=self.db, at=now)
        usage.record_deliveries([101], 'rec', 'https://a/old.mp3', database=self.db,
                                at=now - usage.WEEK_SECONDS - 60)
        usage.record_deliveries([101], 'circle', 'https://a/3.mp3', database=self.db, at=now)
        week = usage.episodes_since(101, 'rec', now - usage.WEEK_SECONDS, database=self.db)
        self.assertEqual(week, {usage.episode_ref('https://a/1.mp3'), usage.episode_ref('https://a/2.mp3')})
        self.assertEqual(usage.first_to_leave(101, 'rec', now - usage.WEEK_SECONDS, database=self.db), now)
        self.assertIsNone(usage.first_to_leave(102, 'rec', 0, database=self.db))

    def test_an_episode_leaves_the_window_after_its_last_delivery(self):
        now = time.time()
        usage.record_deliveries([101], 'rec', 'https://a/1.mp3', database=self.db, at=now - 5 * 86400)
        usage.record_deliveries([101], 'rec', 'https://a/2.mp3', database=self.db, at=now - 3 * 86400)
        usage.record_deliveries([101], 'rec', 'https://a/1.mp3', database=self.db, at=now - 1 * 86400)
        # 1.mp3 again yesterday keeps it in the window: 2.mp3 leaves first
        self.assertEqual(usage.first_to_leave(101, 'rec', now - usage.WEEK_SECONDS, database=self.db),
                         now - 3 * 86400)

    def test_a_public_channel_by_name_is_recorded(self):
        usage.record_deliveries([101, '@show_channel', -1001], 'circle', 'https://a/1.mp3', 30, self.db)
        rows = usage.per_user(0, database=self.db)
        self.assertEqual(set(rows), {101, '@show_channel', -1001})
        self.assertAlmostEqual(rows['@show_channel']['mb'], 10)

    def test_ai_cost_and_prune(self):
        now = time.time()
        usage.record_ai(101, 'ep', 0.031, database=self.db, at=now)
        usage.record_ai(101, 'ep', 0.5, database=self.db, at=now - (usage.KEEP_DAYS + 1) * 86400)
        usage.prune(self.db, now=now)
        rows = usage.per_user(0, database=self.db)
        self.assertEqual(rows[101]['ai'], 1)
        self.assertAlmostEqual(rows[101]['ai_usd'], 0.031)

    def test_no_chats_writes_nothing(self):
        usage.record_deliveries([], 'rec', 'https://a/1.mp3', downloaded_mb=10, database=self.db)
        self.assertEqual(usage.per_user(0, database=self.db), {})

    def test_circle_deliveries_since_includes_owned_channels(self):
        import sqlite3
        now = time.time()
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE IF NOT EXISTS tg_channels (id INTEGER PRIMARY KEY, user_id INTEGER, tg_id TEXT)")
        conn.execute("INSERT INTO tg_channels (user_id, tg_id) VALUES (101, '-100777')")
        conn.execute("INSERT INTO tg_channels (user_id, tg_id) VALUES (101, '@my_cast')")
        conn.execute("INSERT INTO tg_channels (user_id, tg_id) VALUES (202, '-100888')")
        conn.commit()
        conn.close()
        usage.record_deliveries([101, -100777, '@my_cast', -100888], 'circle', 'https://a/1.mp3',
                                database=self.db, at=now - 3600)
        usage.record_deliveries([101], 'rec', 'https://a/2.mp3', database=self.db, at=now - 1800)
        usage.record_deliveries([101], 'circle', 'https://a/3.mp3', database=self.db, at=now - 40 * 86400)
        self.assertEqual(usage.circle_deliveries_since(101, now - 30 * 86400, database=self.db), 3)


if __name__ == '__main__':
    unittest.main()
