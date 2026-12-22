# -*- coding: utf-8 -*-
"""Admin broadcast worker. Own thread in the jobs role — not rec/circle/send."""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Callable, Optional

import config
from app.admin_web import mail_jobs, mail_variants
from db.sqliteAdapter import SQLighter
from lib.telegram.general.delivery_errors import (
    DeliveryReason, PRIVATE_USER_UNAVAILABLE, api_retry_after, confirmed_delivery_reason,
)
from lib.tools.logger import logger, redact

SEND_BATCH_SIZE = 50
SEND_BATCH_SLEEP_SECONDS = 1
FLOOD_RETRIES = 5
# Telegram refusing the message itself (bad markup, too long) refuses it to everyone: a job that
# sent nothing stops after this many such refusals in a row instead of failing every recipient.
REFUSED_STOP = 3

SendError = Exception | str | None
SendFn = Callable[[int, str, str, list, str], tuple[bool, SendError]]


def _db_path(database=None):
    return config.db_path if database is None else database


def is_channel_identifier(tgid) -> bool:
    try:
        return str(int(tgid)).startswith("-100")
    except Exception:
        return False


def message_refused(error, reason) -> bool:
    """A 400 that names no recipient's state: the message (its markup, length, file) was refused."""
    return reason == DeliveryReason.UNKNOWN and getattr(error, "error_code", None) == 400


def mailer_loop(database=None, send_fn: Optional[SendFn] = None, stop_after: int = 0):
    processed = 0
    recovering = True
    job_id = None
    while True:
        try:
            if recovering:
                # A database failure can also prevent recovery itself. Do not lose that
                # work item or resume sending until the checkpoint is readable again.
                mail_jobs.recover_interrupted(database=database, job_id=job_id)
                recovering = False
            job_id = None
            job = mail_jobs.claim_next(database=database)
            if job is None:
                if stop_after:
                    return
                time.sleep(1)
                continue
            job_id = job["id"]
            process_job(job, database=database, send_fn=send_fn)
            processed += 1
            if stop_after and processed >= stop_after:
                return
        except Exception as e:
            logger.err("admin mailer loop:", e)
            recovering = True
            if stop_after:
                mail_jobs.recover_interrupted(database=database, job_id=job_id)
                raise
            time.sleep(2)


def _save_outcome(job_id, tgid, result, cursor_index, database, **kwargs):
    """A busy database can retry the write, never the Telegram RPC preceding it."""
    for attempt in range(3):
        try:
            mail_jobs.record_outcome(job_id, tgid, result, cursor_index=cursor_index,
                                     database=database, **kwargs)
            return
        except sqlite3.OperationalError as error:
            if attempt == 2 or not any(word in str(error).lower() for word in ("busy", "locked")):
                raise
            time.sleep(0.1 * (attempt + 1))
            # The prior commit might have succeeded before its connection failed.
            job = mail_jobs.get_job(job_id, database=database, with_events=False)
            if (job["cursor_index"] == cursor_index
                    and job["status"] in (mail_jobs.STATUS_RUNNING, mail_jobs.STATUS_CANCEL_REQUESTED)):
                return


