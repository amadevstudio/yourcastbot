# -*- coding: utf-8 -*-
"""Broadcast jobs in sqlite. Claimed by the jobs-role mailer, not send workers."""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import config
from app.admin_web import mail_variants
from app.admin_web.dbutil import connect, row_to_dict
from db.user_status import mark_user_deleted
from lib.telegram.general.delivery_errors import DeliveryReason
from lib.tools.logger import logger

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_CANCEL_REQUESTED = "cancel_requested"
STATUS_PAUSED = "paused"
STATUS_UNCERTAIN = "uncertain"

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS admin_mail_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    created_by TEXT,
    status TEXT NOT NULL,
    message TEXT NOT NULL,
    parse_mode TEXT NOT NULL DEFAULT '',
    attachment_type TEXT NOT NULL DEFAULT '',
    attachments_json TEXT NOT NULL DEFAULT '[]',
    to_creator_only INTEGER NOT NULL DEFAULT 1,
    recipients_text TEXT NOT NULL DEFAULT '',
    language TEXT,
    total INTEGER NOT NULL DEFAULT 0,
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    started_at TEXT,
    finished_at TEXT
)
"""

EVENTS_SQL = """
CREATE TABLE IF NOT EXISTS admin_mail_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    tgid TEXT NOT NULL,
    result TEXT NOT NULL,
    error TEXT,
    reason_code TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""

