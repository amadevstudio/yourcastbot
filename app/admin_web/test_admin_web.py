# -*- coding: utf-8 -*-
"""Admin API: auth, stats, users without N+1, mailing as a job.

Uses a temporary file DB only. Run from the repo root:
python app/admin_web/test_admin_web.py
"""
import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from app.admin_web import auth, mail_jobs, mailer, queries  # noqa: E402
from app.admin_web.server import app  # noqa: E402
from db.hot_indexes import ensure_hot_path_indexes  # noqa: E402
from db.sqliteAdapter import SQLighter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _schema(conn):
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT UNIQUE,
            telegramId INTEGER NOT NULL UNIQUE,
            lang char(15),
            bitrate char(7),
            ref_id INTEGER,
            deleted_at TEXT,
            created_at TEXT
        );
        CREATE TABLE channels (
            id INTEGER PRIMARY KEY,
            itunes_id INTEGER,
            name TEXT
        );
        CREATE TABLE user_channel_cs (
            id INTEGER PRIMARY KEY,
            user_telegram_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            notify INTEGER
        );
        CREATE TABLE user_tariff_cs (
            id INTEGER PRIMARY KEY,
            uid INTEGER NOT NULL,
            tariff_id INTEGER NOT NULL,
            balance INTEGER,
            notify_count INTEGER,
            time_left INTEGER
        );
        CREATE TABLE tariffs (
            id INTEGER PRIMARY KEY,
            level INTEGER NOT NULL,
            price INTEGER NOT NULL,
            notify_count INTEGER NOT NULL,
            compression INTEGER,
            channel_control INTEGER
        );
        CREATE TABLE admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mail TEXT NOT NULL,
            password TEXT NOT NULL
        );
    """)
    conn.execute(
        "INSERT INTO admins (mail, password) VALUES (?, ?)",
        ("ops@yourcast.test", hashlib.sha256(b"secret").hexdigest()),
    )
    conn.execute(
        "INSERT INTO users (telegramId, lang, created_at) "
        "VALUES (1001, 'ru', '2024-03-15 10:30:00')")
    conn.execute(
        "INSERT INTO users (telegramId, lang) VALUES (1002, 'en')")
    conn.execute(
        "INSERT INTO users (telegramId, lang, deleted_at) "
        "VALUES (2001, 'ru', '2026-01-01')")
    conn.execute(
        "INSERT INTO channels (id, itunes_id, name) VALUES (1, 1, 'Alpha')")
    conn.execute(
        "INSERT INTO channels (id, itunes_id, name) VALUES (2, 2, 'Beta')")
    conn.execute(
        "INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) "
        "VALUES (1001, 1, 1)")
    conn.execute(
        "INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) "
        "VALUES (1001, 2, 0)")
    conn.execute(
        "INSERT INTO user_tariff_cs "
        "(uid, tariff_id, balance, notify_count, time_left) "
        "VALUES (1, 3, 0, -1, 100)")
    conn.execute(
        "INSERT INTO tariffs "
        "(id, level, price, notify_count, compression, channel_control) "
        "VALUES (1, 1, 199, 10, 0, 0)")
    conn.commit()


def _prepare(path):
    db = SQLighter(path)
    try:
        _schema(db.connection)
        ensure_hot_path_indexes(db.connection, path + "-schema")
    finally:
        db.close()


def test_auth_roundtrip():
    token = auth.sign_session(7, "ops@yourcast.test", now=1_000_000)
    payload = auth.read_session(token, now=1_000_001)
    _assert_eq(payload["id"], 7, "session id")
    _assert_eq(payload["mail"], "ops@yourcast.test", "session mail")
    expired = auth.read_session(token, now=1_000_000 + auth.SESSION_TTL_SEC + 5)
    _assert_eq(expired, None, "expired session")
    tampered = token[:-2] + ("ab" if token[-2:] != "ab" else "cd")
    _assert_eq(auth.read_session(tampered, now=1_000_001), None, "bad sig")
    ok, upgraded = auth.verify_password("secret", hashlib.sha256(b"secret").hexdigest())
    _assert_eq(ok, True, "legacy sha256")
    _assert_eq(upgraded.startswith(auth.PBKDF2_PREFIX), True, "upgrade hash")
    ok2, again = auth.verify_password("secret", upgraded)
    _assert_eq(ok2, True, "pbkdf2 login")
    _assert_eq(again, None, "no rehash")
    bad, _ = auth.verify_password("nope", upgraded)
    _assert_eq(bad, False, "pbkdf2 reject")
    burned = []
    saved_burn = auth.burn_password_time
    auth.burn_password_time = lambda pw: burned.append(pw)
    try:
        bad_legacy, _ = auth.verify_password("nope", hashlib.sha256(b"secret").hexdigest())
        bad_broken, _ = auth.verify_password("nope", auth.PBKDF2_PREFIX + "malformed")
        _assert_eq((bad_legacy, bad_broken, len(burned)), (False, False, 2),
                   "legacy and malformed password checks burn PBKDF2 time on failure")
    finally:
        auth.burn_password_time = saved_burn


def test_login_rate_limit():
    auth._login_attempts.clear()
    ip = "10.0.0.9"
    for _ in range(auth.MAX_LOGIN_ATTEMPTS):
        _assert_eq(auth.login_allowed(ip, now=50), True, "under limit")
        auth.register_login_failure(ip, now=50)
    _assert_eq(auth.login_allowed(ip, now=50), False, "locked")
    _assert_eq(
        auth.login_allowed(ip, now=50 + auth.LOGIN_WINDOW_SEC + 1),
        True, "lock expired")


def test_queries_and_mailer(path):
    original = config.db_path
    config.db_path = path
    try:
        admin = queries.find_admin("ops@yourcast.test", "secret", database=path)
        _assert_eq(admin["mail"], "ops@yourcast.test", "admin login")
        _assert_eq(
            queries.find_admin("ops@yourcast.test", "nope", database=path),
            None, "bad password")
        stats = queries.stats(database=path)
        _assert_eq(stats["total"], 2, "live users")
        _assert_eq(stats["with_subs"], 1, "with subs")
        _assert_eq(stats["blocked"], 1, "blocked")
        listing = queries.list_users(database=path)
        first = listing["users"][0]
        _assert_eq(first["telegramId"], 1001, "paid user first")
        _assert_eq(
            first["created_at"], "2024-03-15 10:30:00", "known registration")
        by_tg = {u["telegramId"]: u for u in listing["users"]}
        _assert_eq(by_tg[1002]["created_at"], None, "unknown registration")
        names = sorted(s["name"] for s in first["subs"])
        _assert_eq(names, ["Alpha", "Beta"], "subs in one query")
        updated = queries.update_tariff(1, 1, 250, 20, 1, 1, database=path)
        _assert_eq(updated["price"], 250, "tariff price")

        sent = []

        def fake_send(tgid, message, parse_mode, attachments, attachment_type):
            sent.append(tgid)
            return True, None

        job = mail_jobs.enqueue(
            message="hello", to_creator_only=False,
            recipients_text="1001,1002,-100999",
            created_by="ops@yourcast.test", database=path)
        mailer.mailer_loop(
            database=path, send_fn=fake_send, stop_after=1)
        done = mail_jobs.get_job(job["id"], database=path)
        _assert_eq(done["status"], "done", "mail job finished")
        _assert_eq(done["sent"], 2, "two users sent")
        _assert_eq(done["skipped"], 1, "channel skipped")
        _assert_eq(config.creatorId in sent, True, "creator start/end ping")

        sent2 = []
        job2 = mail_jobs.enqueue(
            message="hello2", to_creator_only=False,
            recipients_text="1001,1002,1003",
            created_by="ops@yourcast.test", database=path)

        def fake_send_pause(tgid, message, parse_mode, attachments, attachment_type):
            sent2.append(tgid)
            if tgid == 1001:
                mail_jobs.request_cancel(job2["id"], database=path)
            return True, None

        mailer.mailer_loop(
            database=path, send_fn=fake_send_pause, stop_after=1)
        paused = mail_jobs.get_job(job2["id"], database=path)
        _assert_eq(paused["status"], "paused", "paused after stop")
        _assert_eq(paused["sent"], 1, "one real send before pause")
        _assert_eq(paused["can_resume"], True, "can resume")
        _assert_eq(paused["remaining"] > 0, True, "remaining after pause")
        resumed = mail_jobs.resume(job2["id"], database=path)
        _assert_eq(resumed["status"], "queued", "resume queues")
        mailer.mailer_loop(
            database=path, send_fn=fake_send_pause, stop_after=1)
        done2 = mail_jobs.get_job(job2["id"], database=path)
        _assert_eq(done2["status"], "done", "finished after resume")
        _assert_eq(done2["sent"], 3, "all three sent once")
        real = [x for x in sent2 if x in (1001, 1002, 1003)]
        _assert_eq(real, [1001, 1002, 1003], "no double send")

        job3 = mail_jobs.enqueue(
            message="stale", to_creator_only=True, database=path)
        conn = __import__("app.admin_web.dbutil", fromlist=["connect"]).connect(path)
        conn.execute(
            "UPDATE admin_mail_jobs SET status = 'running' WHERE id = ?",
            (job3["id"],))
        conn.commit()
        conn.close()
        mail_jobs.recover_interrupted(database=path)
        recovered = mail_jobs.get_job(job3["id"], database=path)
        _assert_eq(recovered["status"], "queued", "stale running requeued")
    finally:
        config.db_path = original


def test_http(path):
    original = config.db_path
    original_server = config.server
    config.db_path = path
    config.server = False
    mail_jobs._ready.clear()
    try:
        client = TestClient(app)
        denied = client.get("/api/stats")
        _assert_eq(denied.status_code, 401, "stats requires auth")
        bad = client.post(
            "/api/login", json={"mail": "ops@yourcast.test", "password": "x"})
        _assert_eq(bad.status_code, 401, "bad login")
        _assert_eq(
            bad.json()["detail"], "Неверная почта или пароль", "login error text")
        ok = client.post(
            "/api/login",
            json={"mail": "ops@yourcast.test", "password": "secret"})
        _assert_eq(ok.status_code, 200, "login ok")
        stats = client.get("/api/stats")
        _assert_eq(stats.status_code, 200, "authed stats")
        _assert_eq(stats.json()["total"], 2, "stats total")
        users = client.get("/api/users")
        _assert_eq(users.status_code, 200, "users list")
        _assert_eq(len(users.json()["users"][0]["subs"]), 2, "no N+1 payload")
        _assert_eq(
            users.json()["users"][0]["created_at"],
            "2024-03-15 10:30:00",
            "http registration date")
        job = client.post(
            "/api/mail",
            data={
                "message": "ping",
                "to_creator_only": "true",
                "parse_mode": "html",
            },
        )
        _assert_eq(job.status_code, 200, "enqueue mail")
        _assert_eq(job.json()["status"], "queued", "mail queued")
        listed = client.get("/api/mail")
        _assert_eq(listed.json()["jobs"][0]["id"], job.json()["id"], "mail list")
        stopped = client.post("/api/mail/%s/cancel" % job.json()["id"])
        _assert_eq(stopped.status_code, 200, "pause queued job")
        _assert_eq(stopped.json()["status"], "paused", "queued becomes paused")
        again = client.post("/api/mail/%s/resume" % job.json()["id"])
        _assert_eq(again.status_code, 200, "resume")
        _assert_eq(again.json()["status"], "queued", "back to queue")
    finally:
        config.db_path = original
        config.server = original_server


def test_mail_upload_http():
    """Only a complete set of files can become visible to the jobs worker."""
    with tempfile.TemporaryDirectory() as work, patch.object(config, "work_dir", work), \
            patch.object(config, "db_path", os.path.join(work, "test.db")), \
            patch.object(mail_jobs, "_ready", set()):
        _prepare(config.db_path)
        client = TestClient(app, raise_server_exceptions=False)
        client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"})
        uploads = Path(work, "tmp", "admin_mail")

        def submit(files):
            return client.post("/api/mail", data={"message": "fixture", "attachment_type": "image"},
                               files=[("attachments", (name, body, "image/jpeg")) for name, body in files])

        def nothing_published():
            _assert_eq(mail_jobs.list_jobs(), [], "failed upload left no job")
            _assert_eq(list(uploads.glob("*")), [], "failed upload left no files")

        result = client.post("/api/mail", data={"message": "x" * 1025, "attachment_type": "image"},
                             files=[("attachments", ("a.jpg", b"x", "image/jpeg"))])
        _assert_eq((result.status_code, "1025 of 1024" in result.text), (400, True), "a caption Telegram refuses")
        nothing_published()
        result = submit([("%d.jpg" % i, b"x") for i in range(9)])
        _assert_eq(result.status_code, 400, "too many attachments")
        nothing_published()
        result = submit([("ok.jpg", b"first"), ("large.jpg", b"x" * (15 * 1024 * 1024 + 1))])
        _assert_eq(result.status_code, 400, "oversize second attachment")
        nothing_published()

        fixtures = [("море.jpg", b"one"), ("небо.jpg", b"two"), ("небо.jpg", b"three")]
        with patch("app.admin_web.server.open", create=True, side_effect=OSError("test: disk full")):
            _assert_eq(submit(fixtures).status_code, 500, "attachment storage failed")
        nothing_published()
        # A failure preparing the return value must roll back the insert too.
        with patch.object(mail_jobs, "_present", side_effect=RuntimeError("test: db read failed")):
            _assert_eq(submit(fixtures).status_code, 500, "job creation failed")
        nothing_published()

        enqueue = mail_jobs.enqueue

        def publish(**kwargs):
            files = kwargs["attachments"]
            _assert_eq([(f["filename"], Path(f["path"]).read_bytes()) for f in files],
                       fixtures, "original names and distinct bytes before publication")
            return enqueue(**kwargs)

        with patch.object(mail_jobs, "enqueue", side_effect=publish):
            _assert_eq(submit(fixtures).status_code, 200, "valid upload")
        job = mail_jobs.claim_next()
        _assert_eq([(f["filename"], Path(f["path"]).read_bytes()) for f in job["attachments"]],
                   fixtures, "worker sees all attachments in order")
        _assert_eq(mail_jobs.claim_next(), None, "published once")


def test_mail_resolution_http():
    """Only an admin can settle the exact uncertain delivery. Resolving never sends."""
    with tempfile.TemporaryDirectory() as work, \
            patch.object(config, "db_path", os.path.join(work, "test.db")), \
            patch.object(mail_jobs, "_ready", set()):
        _prepare(config.db_path)
        client = TestClient(app)
        url = "/api/mail/1/resolve"
        body = {"decision": "retry", "token": "stale"}
        _assert_eq(client.post(url, json=body).status_code, 401, "resolution needs admin login")
        client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"})
        _assert_eq(client.post(url, json=body).status_code, 404, "no such job")
        job = mail_jobs.enqueue(message="fixture", recipients_text="1001,1002", to_creator_only=False)
        url = "/api/mail/%d" % job["id"]
        mail_jobs.claim_next()
        mail_jobs.set_recipients(job["id"], ["1001", "1002"])
        mail_jobs.begin_delivery(job["id"], "1001", 0)
        mail_jobs.recover_interrupted()
        pending = client.get(url).json()["uncertain_delivery"]
        _assert_eq(str(pending["tgid"]), "1001", "admin sees the pending recipient")
        _assert_eq(client.post(url + "/resolve", json=body).status_code, 409, "stale resolution")
        body["token"] = pending["token"]
        invalid = dict(body, decision="resume")
        _assert_eq(client.post(url + "/resolve", json=invalid).status_code, 422, "unknown choice")
        with patch.object(mail_jobs, "resolve_uncertain", wraps=mail_jobs.resolve_uncertain) as resolve:
            result = client.post(url + "/resolve", json=body)
            _assert_eq(resolve.call_args.kwargs["resolved_by"], "ops@yourcast.test", "named operator")
        _assert_eq(result.status_code, 200, "explicit retry decision")
        paused = result.json()
        _assert_eq((paused["status"], paused["cursor_index"], mail_jobs.claim_next()),
                   ("paused", 0, None), "retry is not resume")
        _assert_eq(client.post(url + "/resolve", json=body).status_code, 409, "already resolved")


def test_channel_plan_http(path):
    """Free Bronze for channels: on only with a channel listed; turning it off asks Telegram nothing
    (a channel the bot lost must not keep it on), turning it on checks every channel."""
    from app.service.plan import channels
    from db import plan_grants, runtime_kv
    saved = config.db_path, runtime_kv.db_path, plan_grants.db_path, channels.resolve
    config.db_path = runtime_kv.db_path = plan_grants.db_path = path
    asked = []

    def resolve(text, request=None):
        asked.append(text)
        return {'id': -1001, 'title': 'One', 'url': 'https://t.me/one', 'ref': text}

    def lost(text, request=None):
        asked.append(text)
        raise ValueError('%s: the bot is not an admin of this channel' % text)

    channels.resolve = resolve
    try:
        client = TestClient(app)
        client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"})
        on = client.post("/api/plan/channels", json={"enabled": True, "channels": ["@one"]}).json()
        _assert_eq((on["enabled"], [c["ref"] for c in on["channels"]]), (True, ["@one"]), "on with a channel")
        _assert_eq(on["grace_hours"], channels.GRACE_HOURS, "the admin knows the grace")
        empty = client.post("/api/plan/channels", json={"enabled": True, "channels": []}).json()
        _assert_eq((empty["enabled"], empty["channels"]), (False, []), "no channel left: off")
        client.post("/api/plan/channels", json={"enabled": True, "channels": ["@one"]})
        channels.resolve, asked[:] = lost, []
        off = client.post("/api/plan/channels", json={"enabled": False, "channels": ["@one"]})
        _assert_eq((off.status_code, off.json()["enabled"], len(off.json()["channels"]), asked),
                   (200, False, 1, []), "off with the list as it is: Telegram not asked, the list kept")
        again = client.post("/api/plan/channels", json={"enabled": True, "channels": ["@one"]})
        _assert_eq((again.status_code, channels.settings(path)["enabled"]), (400, False),
                   "on again with a channel the bot lost: refused, still off")
        token = "123456789:AAH" + "x" * 32
        channels.resolve = lambda text, request=None: (_ for _ in ()).throw(
            ValueError("%s: ConnectionError /bot%s/getChat" % (text, token)))
        leak = client.post("/api/plan/channels", json={"enabled": True, "channels": ["@one"]})
        _assert_eq((leak.status_code, token in leak.text), (400, False), "an error names no token")
        many = client.post("/api/plan/channels", json={"enabled": True, "channels": ["@c%d" % i for i in range(21)]})
        _assert_eq(many.status_code, 422, "at most 20 channels")
        for bad in ({"price": 0}, {"price": 10 ** 9}, {"notify_count": -2}, {"compression": 2}):
            body = dict({"id": 1, "level": 1, "price": 100, "notify_count": 60}, **bad)
            _assert_eq(client.post("/api/tariffs", json=body).status_code, 422, "tariff refused: %r" % bad)
    finally:
        config.db_path, runtime_kv.db_path, plan_grants.db_path, channels.resolve = saved


def test_diag_http(path):
    """/api/diag/*: its own read-only token, never the admin cookie."""
    original = config.db_path
    original_token = getattr(config, "diag_token", None)
    token = "d" * 40
    config.db_path = path
    auth._login_attempts.clear()
    db = SQLighter(path)
    try:  # cursor columns the prod schema has and this fixture skipped
        for table in ("user_channel_cs", "channels"):
            for column in ("last_guid", "last_date"):
                db.connection.execute(
                    "ALTER TABLE %s ADD COLUMN %s TEXT" % (table, column))
        db.connection.commit()
    finally:
        db.close()
    try:
        client = TestClient(app)
        config.diag_token = None
        _assert_eq(client.get("/api/diag/ping").status_code, 404, "diag off without a token")
        config.diag_token = "short"
        _assert_eq(
            client.get("/api/diag/ping", headers={"Authorization": "Bearer short"}).status_code,
            404, "diag off with a short token")
        config.diag_token = token
        _assert_eq(client.get("/api/diag/ping").status_code, 401, "no header")
        _assert_eq(
            client.get("/api/diag/ping", headers={"Authorization": "Bearer " + "x" * 40}).status_code,
            401, "wrong token")
        client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"})
        _assert_eq(client.get("/api/diag/audit").status_code, 401,
                   "admin session does not open diag")
        bearer = {"Authorization": "Bearer " + token}
        _assert_eq(TestClient(app).get("/api/stats", headers=bearer).status_code, 401,
                   "diag token does not open admin endpoints")
        ping = client.get("/api/diag/ping", headers=bearer)
        _assert_eq((ping.status_code, ping.text), (200, "ok\n"), "ping")
        audit = client.get("/api/diag/audit", headers=bearer)
        _assert_eq(audit.status_code, 200, "audit")
        _assert_eq("== Paying users" in audit.text, True, "audit is the report text")
        missed = client.get("/api/diag/missed", params={"tg": 1001, "hour": "2026-09-30 08"},
                            headers=bearer)
        _assert_eq(missed.status_code, 200, "missed report")
        _assert_eq("== Verdict for 2026-09-30 08:00:00" in missed.text, True, "hour honoured")
        _assert_eq(
            client.get("/api/diag/missed", params={"tg": 1001, "hour": "yesterday"},
                       headers=bearer).status_code, 400, "bad hour")
        _assert_eq(client.post("/api/diag/audit", headers=bearer).status_code, 405,
                   "diag is GET only")
        refetches = client.get("/api/diag/refetches", params={"hours": 6}, headers=bearer)
        _assert_eq(refetches.status_code, 200, "refetches summary")
        _assert_eq("== Full refetches after 304" in refetches.text, True, "refetches text")
        _assert_eq(client.get("/api/diag/refetches", params={"hours": 500},
                              headers=bearer).status_code, 400, "hours bounded")
        _assert_eq(client.get("/api/diag/refetches").status_code, 401, "refetches needs the token")
        _assert_eq(client.get("/api/diag/feed", params={"channel": 21}).status_code, 401,
                   "feed probe needs the token")
        errors = client.get("/api/diag/errors", params={"hours": 6}, headers=bearer)
        _assert_eq(errors.status_code, 200, "errors summary")
        _assert_eq("== ERR / WARN in role logs" in errors.text, True, "errors text")
        _assert_eq(client.get("/api/diag/errors", params={"q": "ab"},
                              headers=bearer).status_code, 400, "errors: q too short")
        _assert_eq(client.get("/api/diag/errors", params={"hours": 100},
                              headers=bearer).status_code, 400, "errors: hours bounded by the logs")
        _assert_eq(client.get("/api/diag/errors").status_code, 401, "errors needs the token")
        digest = client.get("/api/diag/digest", params={"hours": 6}, headers=bearer)
        _assert_eq(digest.status_code, 200, "digest stats")
        _assert_eq("== Nosub digests, last 6h" in digest.text, True, "digest stats text")
        _assert_eq(client.get("/api/diag/digest", params={"hours": 0},
                              headers=bearer).status_code, 400, "digest hours bounded")
        _assert_eq(client.get("/api/diag/feed", params={"channel": "x"},
                              headers=bearer).status_code, 422, "channel must be an id")
        pools = client.get("/api/diag/outbox", params={"hours": 6}, headers=bearer)
        _assert_eq(pools.status_code, 200, "outbox stats")
        _assert_eq("== send_outbox rows created in the last 6h" in pools.text, True,
                   "outbox stats text")
        _assert_eq(client.get("/api/diag/outbox").status_code, 401, "outbox needs the token")
        _assert_eq(client.get("/api/diag/outbox", params={"hours": 500},
                              headers=bearer).status_code, 400, "outbox hours bounded")
    finally:
        config.db_path = original
        config.diag_token = original_token
        auth._login_attempts.clear()


class _FakeResponse:
    def __init__(self, url, content):
        self.status_code = 200
        self.url = url
        self.headers = {"Content-Type": "application/rss+xml"}
        self.content = content
        self.history = []


def test_feed_probe():
    """GET /api/diag/feed explains an empty parse: a comment before <channel>."""
    from app.admin_web import diag
    import sqlite3
    path = os.path.join(tempfile.mkdtemp(prefix="yourcast_probe_"), "p.db")
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE channels (id INTEGER PRIMARY KEY, itunes_id INTEGER, name TEXT,
            rss_link TEXT, last_guid TEXT, last_date TEXT);
        CREATE TABLE user_channel_cs (id INTEGER PRIMARY KEY, user_telegram_id INTEGER,
            channel_id INTEGER, notify INTEGER);
        INSERT INTO channels VALUES (21, 160904630, 'TED Talks Daily',
            'http://old.example/ted', '__', '2026-09-29T15:00:00+0000');
        INSERT INTO channels VALUES (22, NULL, 'Fine', 'http://fine.example/rss', 'g_d_t', 'x');
        INSERT INTO user_channel_cs VALUES (1, 42, 21, 1);
        INSERT INTO user_channel_cs VALUES (2, 43, 21, 1);
    """)
    conn.commit()
    conn.close()
    feed = (b"<?xml version='1.0'?><rss version='2.0'><!-- generated by host -->"
            b"<channel><title>TED Talks Daily</title><item><title>Ep</title>"
            b"<guid>g1</guid><pubDate>Tue, 29 Sep 2026 15:00:00 GMT</pubDate>"
            b"<enclosure url='https://cdn.example/1.mp3'/></item></channel></rss>")
    urls = []

    def get(url):
        urls.append(url)
        return _FakeResponse(url, feed)

    conn = diag.connect_ro(path)
    try:
        text = diag.as_text(diag.feed_probe, conn, 21, get=get,
                            itunes=lambda _id: "https://new.example/ted")
    finally:
        conn.close()
    _assert_eq("[0] comment 'generated by host'" in text, True, "shows the comment first")
    _assert_eq("before the fix, the updater took [0] as the channel: comment" in text,
               True, "shows what the old parser picked")
    _assert_eq("the updater now takes (feed_xml.channel_element): element channel, items 1"
               in text, True, "shows what the parser picks now")
    _assert_eq("real <channel> at [1]: tag channel, title 'TED Talks Daily', items 1" in text,
               True, "shows the real channel and its items")
    _assert_eq(urls, ["http://old.example/ted", "https://new.example/ted"],
               "fetches rss_link and the differing iTunes feedUrl")
    _assert_eq("#21 TED Talks Daily: 2 listeners" in text, True, "counts empty-id channels")
    _assert_eq("#22" in text.split("latest id is empty")[1], False, "healthy channel not counted")


def test_payment_scripts_no_debug_side_effects():
    root = _ROOT
    crypto = open(
        os.path.join(root, "scripts/payment/cryptoBot.py"), encoding="utf-8"
    ).read()
    robo = open(
        os.path.join(root, "scripts/payment/subscription_income.py"),
        encoding="utf-8",
    ).read()
    _assert_eq(
        "notify = 0 where id = 1" in crypto.lower(),
        False,
        "cryptoBot must not flip notify on webhook error")
    _assert_eq(
        "'Key: ' + payment_p2" in robo,
        False,
        "robokassa must not telegram the merchant key")


class _Done:
    def __init__(self, stdout):
        self.stdout = stdout


def test_payment_webhooks():
    """The payment webhooks are Python at the paths the PHP listeners had (PHP 7.4 is open
    to PHP2Shell): the same script gets the same input, the answer is the listener's. A request
    costs a process only when it can be a payment: signed, of a sane size, a slot free."""
    import base64
    import hashlib
    import hmac as _hmac
    import json as _json
    from app.admin_web import webhooks
    calls, out = [], [b"OK\n"]

    def runner(args, **kwargs):
        calls.append((args, kwargs))
        return _Done(out[0])

    def lines(call):
        return [base64.b64decode(part) for part in call[1]['input'].decode('ascii').split('\n') if part]

    key = "1234:test-cryptobot-key"
    body = _json.dumps({"update_type": "invoice_paid",
                        "payload": {"invoice_id": 7, "payload": _json.dumps({"tgid": 1, "amount": 500})}}).encode()
    signature = _hmac.new(hashlib.sha256(key.encode()).digest(), body, hashlib.sha256).hexdigest()

    saved = webhooks.subprocess.run, config.crypto_bot_api_key
    webhooks.subprocess.run, config.crypto_bot_api_key = runner, key
    try:
        client = TestClient(app)
        response = client.post(webhooks.CRYPTOBOT_PATH, content=body,
                               headers={"Crypto-Pay-Api-Signature": signature})
        _assert_eq((response.status_code, response.text), (200, "OK"),
                   "CryptoBot: no Origin, no admin session, the script's OK is OK")
        args = calls[-1][0]
        _assert_eq(args[1].endswith("scripts/payment/cryptoBot.py") and args[2:] == [config.BASE_DIR], True,
                   "the CryptoBot script from the bot's folder, nothing else in argv")
        _assert_eq((lines(calls[-1])[0], _json.loads(lines(calls[-1])[1])),
                   (body, {"Crypto-Pay-Api-Signature": signature}),
                   "the raw body and the signature header, base64, on stdin")
        out[0] = b"bad\n"
        _assert_eq(client.post(webhooks.CRYPTOBOT_PATH, content=body,
                               headers={"Crypto-Pay-Api-Signature": signature}).status_code, 400,
                   "anything but OK from the script is 400")

        before = len(calls)
        _assert_eq(client.post(webhooks.CRYPTOBOT_PATH, content=b"x").status_code, 400,
                   "no signature: 400")
        _assert_eq(client.post(webhooks.CRYPTOBOT_PATH, content=body,
                               headers={"Crypto-Pay-Api-Signature": "0" * 64}).status_code, 400,
                   "a wrong signature: 400")
        _assert_eq(client.post(webhooks.CRYPTOBOT_PATH, content=b"{" + b" " * webhooks.MAX_BODY + b"}",
                               headers={"Crypto-Pay-Api-Signature": signature}).status_code, 413,
                   "a body past the limit: 413, not read further")
        _assert_eq(len(calls), before, "and none of them starts the script")

        taken = [webhooks._slots.acquire(blocking=False) for _ in range(webhooks.SCRIPT_SLOTS)]
        try:
            _assert_eq(all(taken), True, "the slots")
            _assert_eq(client.post(webhooks.CRYPTOBOT_PATH, content=body,
                                   headers={"Crypto-Pay-Api-Signature": signature}).status_code, 503,
                       "every slot running: 503, CryptoBot retries")
        finally:
            for _ in taken:
                webhooks._slots.release()
        _assert_eq(len(calls), before, "no process past the slots")

        out[0] = b"OK42\n"
        response = client.get(webhooks.ROBOKASSA_PATH + "?OutSum=5.0&InvId=42&SignatureValue=S",
                              headers={"X-Real-IP": webhooks.ROBOKASSA_IPS[0]})
        _assert_eq((response.status_code, response.text), (200, "OK42\n"),
                   "Robokassa from its address: the script's answer as it is")
        args = calls[-1][0]
        _assert_eq((args[1].endswith("scripts/payment/subscription_income.py"), args[2:]),
                   (True, ['-', config.BASE_DIR]), "the Robokassa script, params on stdin, then the bot's folder")
        _assert_eq(_json.loads(lines(calls[-1])[0]), {"OutSum": "5.0", "InvId": "42", "SignatureValue": "S"},
                   "the query parameters as a JSON object")
        before = len(calls)
        response = client.get(webhooks.ROBOKASSA_PATH + "?InvId=1", headers={"X-Real-IP": "203.0.113.9"})
        _assert_eq((response.status_code, len(calls)), (403, before),
                   "Robokassa from another address: 403, the script never runs")
        _assert_eq(client.get(webhooks.CRYPTOBOT_PATH).status_code, 405, "CryptoBot posts only")
    finally:
        webhooks.subprocess.run, config.crypto_bot_api_key = saved


def test_nginx_php_snippet():
    """CD swaps the site's php-fpm location for the snippet: no request reaches PHP 7.4."""
    sys.path.insert(0, os.path.join(_ROOT, "deploy"))
    import ensure_nginx_php
    site = ("server {\n    root /home/yourcast/server;\n    location ~ \\.php$ {\n"
            "        include snippets/fastcgi-php.conf;\n"
            "        fastcgi_pass unix:/run/php/php7.4-fpm.sock;\n    }\n}\n") * 2
    path = os.path.join(tempfile.mkdtemp(prefix="yourcast_nginx_"), "yourcast")
    open(path, "w").write(site)
    _assert_eq(ensure_nginx_php.ensure(path), True, "the php-fpm locations are replaced")
    text = open(path).read()
    _assert_eq((text.count(ensure_nginx_php.MARKER), "fastcgi_pass" in text), (2, False),
               "both server blocks include the snippet, none passes to php-fpm")
    _assert_eq(ensure_nginx_php.ensure(path), False, "a second run changes nothing")
    snippet = open(os.path.join(_ROOT, "deploy", "nginx-yourcast-php.conf")).read()
    _assert_eq(("fastcgi_pass" in snippet, "location ~ \\.php$ { return 404; }" in snippet,
                "location ~ /\\. { deny all; }" in snippet),
               (False, True, True), "the snippet sends nothing to PHP, hides .git, 404s other .php")
    from app.admin_web import webhooks
    for path_ in (webhooks.CRYPTOBOT_PATH, webhooks.ROBOKASSA_PATH):
        _assert_eq("location = %s {" % path_ in snippet, True, "nginx proxies %s to the admin" % path_)
    for ip in webhooks.ROBOKASSA_IPS:
        _assert_eq("allow %s;" % ip in snippet, True, "nginx lets Robokassa's %s in" % ip)


def test_session_security(path):
    """The cookie's key is not the bot's token; logout ends every cookie of its admin; a removed
    admin's cookie opens nothing; a session in use is renewed; a crafted cookie is a 401."""
    from app.admin_web import server
    original = config.db_path, config.server, config.admin_session_secret, config.token
    config.db_path, config.server, config.admin_session_secret = path, False, ""
    auth._stored_secret.clear()
    auth._login_attempts.clear()
    try:
        token = auth.sign_session(1, "ops@yourcast.test")
        config.token = "another:bot-token"
        _assert_eq(auth.read_session(token) is not None, True, "the cookie does not depend on the bot's token")
        old_key = hashlib.sha256(("yc-admin|" + "another:bot-token").encode()).digest()
        import hmac as _hmac
        import json as _json
        body = _json.dumps({"id": 1, "mail": "ops@yourcast.test", "exp": int(time.time()) + 3600,
                            "v": auth.session_version(1)}, separators=(",", ":")).encode()
        forged = body.hex() + "." + _hmac.new(old_key, body, hashlib.sha256).hexdigest()
        _assert_eq(auth.read_session(forged), None, "a cookie signed with the token's key is refused")
        _assert_eq(auth.read_session(body.hex() + ".é" + "0" * 63), None,
                   "a signature with non-ASCII is refused, not a 500")

        client = TestClient(app)
        _assert_eq(client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"}).status_code,
                   200, "login")
        stolen = client.cookies.get(auth.COOKIE_NAME)
        _assert_eq(client.get("/api/me").status_code, 200, "the session works")
        _assert_eq(client.post("/api/logout").status_code, 200, "logout")
        thief = TestClient(app)
        thief.cookies.set(auth.COOKIE_NAME, stolen)
        _assert_eq(thief.get("/api/me").status_code, 401, "a copy of a logged-out cookie opens nothing")

        client = TestClient(app)
        client.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"})
        aged = auth.sign_session(1, "ops@yourcast.test", now=time.time() - auth.SESSION_TTL_SEC * 0.75)
        client.cookies.set(auth.COOKIE_NAME, aged)
        renewed = client.get("/api/me")
        _assert_eq((renewed.status_code, auth.COOKIE_NAME in renewed.headers.get("set-cookie", "")), (200, True),
                   "a session past half its day is renewed")
        conn = SQLighter(path).connection
        conn.execute("UPDATE admins SET id = 99 WHERE id = 1")
        conn.commit()
        _assert_eq(client.get("/api/me").status_code, 401, "a removed admin's cookie opens nothing")
        conn.execute("UPDATE admins SET id = 1 WHERE id = 99")
        conn.commit()

        class Peer:
            def __init__(self, host, real):
                self.client = type("C", (), {"host": host})()
                self.headers = {"x-real-ip": real}
        _assert_eq(server._client_ip(Peer("203.0.113.5", "10.0.0.1")), "203.0.113.5",
                   "X-Real-IP from anyone but nginx is not believed")
        _assert_eq(server._client_ip(Peer("127.0.0.1", "198.51.100.7")), "198.51.100.7",
                   "from nginx it is the client's address")

        for i in range(server.MAX_ACCOUNT_ATTEMPTS):
            spread = TestClient(app, headers={"X-Real-IP": "192.0.2.%d" % i, "Origin": "http://testserver"})
            spread.post("/api/login", json={"mail": "ops@yourcast.test", "password": "guess%d" % i})
        late = TestClient(app, headers={"X-Real-IP": "192.0.2.250", "Origin": "http://testserver"})
        _assert_eq(late.post("/api/login", json={"mail": "ops@yourcast.test", "password": "secret"}).status_code,
                   429, "guesses spread over addresses stop at the account's limit")
    finally:
        config.db_path, config.server, config.admin_session_secret, config.token = original
        auth._stored_secret.clear()
        auth._login_attempts.clear()


def test_origin_and_headers(path):
    """A POST to /api comes from the admin's own page: scheme, host and port alike; through nginx
    a POST without Origin is refused. /api answers are never cached; the SPA has a CSP."""
    original = config.db_path
    config.db_path = path
    auth._login_attempts.clear()
    login = {"mail": "ops@yourcast.test", "password": "secret"}
    try:
        def post(headers):
            return TestClient(app, headers=headers).post("/api/login", json=login).status_code
        _assert_eq(post({"Origin": "http://testserver"}), 200, "the page's own origin")
        _assert_eq(post({"Origin": "https://testserver"}), 403, "another scheme is another origin")
        _assert_eq(post({"Origin": "http://testserver:8443"}), 403, "so is another port")
        _assert_eq(post({"Origin": "http://evil.test"}), 403, "and another host")
        _assert_eq(post({"Referer": "http://testserver/app/login"}), 200, "a Referer of the page, without Origin")
        _assert_eq(post({"X-Real-IP": "198.51.100.7"}), 403, "through nginx, no Origin: refused")
        _assert_eq(post({"X-Real-IP": "198.51.100.7", "X-Forwarded-Proto": "https",
                         "Origin": "https://testserver"}), 200, "behind nginx's TLS the page is https")
        _assert_eq(post({}), 200, "a script on the server, not through nginx: as before")
        client = TestClient(app)
        _assert_eq(client.get("/api/health").headers.get("cache-control"), "no-store", "/api is never cached")
        spa = client.get("/app/login")
        if spa.status_code == 200:
            _assert_eq("script-src 'self'" in spa.headers.get("content-security-policy", ""), True,
                       "the SPA runs only its own scripts")
            _assert_eq(spa.headers.get("cache-control"), "no-store", "its page is not cached")
        _assert_eq(TestClient(app, raise_server_exceptions=False).get("/app/a%00b").status_code != 500, True,
                   "a NUL in the path is no server error (503 where the SPA is not built)")
    finally:
        config.db_path = original
        auth._login_attempts.clear()


def main():
    from app.admin_web import server
    server.TRUSTED_PROXIES.add("testclient")  # the test client stands for nginx
    tmpdir = tempfile.mkdtemp(prefix="yourcast_admin_web_")
    config.db_path = os.path.join(tmpdir, "auth.db")  # sessions keep their key and versions in the database
    auth._stored_secret.clear()
    test_auth_roundtrip()
    test_login_rate_limit()
    test_payment_scripts_no_debug_side_effects()
    test_payment_webhooks()
    test_nginx_php_snippet()
    test_feed_probe()
    path = os.path.join(tmpdir, "admin.db")
    _prepare(path)
    test_session_security(path)
    test_origin_and_headers(path)
    test_queries_and_mailer(path)
    test_http(path)
    test_mail_upload_http()
    test_mail_resolution_http()
    test_channel_plan_http(path)
    test_diag_http(path)
    print("all admin_web checks passed")


if __name__ == "__main__":
    main()
