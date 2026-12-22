"""Admin broadcast through its real queued job and SQLite, with a stub Bot API."""

import json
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

    def test_texts_by_language_with_a_button(self):
        from app.admin_web import mail_variants
        with closing(sqlite3.connect(self.database)) as con, con:
            con.execute("ALTER TABLE users ADD COLUMN lang TEXT")
            for tgid, lang in ((101, "ru"), (102, "pt-br"), (103, "uz"), (104, None)):
                con.execute("UPDATE users SET lang=? WHERE telegramId=?", (lang, tgid))
            con.execute("INSERT INTO users (telegramId, lang) VALUES (-500, 'ru')")
            con.execute("INSERT INTO users (telegramId, lang) VALUES ('@old_channel', 'ru')")  # there is such a row
            con.execute("DELETE FROM users WHERE telegramId BETWEEN 105 AND 109")
        written = mail_variants.read(json.dumps({
            "texts": {"ru": "Привет", "pt-BR": "Olá", "es": " "}, "private_only": True, "silent": True,
            "button": {"url": "https://listen.example/top", "texts": {"": "Open", "ru": "Открыть"}}}))
        self.assertEqual(set(written["texts"]), {"ru", "pt-BR"})  # a blank text is no text
        got = []

        quiet = []

        def send(tgid, message, *_, markup=None, silent=False):
            quiet.append(silent)
            button = json.loads(markup.to_json())["inline_keyboard"][0][0] if markup else None
            got.append((tgid, message, button))
            return True, None

        def broadcast(**kwargs):
            got.clear()
            job = mail_jobs.enqueue(message="Hello", variants=written, database=self.database, **kwargs)
            with patch.object(mailer.config, "web_base_url", "https://listen.example"), \
                    patch.object(mailer.config, "creatorId", 101):
                mailer.mailer_loop(database=self.database, send_fn=send, stop_after=1)
            return job["id"], [item for item in got if item[2]]

        job_id, sent = broadcast(to_creator_only=False)
        self.assertEqual([(tgid, message, button["text"]) for tgid, message, button in sent], [
            (101, "Привет", "Открыть"), (102, "Olá", "Open"), (103, "Hello", "Open"), (104, "Hello", "Open")])
        self.assertEqual(sent[0][2]["web_app"], {"url": "https://listen.example/top"})  # never the group -500
        shown = mail_jobs.public(mail_jobs.get_job(job_id, self.database))
        self.assertEqual((shown["languages"], shown["button"]["texts"][""], shown["private_only"]), (["pt-BR", "ru"], "Open", True))
        self.assertNotIn("recipients_json", shown)
        self.assertEqual((shown["silent"], quiet.count(True)), (True, 4))  # the reports to the creator are not
        options = []
        with patch.object(mailer, "_bot", return_value=type("Bot", (), {
                "send_message": lambda self, tgid, text, **kwargs: options.append(kwargs)})()):
            mailer.telegram_send(1, "x", "html", [], "", silent=True)
            mailer.telegram_send(1, "x", "", [], "")
        self.assertEqual(options, [{"parse_mode": "HTML", "disable_notification": True}, {}])
        self.assertEqual((shown["status"], shown["total"]), ("done", 4))
        _, sent = broadcast(to_creator_only=True)
        self.assertEqual([message for _, message, _ in sent], ["Hello", "Привет", "Olá"])  # the test: every language
        group = json.loads(mail_variants.markup(written, "ru", -500).to_json())["inline_keyboard"][0][0]
        self.assertEqual((group.get("url"), group.get("web_app")), ("https://listen.example/top", None))
        for wrong in ({"texts": {"xx": "a"}}, {"button": {"url": "http://a.example", "texts": {"": "a"}}},
                      {"button": {"url": "https://a.example", "texts": {"ru": "a"}}},
                      {"button": {"url": "https://a.example", "texts": {"": "a" * 65}}}, [], "x"):
            with self.assertRaises(ValueError):
                mail_variants.read(json.dumps(wrong))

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
            self.assertTrue({"cursor_index", "recipients_json", "pending_delivery"} <= cols)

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
        self.assertEqual(calls, [102])
        pending = mail_jobs.get_job(job["id"], self.database)["uncertain_delivery"]
        mail_jobs.resolve_uncertain(job["id"], pending["token"], "retry", "admin", self.database)
        mail_jobs.resume(job["id"], self.database)
        mailer.mailer_loop(database=self.database, send_fn=send, stop_after=1)
        self.assertEqual(calls, [102, 102, 103])  # Only an explicit retry may repeat the recipient.
        resumed = mail_jobs.get_job(job["id"], database=self.database)
        self.assertEqual((resumed["status"], resumed["cursor_index"], resumed["sent"], resumed["failed"]),
                         ("done", 3, 2, 1))
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute("SELECT tgid FROM admin_mail_events ORDER BY id").fetchall(),
                             [("101",), ("102",), ("103",)])
            self.assertIsNotNone(con.execute("SELECT deleted_at FROM users WHERE telegramId=102").fetchone()[0])

    def test_receipt_is_checkpointed_before_call_and_commit_retries_only_locally(self):
        for crash_after_write in (False, True):
            seen, commits = [], []
            job = mail_jobs.enqueue(message="fixture", recipients_text="101,102", to_creator_only=False,
                                    database=self.database)
            original = mail_jobs.record_outcome

            def flaky(*args, **kwargs):
                commits.append(args[1])
                if len(commits) == 1:
                    if crash_after_write:
                        original(*args, **kwargs)
                    raise sqlite3.OperationalError("database is locked")
                original(*args, **kwargs)

            def send(tgid, message, *_):
                if message == "fixture":
                    seen.append(tgid)
                    with closing(sqlite3.connect(self.database)) as con:
                        marker, = con.execute(
                            "SELECT pending_delivery FROM admin_mail_jobs WHERE id=?", (job["id"],)).fetchone()
                        self.assertEqual(json.loads(marker)["tgid"], str(tgid))
                return True, None

            with patch.object(mail_jobs, "record_outcome", side_effect=flaky), patch.object(mailer.time, "sleep"):
                mailer.mailer_loop(self.database, send, stop_after=1)
            done = mail_jobs.get_job(job["id"], self.database)
            self.assertEqual((done["status"], done["sent"], done["cursor_index"]), ("done", 2, 2))
            self.assertEqual(seen, [101, 102])
            with closing(sqlite3.connect(self.database)) as con:
                self.assertEqual(con.execute(
                    "SELECT count(*) FROM admin_mail_events WHERE job_id=?", (job["id"],)).fetchone(), (2,))

    def test_acked_but_uncommitted_waits_for_manual_confirmation_across_restart(self):
        job = mail_jobs.enqueue(message="fixture", recipients_text="101,102", to_creator_only=False,
                                database=self.database)
        calls = []

        def send(tgid, message, *_):
            if message == "fixture":
                calls.append(tgid)
            return True, None

        # A persistent disk error is not fixed by just retrying the recipient.
        with patch.object(mail_jobs, "record_outcome", side_effect=sqlite3.OperationalError("disk I/O error")), \
                patch.object(mailer.time, "sleep"), self.assertRaises(sqlite3.OperationalError):
            mailer.mailer_loop(self.database, send, stop_after=1)
        pending = mail_jobs.get_job(job["id"], self.database)
        self.assertEqual((pending["status"], pending["cursor_index"], pending["can_resume"]),
                         ("uncertain", 0, False))
        token = pending["uncertain_delivery"]["token"]
        self.assertEqual(mail_jobs.resume(job["id"], self.database)["status"], "uncertain")
        mailer.mailer_loop(self.database, send, stop_after=1)
        self.assertEqual(calls, [101])
        with self.assertRaises(ValueError):
            mail_jobs.resolve_uncertain(job["id"], "stale", "sent", "admin", self.database)
        with self.assertRaises(ValueError):
            mail_jobs.resolve_uncertain(job["id"], token, "ignore", "admin", self.database)
        result = mail_jobs.resolve_uncertain(job["id"], token, "sent", "admin", self.database)
        self.assertEqual((result["status"], result["sent"], result["cursor_index"]), ("paused", 1, 1))
        with self.assertRaises(ValueError):
            mail_jobs.resolve_uncertain(job["id"], token, "retry", "admin", self.database)
        mail_jobs.resume(job["id"], self.database)
        mailer.mailer_loop(self.database, send, stop_after=1)
        self.assertEqual(calls, [101, 102])
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute(
                "SELECT tgid, decision, resolved_by FROM admin_mail_resolutions").fetchall(),
                [("101", "sent", "admin")])

    def test_process_death_fences_tokens_and_cancel_during_inflight(self):
        job = mail_jobs.enqueue(message="fixture", recipients_text="101", to_creator_only=False,
                                database=self.database)
        jid = job["id"]
        mail_jobs.claim_next(self.database)
        mail_jobs.set_recipients(jid, ["101"], self.database)
        marker = mail_jobs.begin_delivery(jid, "101", 0, self.database)
        mail_jobs.request_cancel(jid, self.database)
        mail_jobs.recover_interrupted(self.database)
        pending = mail_jobs.get_job(jid, self.database)
        self.assertEqual(pending["status"], "uncertain")
        first = pending["uncertain_delivery"]["token"]
        resolved = mail_jobs.resolve_uncertain(jid, first, "retry", "admin", self.database)
        self.assertEqual((resolved["status"], resolved["cursor_index"]), ("paused", 0))
        mail_jobs.resume(jid, self.database)
        mail_jobs.claim_next(self.database)
        mail_jobs.begin_delivery(jid, "101", 0, self.database)
        with self.assertRaises(RuntimeError):
            mail_jobs.record_outcome(jid, "101", "sent", cursor_index=1, pending_delivery=marker,
                                     database=self.database)
        mail_jobs.recover_interrupted(self.database)
        second = mail_jobs.get_job(jid, self.database)["uncertain_delivery"]["token"]
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            mail_jobs.resolve_uncertain(jid, first, "sent", "admin", self.database)
        done = mail_jobs.resolve_uncertain(jid, second, "failed", "admin", self.database)
        self.assertEqual((done["status"], done["cursor_index"], done["failed"]), ("done", 1, 1))
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM users WHERE deleted_at IS NOT NULL").fetchone(),
                             (0,))

    def test_retry_after_retries_only_the_rejected_part(self):
        from unittest.mock import MagicMock
        rate_limit = ApiTelegramException("sendPhoto", None, {
            "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 12}})
        bot = MagicMock()
        bot.send_photo.side_effect = [True, rate_limit, True]
        with patch.object(mailer, "_bot", return_value=bot), patch.object(mailer.time, "sleep") as sleep:
            ok, error = mailer.telegram_send(101, "fixture", "HTML", [], "photo", file_ids=["one", "two"])
        self.assertEqual((ok, error), (True, None))
        sleep.assert_called_once_with(13)
        self.assertEqual([x.args[1] for x in bot.send_photo.call_args_list], ["one", "two", "two"])
        bot.send_message.side_effect = rate_limit
        with patch.object(mailer, "_bot", return_value=bot), patch.object(mailer.time, "sleep") as sleep:
            ok, error = mailer.telegram_send(101, "fixture", "", [], "", retries=1)
        self.assertEqual((ok, error), (False, rate_limit))
        self.assertEqual(bot.send_message.call_count, 2)
        sleep.assert_called_once_with(13)

    def test_requests_network_failure_is_transient_without_automatic_resend(self):
        from requests.exceptions import ConnectionError, ReadTimeout
        for exc in (ConnectionError("connection"), ReadTimeout("no ACK")):
            calls, job = self.run_broadcast("101,102", {101: exc})
            self.assertEqual(calls, [101, 102])
            self.assertEqual(job["recent_errors"][0]["reason_code"], "transient")

    def test_old_uncertain_job_stays_visible_until_resumed(self):
        jid = mail_jobs.enqueue(message="fixture", recipients_text="101", to_creator_only=False,
                                database=self.database)["id"]
        mail_jobs.claim_next(self.database)
        mail_jobs.set_recipients(jid, ["101"], self.database)
        mail_jobs.begin_delivery(jid, "101", 0, self.database)
        mail_jobs.recover_interrupted(self.database)
        mail_jobs.enqueue("newer", database=self.database)

        def old():
            return next(row for row in mail_jobs.list_jobs(1, self.database) if row["id"] == jid)

        mail_jobs.resolve_uncertain(jid, old()["uncertain_delivery"]["token"], "retry", "admin", self.database)
        self.assertTrue(old()["can_resume"])

    def test_live_worker_recovers_an_interrupted_job_before_advancing_to_next(self):
        first, second = [mail_jobs.enqueue(message="fixture", recipients_text=tgid, to_creator_only=False,
                                           database=self.database)["id"] for tgid in ("101", "102")]
        original = mail_jobs.record_outcome
        real_calls = []

        def send(tgid, message, *_):
            if message == "fixture":
                real_calls.append(tgid)
            return True, None

        def fail_first(jid, *args, **kwargs):
            if jid == first:
                raise sqlite3.OperationalError("persistent local error")
            original(jid, *args, **kwargs)

        def until_idle(seconds):
            if seconds == 1:  # no more queued work
                raise SystemExit

        with patch.object(mail_jobs, "record_outcome", side_effect=fail_first), \
                patch.object(mailer.time, "sleep", side_effect=until_idle), self.assertRaises(SystemExit):
            mailer.mailer_loop(self.database, send)
        self.assertEqual(real_calls, [101, 102])
        self.assertEqual(mail_jobs.get_job(first, self.database)["status"], "uncertain")
        self.assertEqual(mail_jobs.get_job(second, self.database)["status"], "done")

    def test_repeated_confirmed_block_does_not_replace_deleted_at_or_create_user(self):
        with closing(sqlite3.connect(self.database)) as con, con:
            con.execute("UPDATE users SET deleted_at='original' WHERE telegramId=101")
        blocked = BotApiError(403, "Forbidden: bot was blocked by the user")
        self.run_broadcast("101,101,110", {101: blocked, 110: blocked})
        with closing(sqlite3.connect(self.database)) as con:
            self.assertEqual(con.execute("SELECT telegramId, deleted_at FROM users WHERE deleted_at IS NOT NULL")
                             .fetchall(), [(101, "original")])
            self.assertIsNone(con.execute("SELECT 1 FROM users WHERE telegramId=110").fetchone())

    def test_message_refused_to_all_stops_the_job(self):
        refused = BotApiError(400, "Bad Request: can't parse entities: unsupported start tag")
        calls, done = self.run_broadcast("101,102,103,104,105", {i: refused for i in range(101, 106)})
        self.assertEqual(calls, [101, 102, 103])
        self.assertEqual((done["status"], done["sent"], done["failed"], done["cursor_index"]), ("failed", 0, 3, 3))
        self.assertIn("stopped", done["last_error"])

    def test_recipient_400s_and_a_sent_message_do_not_stop(self):
        refused = BotApiError(400, "Bad Request: chat not found")
        calls, done = self.run_broadcast("101,102,103,104", {101: refused, 102: refused, 103: refused})
        self.assertEqual((calls, done["status"]), ([101, 102, 103, 104], "done"))
        odd = BotApiError(400, "Bad Request: something about this chat")
        calls, done = self.run_broadcast("105,106,107,108,109", {106: odd, 107: odd, 108: odd})
        self.assertEqual((calls, done["status"], done["sent"]), ([105, 106, 107, 108, 109], "done", 2))

    def test_error_details_never_keep_the_token(self):
        token = "123456789:AAH" + "x" * 32
        leak = RuntimeError("HTTPSConnectionPool: /bot%s/sendMessage failed" % token)
        _calls, done = self.run_broadcast("101", {101: leak})
        with closing(sqlite3.connect(self.database)) as con:
            stored = con.execute("SELECT error FROM admin_mail_events WHERE tgid='101'").fetchone()[0]
        self.assertNotIn(token, stored)
        self.assertNotIn(token, json.dumps(done, default=str))

    def test_length_as_telegram_counts_it(self):
        self.assertIsNone(mail_jobs.too_long("a" * 4096))
        self.assertIn("4097 of 4096", mail_jobs.too_long("a" * 4097))
        self.assertIsNone(mail_jobs.too_long("<b>%s</b>&amp;" % ("a" * 4095), "html"))
        self.assertIsNotNone(mail_jobs.too_long("<b>%s</b>" % ("a" * 4097), "html"))
        self.assertIsNone(mail_jobs.too_long("[%s](https://example.com/%s)" % ("a" * 4000, "p" * 200), "mrkd"))
        self.assertIsNotNone(mail_jobs.too_long("a" * 1025, with_files=True))
        self.assertIsNotNone(mail_jobs.too_long("\U0001F600" * 2049))  # two UTF-16 units each

    def test_api_shows_no_paths_and_an_ended_job_gives_its_files_back(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        folder = os.path.join(work.name, "tmp", "admin_mail", "job1")
        files = []
        for index in range(2):
            os.makedirs(os.path.join(folder, str(index)))
            path = os.path.join(folder, str(index), "a.jpg")
            open(path, "wb").close()
            files.append({"path": path, "filename": "a.jpg"})
        outside = os.path.join(work.name, "keep.jpg")
        open(outside, "wb").close()
        with patch.object(mail_jobs.config, "work_dir", work.name):
            job = mail_jobs.enqueue(message="x", attachment_type="image", attachments=files,
                                    database=self.database)
            shown = mail_jobs.public(job)
            self.assertNotIn(work.name, json.dumps(shown, default=str))
            self.assertEqual(shown["attachments"], [{"filename": "a.jpg"}, {"filename": "a.jpg"}])
            mail_jobs.finish(job["id"], mail_jobs.STATUS_PAUSED, database=self.database)
            self.assertTrue(os.path.isdir(folder))  # a paused job may resume
            mail_jobs.finish(job["id"], mail_jobs.STATUS_DONE, database=self.database)
            self.assertFalse(os.path.exists(folder))
            mail_jobs.remove_files({"attachments": [{"path": outside}]})
            self.assertTrue(os.path.exists(outside))


if __name__ == "__main__":
    unittest.main()