RESOLUTIONS_SQL = """
CREATE TABLE IF NOT EXISTS admin_mail_resolutions (
    token TEXT PRIMARY KEY NOT NULL,
    job_id INTEGER NOT NULL,
    cursor_index INTEGER NOT NULL,
    tgid TEXT NOT NULL,
    decision TEXT NOT NULL,
    resolved_by TEXT NOT NULL,
    resolved_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""

_lock = threading.Lock()
_ready = set()


def ensure_table(database: Optional[str] = None) -> None:
    key = database or ""
    if key in _ready:
        return
    with _lock:
        if key in _ready:
            return
        conn = connect(database)
        try:
            # Serialize the schema read and ALTER across API and worker processes.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(CREATE_SQL)
            conn.execute(EVENTS_SQL)
            conn.execute(RESOLUTIONS_SQL)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS admin_mail_events_job "
                "ON admin_mail_events(job_id)")
            _migrate_columns(conn)
            conn.commit()
            _ready.add(key)
        finally:
            conn.close()


def _migrate_columns(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(admin_mail_jobs)")}
    if "cursor_index" not in cols:
        conn.execute(
            "ALTER TABLE admin_mail_jobs "
            "ADD COLUMN cursor_index INTEGER NOT NULL DEFAULT 0")
    if "recipients_json" not in cols:
        conn.execute(
            "ALTER TABLE admin_mail_jobs "
            "ADD COLUMN recipients_json TEXT NOT NULL DEFAULT '[]'")
    if "variants_json" not in cols:  # app/admin_web/mail_variants.py
        conn.execute("ALTER TABLE admin_mail_jobs ADD COLUMN variants_json TEXT NOT NULL DEFAULT '{}'")
    if "pending_delivery" not in cols:
        conn.execute("ALTER TABLE admin_mail_jobs ADD COLUMN pending_delivery TEXT")
    if "reason_code" not in {row[1] for row in conn.execute("PRAGMA table_info(admin_mail_events)")}:
        conn.execute("ALTER TABLE admin_mail_events ADD COLUMN reason_code TEXT")


TEXT_LIMIT = 4096  # a message's text, as Telegram counts it: UTF-16 units after the markup
CAPTION_LIMIT = 1024  # the caption of the first photo or audio
_HTML_TAG = re.compile(r"<[^>]*>")
_MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def shown_length(message: str, parse_mode: str = "") -> int:
    """The length Telegram checks: the text the chat shows, not the markup around it."""
    text = message or ""
    if parse_mode in ("html", "HTML"):
        text = html.unescape(_HTML_TAG.sub("", text))
    elif parse_mode in ("mrkd", "markdown", "Markdown"):
        text = re.sub(r"[*_`]", "", _MARKDOWN_LINK.sub(r"\1", text))
    return len(text.encode("utf-16-le")) // 2


def too_long(message: str, parse_mode: str = "", with_files: bool = False) -> Optional[str]:
    """Why Telegram would refuse the message to every recipient, or None."""
    limit = CAPTION_LIMIT if with_files else TEXT_LIMIT
    length = shown_length(message, parse_mode)
    if length > limit:
        return "message too long: %s of %s characters%s" % (length, limit, " (a caption)" if with_files else "")
    return None


def enqueue(
        message: str,
        parse_mode: str = "",
        attachment_type: str = "",
        attachments: Optional[list] = None,
        to_creator_only: bool = True,
        recipients_text: str = "",
        language: Optional[str] = None,
        created_by: Optional[str] = None,
        database: Optional[str] = None,
        variants: Optional[dict] = None) -> dict[str, Any]:
    ensure_table(database)
    conn = connect(database)
    try:
        cur = conn.execute(
            "INSERT INTO admin_mail_jobs ("
            "status, message, parse_mode, attachment_type, attachments_json, "
            "to_creator_only, recipients_text, language, created_by, variants_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                STATUS_QUEUED,
                message,
                parse_mode or "",
                attachment_type or "",
                json.dumps(attachments or []),
                1 if to_creator_only else 0,
                recipients_text or "",
                language or None,
                created_by,
                json.dumps(variants or {}, ensure_ascii=False),
            ),
        )
        # Prepare the response before publishing. The caller still owns (and
        # removes) staged files if creating or reading the job fails.
        job = _present(conn.execute(
            "SELECT * FROM admin_mail_jobs WHERE id = ?", (cur.lastrowid,)
        ).fetchone())
        conn.commit()
        return job
    finally:
        conn.close()


def set_recipients(job_id: int, recipients: list, database: Optional[str] = None) -> None:
    ensure_table(database)
    items = [str(x) for x in (recipients or [])]
    conn = connect(database)
    try:
        conn.execute(
            "UPDATE admin_mail_jobs SET recipients_json = ?, total = ? WHERE id = ?",
            (json.dumps(items), len(items), int(job_id)),
        )
        conn.commit()
    finally:
        conn.close()


def get_job(
        job_id: int,
        database: Optional[str] = None,
        with_events: bool = True) -> Optional[dict[str, Any]]:
    ensure_table(database)
    conn = connect(database)
    try:
        row = conn.execute(
            "SELECT * FROM admin_mail_jobs WHERE id = ?", (int(job_id),)
        ).fetchone()
        events = recent_errors(job_id, conn=conn) if with_events and row else []
        return _present(row, events=events)
    finally:
        conn.close()


def list_jobs(limit: int = 20, database: Optional[str] = None) -> list[dict[str, Any]]:
    ensure_table(database)
    conn = connect(database)
    try:
        rows = conn.execute(
            "SELECT * FROM admin_mail_jobs WHERE status IN (?, ?, ?) OR id IN "
            "(SELECT id FROM admin_mail_jobs ORDER BY id DESC LIMIT ?) ORDER BY id DESC",
            (STATUS_UNCERTAIN, STATUS_PAUSED, STATUS_CANCELLED, int(limit)),
        ).fetchall()
        return [_present(row) for row in rows]
    finally:
        conn.close()


def recent_errors(job_id: int, limit: int = 8, conn=None, database: Optional[str] = None) -> list:
    own = conn is None
    if own:
        ensure_table(database)
        conn = connect(database)
    try:
        rows = conn.execute(
            "SELECT tgid, error, reason_code, created_at FROM admin_mail_events "
            "WHERE job_id = ? AND result = 'failed' ORDER BY id DESC LIMIT ?",
            (int(job_id), int(limit)),
        ).fetchall()
        return [row_to_dict(row) for row in rows]
    finally:
        if own:
            conn.close()


def begin_delivery(job_id: int, tgid, cursor_index: int, database=None) -> Optional[str]:
    """Make an intent durable *before* Telegram. No open SQLite transaction during the RPC."""
    ensure_table(database)
    pending = json.dumps({
        "token": uuid.uuid4().hex, "tgid": str(tgid), "cursor_index": int(cursor_index),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    conn = connect(database)
    try:
        # The default (NORMAL in WAL mode) can lose the last commit on power loss.
        conn.execute("PRAGMA synchronous=FULL")
        with conn:
            updated = conn.execute(
                "UPDATE admin_mail_jobs SET pending_delivery = ? WHERE id = ? "
                "AND cursor_index = ? AND status = ? AND pending_delivery IS NULL",
                (pending, job_id, cursor_index, STATUS_RUNNING))
            if updated.rowcount != 1:
                return None  # stop requested or the caller no longer owns this position
        return pending
    finally:
        conn.close()


def _record(conn, job_id, tgid, result, cursor_index, pending, error=None, reason_code=None,
            *, resolving=False):
    """Advance exactly the slot this sender owns, in the same transaction as its event."""
    counter = {"sent": "sent", "failed": "failed", "skipped": "skipped"}[result]
    updated = conn.execute(
        f"UPDATE admin_mail_jobs SET {counter} = {counter} + 1, pending_delivery = NULL, "
        "cursor_index = ?, last_error = COALESCE(?, last_error) "
        "WHERE id = ? AND cursor_index = ? AND pending_delivery IS ? "
        "AND (pending_delivery IS NULL OR status IN (?, ?))",
        (cursor_index, error, job_id, cursor_index - 1, pending,
         STATUS_UNCERTAIN if resolving else STATUS_RUNNING,
         STATUS_UNCERTAIN if resolving else STATUS_CANCEL_REQUESTED))
    if updated.rowcount != 1:
        raise RuntimeError("Stale admin mail outcome")
    conn.execute(
        "INSERT INTO admin_mail_events (job_id, tgid, result, error, reason_code) VALUES (?, ?, ?, ?, ?)",
        (job_id, str(tgid), result, error, reason_code))


def record_outcome(
        job_id: int, tgid, result: str, *, cursor_index: int, pending_delivery: Optional[str] = None,
        error: Optional[str] = None, reason_code: Optional[DeliveryReason] = None,
        unavailable_user_id: Optional[int] = None, database: Optional[str] = None) -> None:
    """Commit this recipient's event and cursor together; never spans a Telegram call."""
    ensure_table(database)
    conn = connect(database)
    try:
        with conn:
            _record(conn, job_id, tgid, result, cursor_index, pending_delivery, error, reason_code)
            if unavailable_user_id is not None:
                try:
                    mark_user_deleted(conn, unavailable_user_id)
                except sqlite3.OperationalError as error:
                    # An unexpectedly old users schema must not strand the broadcast.
                    if "no such column: deleted_at" not in str(error):
                        raise
                    logger.err("admin mail mark user unavailable:", error)
    finally:
        conn.close()