def process_job(job: dict, database=None, send_fn: Optional[SendFn] = None):
    job_id = int(job["id"])
    send = send_fn or telegram_send
    recipients = _frozen_recipients(job, database=database)
    mail_jobs.update_progress(job_id, total=len(recipients), database=database)
    parse_mode = job.get("parse_mode") or ""
    attachment_type = job.get("attachment_type") or ""
    attachments = job.get("attachments") or []
    message = job.get("message") or ""
    variants = mail_variants.of(job)
    tests = mail_variants.tests(variants) if job.get("to_creator_only") else []
    languages = _languages(recipients, database) if len(mail_variants.tests(variants)) > 1 and not tests else {}
    cursor = int(job.get("cursor_index") or 0)
    sent = int(job.get("sent") or 0)
    failed = int(job.get("failed") or 0)
    skipped = int(job.get("skipped") or 0)
    refused = 0

    if cursor <= 0:
        send(config.creatorId, "Start sending messages to %s" % len(recipients),
             "", [], "")

    file_ids = []
    if send_fn is None and attachments and attachment_type:
        file_ids = _cache_file_ids(attachments, attachment_type)

    i = cursor
    while i < len(recipients):
        if mail_jobs.is_cancel_requested(job_id, database=database):
            mail_jobs.update_progress(
                job_id, sent=sent, failed=failed, skipped=skipped,
                cursor_index=i, last_error="paused", database=database)
            mail_jobs.finish(
                job_id, mail_jobs.STATUS_PAUSED, "paused", database=database)
            return
        if (i + 1) % SEND_BATCH_SIZE == 0:
            time.sleep(SEND_BATCH_SLEEP_SECONDS)
        tgid = recipients[i]
        try:
            recipient = int(tgid)
        except (TypeError, ValueError):
            recipient = None
        if recipient and is_channel_identifier(recipient):
            skipped += 1
            _save_outcome(job_id, tgid, "skipped", i + 1, database,
                          reason_code=DeliveryReason.CHANNEL_SKIPPED)
        else:
            pending = None
            if not recipient:
                ok, error = False, "Invalid Telegram recipient ID (expected a nonzero integer)"
            else:
                lang = tests[i] if i < len(tests) else languages.get(recipient, "")
                body = mail_variants.text(message, variants, lang)
                markup = mail_variants.markup(variants, lang, recipient)
                extra = {**({"markup": markup} if markup else {}), **({"silent": True} if variants["silent"] else {})}
                pending = mail_jobs.begin_delivery(job_id, tgid, i, database)
                if pending is None:
                    if mail_jobs.is_cancel_requested(job_id, database=database):
                        mail_jobs.finish(job_id, mail_jobs.STATUS_PAUSED, "paused", database=database)
                    return
                if send_fn is None and file_ids:
                    ok, error = telegram_send(recipient, body, parse_mode, attachments,
                                              attachment_type, file_ids=file_ids, **extra)
                else:
                    ok, error = send(recipient, body, parse_mode, attachments, attachment_type, **extra)
            if ok:
                sent += 1
                refused = 0
                _save_outcome(job_id, tgid, "sent", i + 1, database, pending_delivery=pending)
            else:
                failed += 1
                reason = confirmed_delivery_reason(error) if recipient else DeliveryReason.INVALID_RECIPIENT
                unreachable_user = (recipient if recipient and recipient > 0
                                    and reason in PRIVATE_USER_UNAVAILABLE else None)
                if reason == DeliveryReason.TRANSIENT:
                    # Network exception details may contain the Telegram API token.
                    detail = "%s: delivery unconfirmed, not retried" % type(error).__name__
                else:
                    detail = "%s: %s" % (type(error).__name__, error) if isinstance(error, Exception) else error
                detail = redact(str(detail))
                _save_outcome(job_id, tgid, "failed", i + 1, database, pending_delivery=pending,
                              error=detail, reason_code=reason, unavailable_user_id=unreachable_user)
                refused = refused + 1 if message_refused(error, reason) else 0
                if refused >= REFUSED_STOP and sent == 0:
                    stopped = "stopped: Telegram refused the message %s times: %s" % (refused, detail)
                    mail_jobs.finish(job_id, mail_jobs.STATUS_FAILED, stopped, database=database)
                    send(config.creatorId, "Mailing %s %s" % (job_id, stopped), "", [], "")
                    logger.warn("admin mail job", job_id, stopped)
                    return
        i += 1

    mail_jobs.finish(job_id, mail_jobs.STATUS_DONE, database=database)
    send(
        config.creatorId,
        "All messages sent. Sent: %s. Failed: %s. Skipped channels: %s."
        % (sent, failed, skipped),
        "", [], "")
    logger.log(
        "admin mail job", job_id, "done sent", sent, "failed", failed,
        "skipped", skipped)


def _frozen_recipients(job: dict, database=None) -> list:
    raw = job.get("recipients_json") or "[]"
    if not isinstance(raw, str):
        raw = json.dumps(raw)
    try:
        items = json.loads(raw)
    except ValueError:
        items = []
    if items:
        return [str(x) for x in items]
    built = _recipients(job, database=database)
    mail_jobs.set_recipients(job["id"], built, database=database)
    return [str(x) for x in built]


