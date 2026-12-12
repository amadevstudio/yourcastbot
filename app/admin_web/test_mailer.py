"""Admin broadcast through its real queued job and SQLite, with a stub Bot API."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.admin_web import mail_jobs, mailer  # noqa: E402
from db.sqliteAdapter import SQLighter  # noqa: E402
from lib.telegram.general.delivery_errors import DeliveryReason, confirmed_delivery_reason  # noqa: E402
from lib.telegram.general.errors import channel_gone_error, user_unavailable_error  # noqa: E402
from telebot.apihelper import ApiTelegramException  # noqa: E402


def BotApiError(code, description):
    return ApiTelegramException("sendMessage", None, {"error_code": code, "description": description})


class AdminMailerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = os.path.join(temp.name, "yourcast.db")
        with closing(sqlite3.connect(self.database)) as con, con:
            con.executescript("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    telegramId INTEGER NOT NULL UNIQUE,
                    deleted_at TEXT
                );
                CREATE TABLE user_channel_cs (
                    user_telegram_id INTEGER,
                    channel_id INTEGER,
                    notify INTEGER NOT NULL DEFAULT 1
                );
            """)
            con.executemany("INSERT INTO users (telegramId) VALUES (?)",
                            [(i,) for i in range(101, 110)])
            con.execute("INSERT INTO user_channel_cs (user_telegram_id, channel_id) VALUES (101, 42)")

    def run_broadcast(self, recipients, failures=None):
        calls = []
        failures = failures or {}

        class FakeBot:
            def send_message(self, tgid, message, **kwargs):
                if message == "Broadcast fixture":
                    calls.append(tgid)
                    if tgid in failures:
                        raise failures[tgid]

        job = mail_jobs.enqueue(message="Broadcast fixture", recipients_text=recipients,
                                to_creator_only=False, database=self.database)
        with patch.object(mailer, "_bot", return_value=FakeBot()):
            mailer.mailer_loop(database=self.database, stop_after=1)
        return calls, mail_jobs.get_job(job["id"], database=self.database)

    def test_bad_recipient_does_not_stop_broadcast_and_channel_is_skipped(self):
        calls, done = self.run_broadcast("101,@channel_handle,-100999,102")
        self.assertEqual(calls, [101, 102])
        self.assertEqual((done["status"], done["sent"], done["failed"], done["skipped"], done["cursor_index"]),
                         ("done", 2, 1, 1, 4))
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute(
                "SELECT tgid, result, reason_code FROM admin_mail_events ORDER BY id"
            ).fetchall(), [
                ("101", "sent", None),
                ("@channel_handle", "failed", "invalid_recipient"),
                ("-100999", "skipped", "channel_skipped"),
                ("102", "sent", None),
            ])

    def test_only_confirmed_private_unreachable_users_are_marked(self):
        lookalike = RuntimeError("Forbidden: bot was blocked by the user")
        lookalike.error_code = 403
        lookalike.description = "Forbidden: bot was blocked by the user"
        calls, done = self.run_broadcast("101,102,103,104,105,106,107,-501,-502,-503,109,108", {
            101: BotApiError(403, "Forbidden: bot was blocked by the user"),
            102: BotApiError(403, "Forbidden: user is deactivated"),
            103: BotApiError(400, "Bad Request: chat not found"),
            104: BotApiError(429, "Too Many Requests: retry after 1"),
            105: BotApiError(502, "Bad Gateway"),
            106: TimeoutError("network timeout"),
            107: RuntimeError("Forbidden: bot was blocked by the user"),
            -501: BotApiError(403, "Forbidden: bot was kicked from the group chat"),
            -502: BotApiError(400, "Bad Request: group chat was upgraded to a supergroup chat"),
            -503: BotApiError(403, "Forbidden: the group chat was deleted"),
            109: lookalike,
        })
        self.assertEqual(calls[-1], 108)
        self.assertEqual((done["status"], done["sent"], done["failed"]), ("done", 1, 11))
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute(
                "SELECT telegramId FROM users WHERE deleted_at IS NOT NULL ORDER BY telegramId"
            ).fetchall(), [(101,), (102,)])
            self.assertEqual(con.execute("SELECT user_telegram_id, channel_id FROM user_channel_cs").fetchall(), [(101, 42)])
            self.assertEqual(dict(con.execute(
                "SELECT tgid, reason_code FROM admin_mail_events WHERE result='failed'"
            )), {
                "101": "bot_blocked", "102": "user_deactivated", "103": "chat_not_found",
                "104": "rate_limited", "105": "transient", "106": "transient", "107": "unknown",
                "-501": "group_removed", "-502": "group_migrated", "-503": "group_deleted", "109": "unknown",
            })
        recent = {row["tgid"]: row for row in done["recent_errors"]}
        self.assertEqual(recent["-501"]["reason_code"], "group_removed")
        self.assertIn("Forbidden: bot was kicked from the group chat", recent["-501"]["error"])
        with SQLighter(self.database) as db:
            self.assertNotIn(101, [u["telegramId"] for u in db.get_all_users()])
            self.assertTrue(db.restore_user_tg(101))
            self.assertIn(101, [u["telegramId"] for u in db.get_all_users()])

    def test_standard_sender_retains_legacy_unavailable_and_channel_policy(self):
        structured = BotApiError(403, "bot was blocked by the user")
        self.assertEqual(confirmed_delivery_reason(structured), DeliveryReason.BOT_BLOCKED)
        self.assertTrue(user_unavailable_error(structured))
        old_error = RuntimeError("Bad Request: group chat was upgraded to a supergroup chat")
        self.assertTrue(user_unavailable_error(old_error))
        self.assertEqual(confirmed_delivery_reason(old_error), DeliveryReason.UNKNOWN)
        legacy_deactivated = type("InputUserDeactivatedError", (Exception,), {})()
        self.assertTrue(user_unavailable_error(legacy_deactivated))
        legacy_channel = type("ChannelPrivateError", (Exception,), {})()
        self.assertTrue(channel_gone_error(legacy_channel))
        self.assertFalse(user_unavailable_error(legacy_channel))

    def test_existing_event_table_migrates_without_reclassifying_history(self):
        with closing(sqlite3.connect(self.database)) as con, con:
            con.executescript("""
                CREATE TABLE admin_mail_events (
                    id INTEGER PRIMARY KEY,
                    job_id INTEGER NOT NULL,
                    tgid TEXT NOT NULL,
                    result TEXT NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                INSERT INTO admin_mail_events (job_id, tgid, result, error)
                VALUES (1, '101', 'failed', 'legacy error');
            """)
        old = mail_jobs.recent_errors(1, database=self.database)[0]
        self.assertEqual((old["error"], old["reason_code"]), ("legacy error", None))
        job = mail_jobs.enqueue(message="current", database=self.database)
        mail_jobs.record_outcome(job["id"], 102, "failed", cursor_index=1,
                                 error="current error", database=self.database,
                                 reason_code=DeliveryReason.UNKNOWN)
        self.assertEqual(mail_jobs.recent_errors(job["id"], database=self.database)[0]["reason_code"], "unknown")

    def test_api_and_worker_migrate_while_old_writer_is_active(self):
        with closing(sqlite3.connect(self.database)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute(mail_jobs.CREATE_SQL)
            con.execute(mail_jobs.EVENTS_SQL.replace("    reason_code TEXT,\n", ""))
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT INTO admin_mail_events (job_id,tgid,result,error) VALUES (42,'101','failed','old')")
            child_code = """
import sys
from app.admin_web import mail_jobs
print("starting", flush=True)
mail_jobs.ensure_table(sys.argv[1])
print(mail_jobs.recent_errors(42, database=sys.argv[1])[0]["reason_code"], flush=True)
"""
            children = [
                subprocess.Popen([sys.executable, "-c", child_code, self.database],
                                 cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for _ in range(2)
            ]
            try:
                for child in children:
                    self.assertEqual(child.stdout.readline().strip(), "starting")
                    self.assertIsNone(child.poll())
                con.commit()
                for child in children:
                    stdout, stderr = child.communicate(timeout=10)
                    self.assertEqual(child.returncode, 0, stderr)
                    self.assertEqual(stdout.strip(), "None")
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                    child.communicate()
            self.assertEqual([row[1] for row in con.execute("PRAGMA table_info(admin_mail_events)")]
                             .count("reason_code"), 1)
            cols = {row[1] for row in con.execute("PRAGMA table_info(admin_mail_jobs)")}
            self.assertTrue({"cursor_index", "recipients_json"} <= cols)

    def test_failed_outcome_commit_rolls_back_then_recovers_frozen_queue(self):
        job = mail_jobs.enqueue(message="resume fixture", recipients_text="101,102,103",
                                to_creator_only=False, database=self.database)
        mail_jobs.claim_next(database=self.database)
        mail_jobs.set_recipients(job["id"], [101, 102, 103], database=self.database)
        mail_jobs.record_outcome(job["id"], 101, "sent", cursor_index=1, database=self.database)
        with closing(sqlite3.connect(self.database)) as con, con:
            con.execute("""
                CREATE TRIGGER fail_mark BEFORE UPDATE OF deleted_at ON users
                BEGIN SELECT RAISE(ABORT, 'fixture write failure'); END
            """)
        calls = []

        def send(tgid, message, *_):
            if message == "resume fixture":
                calls.append(tgid)
                if tgid == 102:
                    return False, BotApiError(403, "Forbidden: bot was blocked by the user")
            return True, None

        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture write failure"):
            mailer.process_job(mail_jobs.get_job(job["id"], database=self.database),
                               database=self.database, send_fn=send)
        self.assertEqual(calls, [102])
        interrupted = mail_jobs.get_job(job["id"], database=self.database)
        self.assertEqual((interrupted["cursor_index"], interrupted["sent"], interrupted["failed"]), (1, 1, 0))
        with closing(sqlite3.connect(self.database)) as con, con:
            self.assertEqual(con.execute("SELECT tgid FROM admin_mail_events").fetchall(), [("101",)])
            self.assertIsNone(con.execute("SELECT deleted_at FROM users WHERE telegramId=102").fetchone()[0])
            con.execute("DROP TRIGGER fail_mark")
        mailer.mailer_loop(database=self.database, send_fn=send, stop_after=1)
        self.assertEqual(calls, [102, 102, 103])  # Telegram may receive uncommitted sends again.
        resumed = mail_jobs.get_job(job["id"], database=self.database)
        self.assertEqual((resumed["status"], resumed["cursor_index"], resumed["sent"], resumed["failed"]),
                         ("done", 3, 2, 1))
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute("SELECT tgid FROM admin_mail_events ORDER BY id").fetchall(),
                             [("101",), ("102",), ("103",)])
            self.assertIsNotNone(con.execute("SELECT deleted_at FROM users WHERE telegramId=102").fetchone()[0])

    def test_repeated_confirmed_block_does_not_replace_deleted_at_or_create_user(self):
        with closing(sqlite3.connect(self.database)) as con, con:
            con.execute("UPDATE users SET deleted_at='original' WHERE telegramId=101")
        blocked = BotApiError(403, "Forbidden: bot was blocked by the user")
        self.run_broadcast("101,101,110", {101: blocked, 110: blocked})
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute("SELECT telegramId, deleted_at FROM users WHERE deleted_at IS NOT NULL")
                             .fetchall(), [(101, "original")])
            self.assertIsNone(con.execute("SELECT 1 FROM users WHERE telegramId=110").fetchone())


if __name__ == "__main__":
    unittest.main()