def resolve_uncertain(job_id: int, token: str, decision: str, resolved_by: str, database=None):
    """Admin reconciliation only. Never enqueue: retry needs a separate explicit resume."""
    if decision not in ("sent", "failed", "retry") or not resolved_by:
        raise ValueError("Invalid resolution")
    ensure_table(database)
    conn = connect(database)
    try:
        conn.execute("PRAGMA synchronous=FULL")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM admin_mail_jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None
            raw = row["pending_delivery"]
            pending = json.loads(raw) if raw else {}
            cursor = row["cursor_index"]
            if (row["status"] != STATUS_UNCERTAIN or not token or pending.get("token") != token
                    or pending.get("cursor_index") != cursor):
                raise ValueError("No matching pending delivery")
            tgid = pending["tgid"]
            conn.execute(
                "INSERT INTO admin_mail_resolutions (job_id, cursor_index, tgid, token, decision, resolved_by) "
                "VALUES (?, ?, ?, ?, ?, ?)", (job_id, cursor, tgid, token, decision, resolved_by))
            if decision != "retry":
                cursor += 1
                _record(conn, job_id, tgid, decision, cursor, raw,
                        "Manually confirmed undelivered" if decision == "failed" else None,
                        DeliveryReason.UNKNOWN if decision == "failed" else None, resolving=True)
            state = STATUS_DONE if cursor >= row["total"] else STATUS_PAUSED
            conn.execute(
                "UPDATE admin_mail_jobs SET status = ?, pending_delivery = NULL, finished_at = datetime('now'), "
                "last_error = ? WHERE id = ?", (state, "Manual resolution: " + decision, job_id))
        return get_job(job_id, database=database)
    finally:
        conn.close()