def _recipients(job: dict, database=None) -> list:
    variants = mail_variants.of(job)
    if job.get("to_creator_only"):
        return [config.creatorId] * len(mail_variants.tests(variants))
    raw = (job.get("recipients_text") or "").strip()
    if raw:
        items = []
        for part in raw.split(","):
            part = part.strip()
            if part:
                items.append(part)
        return items
    language = job.get("language") or None
    if language == "":
        language = None
    db = SQLighter(_db_path(database))
    try:
        users = db.get_all_users(language=language)
    finally:
        db.close()
    return [u["telegramId"] for u in users if not variants["private_only"] or is_private(u["telegramId"])]


def is_private(tgid) -> bool:
    """A person's chat. An old row holds a channel's @name in place of an id (2026-12-22: it stopped a broadcast)."""
    try:
        return int(tgid) > 0
    except (TypeError, ValueError):
        return False


def _languages(recipients, database=None) -> dict:
    """{chat: the language the bot speaks to it}, read when the sending starts or goes on."""
    db = SQLighter(_db_path(database))
    try:
        known = {str(user["telegramId"]): user["lang"] for user in db.get_all_users(include_deleted=True)}
    finally:
        db.close()
    return {int(tgid): mail_variants.language(known.get(str(tgid))) for tgid in recipients
            if str(tgid) in known and str(tgid).lstrip("-").isdigit()}


def _cache_file_ids(attachments: list, attachment_type: str) -> list:
    ids = []
    bot = _bot()
    for item in attachments:
        path = item["path"] if isinstance(item, dict) else item
        try:
            with open(path, "rb") as fh:
                if attachment_type == "audio":
                    msg = bot.send_audio(config.creatorId, fh)
                    audio = getattr(msg, "audio", None)
                    fid = getattr(audio, "file_id", None)
                else:
                    msg = bot.send_photo(config.creatorId, fh)
                    photos = getattr(msg, "photo", None) or []
                    fid = photos[-1].file_id if photos else None
            if fid:
                ids.append(fid)
        except Exception as e:
            logger.err("admin mail cache file_id:", e)
            return []
    return ids


def _on_flood_wait(call, retries):
    """Retry the one request Telegram explicitly rejected, not a whole batch of attachments."""
    while True:
        try:
            return call()
        except Exception as error:
            wait = api_retry_after(error)
            if wait is None or retries <= 0:
                raise
            retries -= 1
            time.sleep(wait + 1)


def telegram_send(
        tgid: int, message: str, parse_mode: str, attachments: list,
        attachment_type: str, retries: int = FLOOD_RETRIES,
        file_ids: Optional[list] = None, markup=None, silent: bool = False) -> tuple[bool, SendError]:
    try:
        bot = _bot()
        mode = _parse_mode(parse_mode)
        kwargs: dict = {"parse_mode": mode} if mode else {}
        if silent:
            kwargs["disable_notification"] = True
        if not file_ids and (not attachments or not attachment_type):
            _on_flood_wait(lambda: bot.send_message(tgid, message, **kwargs, **({"reply_markup": markup} if markup else {})),
                           retries)
            return True, None
        send = bot.send_audio if attachment_type == "audio" else bot.send_photo
        for index, item in enumerate(file_ids or attachments):
            extra = dict(kwargs)
            if index == 0 and message:
                extra["caption"] = message
            if index == 0 and markup:
                extra["reply_markup"] = markup

            def send_part():
                if file_ids:
                    return send(tgid, item, **extra)
                path = item["path"] if isinstance(item, dict) else item
                with open(path, "rb") as fh:  # reopen at byte zero on a 429
                    return send(tgid, fh, **extra)

            _on_flood_wait(send_part, retries)
        return True, None
    except Exception as e:
        return False, e


_bot_singleton = None


def _bot():
    global _bot_singleton
    if _bot_singleton is None:
        import telebot
        from telebot import apihelper
        from lib.telegram import bot_session
        bot_session.install(apihelper)
        _bot_singleton = telebot.TeleBot(config.token, threaded=False)
    return _bot_singleton


def _parse_mode(value: str) -> Optional[str]:
    if value in ("html", "HTML"):
        return "HTML"
    if value in ("mrkd", "markdown", "Markdown"):
        return "Markdown"
    return None
