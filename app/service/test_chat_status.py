# -*- coding: utf-8 -*-
"""Telegram's word that a person blocked the bot or let it back: the mark a refused message leaves, both ways.

Temporary database, made-up ids. Run from the repo root: python app/service/test_chat_status.py
"""
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service import chat_status  # noqa: E402


class ChatStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, 'test.sqlite')
        joined = (datetime.datetime.utcnow() - datetime.timedelta(days=3, hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        self._sql("CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER, created_at TEXT, deleted_at TEXT)")
        self._sql("INSERT INTO users (telegramId, created_at) VALUES (7001, ?), (7002, NULL)", joined)
        self.events = []

    def tearDown(self):
        self.tmp.cleanup()

    def _sql(self, sql, *params):
        connection = sqlite3.connect(self.db)
        try:
            with connection:
                return connection.execute(sql, params).fetchall()
        finally:
            connection.close()

    def _changed(self, telegram_id, stopped):
        return chat_status.changed(telegram_id, stopped, self.db, lambda *args, **kwargs: self.events.append(args))

    def _mark(self, telegram_id):
        return self._sql("SELECT deleted_at FROM users WHERE telegramId = ?", telegram_id)[0][0]

    def test_blocked_and_back(self):
        self.assertTrue(self._changed(7001, True))
        first = self._mark(7001)
        self.assertIsNotNone(first)
        self._sql("UPDATE users SET deleted_at = '2026-01-01 00:00:00' WHERE telegramId = 7001")
        self.assertFalse(self._changed(7001, True), "marked by a refused message before: its time stays")
        self.assertEqual(self._mark(7001), '2026-01-01 00:00:00')
        self.assertTrue(self._changed(7001, False))
        self.assertIsNone(self._mark(7001))
        self.assertEqual(self.events, [(7001, 'bot_blocked', {'days': 3}), (7001, 'bot_blocked', {'days': 3}),
                                       (7001, 'bot_unblocked', {})])
        self.assertIsNone(self._mark(7002), "nobody else is touched")

    def test_an_old_account_has_no_days(self):
        self.assertTrue(self._changed(7002, True))
        self.assertEqual(self.events, [(7002, 'bot_blocked', {})])

    def test_a_stranger_gets_no_row(self):
        for stopped in (True, False):
            self.assertFalse(self._changed(7999, stopped))
        self.assertEqual(self._sql("SELECT COUNT(*) FROM users"), [(2,)])
        self.assertEqual(self.events, [])


if __name__ == '__main__':
    unittest.main()