def claim_next(database: Optional[str] = None) -> Optional[dict[str, Any]]:
    ensure_table(database)
    conn = connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM admin_mail_jobs WHERE status = ? AND pending_delivery IS NULL ORDER BY id ASC LIMIT 1",
            (STATUS_QUEUED,),
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        conn.execute(
            "UPDATE admin_mail_jobs SET status = ?, started_at = datetime('now'), "
            "finished_at = NULL WHERE id = ? AND status = ?",
            (STATUS_RUNNING, row["id"], STATUS_QUEUED),
        )
        conn.execute("COMMIT")
        return get_job(int(row["id"]), database=database)
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def recover_interrupted(database: Optional[str] = None, *, job_id: Optional[int] = None) -> None:
    """Restart from clean checkpoints only; a live worker pauses on a local failure."""
    ensure_table(database)
    conn = connect(database)
    try:
        with conn:
            conn.execute(
                "UPDATE admin_mail_jobs SET status = CASE "
                "WHEN pending_delivery IS NOT NULL THEN ? "
                "WHEN total > 0 AND cursor_index >= total THEN ? "
                "WHEN status = ? OR ? IS NOT NULL THEN ? ELSE ? END "
                "WHERE status IN (?, ?) AND (? IS NULL OR id = ?)",
                (STATUS_UNCERTAIN, STATUS_DONE, STATUS_CANCEL_REQUESTED, job_id, STATUS_PAUSED,
                 STATUS_QUEUED, STATUS_RUNNING, STATUS_CANCEL_REQUESTED, job_id, job_id))
    finally:
        conn.close()


def request_cancel(job_id: int, database: Optional[str] = None) -> Optional[dict[str, Any]]:
    ensure_table(database)
    conn = connect(database)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM admin_mail_jobs WHERE id = ?", (int(job_id),)
        ).fetchone()
        if row is None:
            return None
        status = row["status"]
        if status == STATUS_QUEUED:
            conn.execute(
                "UPDATE admin_mail_jobs SET status = ?, finished_at = datetime('now') "
                "WHERE id = ?",
                (STATUS_PAUSED, int(job_id)),
            )
        elif status == STATUS_RUNNING:
            conn.execute(
                "UPDATE admin_mail_jobs SET status = ? WHERE id = ?",
                (STATUS_CANCEL_REQUESTED, int(job_id)),
            )
        conn.commit()
        return get_job(job_id, database=database)
    finally:
        conn.close()


def resume(job_id: int, database: Optional[str] = None) -> Optional[dict[str, Any]]:
    ensure_table(database)
    conn = connect(database)
    try:
        row = conn.execute(
            "SELECT * FROM admin_mail_jobs WHERE id = ?", (int(job_id),)
        ).fetchone()
        if row is None:
            return None
        data = _present(row)
        if not data.get("can_resume"):
            return data
        conn.execute(
            "UPDATE admin_mail_jobs SET status = ?, finished_at = NULL "
            "WHERE id = ? AND status IN (?, ?)",
            (STATUS_QUEUED, int(job_id), STATUS_PAUSED, STATUS_CANCELLED),
        )
        conn.commit()
        return get_job(job_id, database=database)
    finally:
        conn.close()


def is_cancel_requested(job_id: int, database: Optional[str] = None) -> bool:
    conn = connect(database)
    try:
        row = conn.execute(
            "SELECT status FROM admin_mail_jobs WHERE id = ?", (int(job_id),)
        ).fetchone()
        return bool(row) and row["status"] == STATUS_CANCEL_REQUESTED
    finally:
        conn.close()


def update_progress(
        job_id: int,
        total: Optional[int] = None,
        sent: Optional[int] = None,
        failed: Optional[int] = None,
        skipped: Optional[int] = None,
        last_error: Optional[str] = None,
        cursor_index: Optional[int] = None,
        database: Optional[str] = None) -> None:
    fields = []
    values: list[Any] = []
    if total is not None:
        fields.append("total = ?")
        values.append(int(total))
    if sent is not None:
        fields.append("sent = ?")
        values.append(int(sent))
    if failed is not None:
        fields.append("failed = ?")
        values.append(int(failed))
    if skipped is not None:
        fields.append("skipped = ?")
        values.append(int(skipped))
    if last_error is not None:
        fields.append("last_error = ?")
        values.append(last_error)
    if cursor_index is not None:
        fields.append("cursor_index = ?")
        values.append(int(cursor_index))
    if not fields:
        return
    values.append(int(job_id))
    conn = connect(database)
    try:
        conn.execute(
            "UPDATE admin_mail_jobs SET " + ", ".join(fields) + " WHERE id = ?",
            values,
        )
        conn.commit()
    finally:
        conn.close()


def finish(
        job_id: int,
        status: str,
        last_error: Optional[str] = None,
        database: Optional[str] = None) -> None:
    conn = connect(database)
    try:
        conn.execute(
            "UPDATE admin_mail_jobs SET status = ?, finished_at = datetime('now'), "
            "last_error = COALESCE(?, last_error) WHERE id = ?",
            (status, last_error, int(job_id)),
        )
        conn.commit()
    finally:
        conn.close()
    if status in (STATUS_DONE, STATUS_FAILED):  # paused and cancelled jobs may resume: their files stay
        try:
            remove_files(get_job(job_id, database=database))
        except Exception as e:
            logger.warn("admin mail files:", e)


def public(job: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """A job as the admin's API shows it: its files by name, never their place on the server."""
    if job is None:
        return None
    shown = dict(job)
    shown.pop("attachments_json", None)
    shown.pop("recipients_json", None)  # thousands of chat ids nobody reads there
    variants = mail_variants.read(shown.pop("variants_json", None))
    shown["languages"], shown["button"] = sorted(variants["texts"]), variants.get("button")
    shown["private_only"], shown["silent"] = variants["private_only"], variants["silent"]
    shown["attachments"] = [{"filename": item.get("filename")} if isinstance(item, dict) else {"filename": None}
                            for item in job.get("attachments") or []]
    return shown


def remove_files(job: Optional[dict[str, Any]]) -> None:
    """A job that ended (done, failed) gives its uploaded files' folder back: they were kept for good
    under tmp/admin_mail. Only a folder under that root is removed; all of a job's files share one."""
    import shutil
    if not job:
        return
    root = os.path.realpath(os.path.join(config.work_dir, "tmp", "admin_mail"))
    for item in job.get("attachments") or []:
        path = item.get("path") if isinstance(item, dict) else None
        if not path:
            continue
        folder = os.path.dirname(os.path.dirname(os.path.realpath(path)))  # <job folder>/<index>/<name>
        if os.path.dirname(folder) == root and os.path.isdir(folder):
            shutil.rmtree(folder, ignore_errors=True)
            return


def _present(row, events: Optional[list] = None) -> Optional[dict[str, Any]]:
    data = row_to_dict(row)
    if data is None:
        return None
    try:
        data["attachments"] = json.loads(data.get("attachments_json") or "[]")
    except ValueError:
        data["attachments"] = []
    try:
        snapshot = json.loads(data.get("recipients_json") or "[]")
    except ValueError:
        snapshot = []
    data["to_creator_only"] = bool(data.get("to_creator_only"))
    data["cursor_index"] = int(data.get("cursor_index") or 0)
    total = int(data.get("total") or 0)
    processed = max(
        data["cursor_index"],
        int(data.get("sent") or 0)
        + int(data.get("failed") or 0)
        + int(data.get("skipped") or 0),
    )
    data["remaining"] = max(total - processed, 0)
    data["progress"] = _progress(data)
    data["has_snapshot"] = bool(snapshot)
    pending = data.pop("pending_delivery", None)
    data["uncertain_delivery"] = json.loads(pending) if pending and data["status"] == STATUS_UNCERTAIN else None
    never_started = processed == 0
    data["can_resume"] = not pending and data.get("status") in (STATUS_PAUSED, STATUS_CANCELLED) and (
        never_started
        or (
            data["remaining"] > 0
            and (
                bool(snapshot)
                or bool((data.get("recipients_text") or "").strip())
                or bool(data.get("to_creator_only"))
            )
        )
    )
    data["recent_errors"] = events or []
    return data


def _progress(data: dict[str, Any]) -> float:
    total = int(data.get("total") or 0)
    if total <= 0:
        return 0.0
    done = int(data.get("sent") or 0) + int(data.get("failed") or 0) + int(
        data.get("skipped") or 0)
    done = max(done, int(data.get("cursor_index") or 0))
    return round(min(1.0, done / float(total)), 4)
