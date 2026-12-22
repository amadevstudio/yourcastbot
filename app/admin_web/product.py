# -*- coding: utf-8 -*-
"""How the product is used: the admin page "Product".

Over a period: the newcomers' funnel (came, subscribed to a show of their
own, got an episode, asked for a summary, paid, blocked the bot), plans and
payments, AI summaries and questions, the digest; and the newcomers by
week; the share of newcomers who paid in their first 30 days. Money per
user is the economics page; behaviour in the bot (taps,
the digest's clicks) is Amplitude's.

Every new user is subscribed to the welcome show (welcomeModule), so
"subscribed" counts a show other than that one. Deliveries and questions
come from the usage ledger (db/usage.py): before it there are none. The
creator's own test payments are not payments, as on the economics page.
"""
from __future__ import annotations

import datetime
import time
from typing import Any, Optional

import config
from app.admin_web.dbutil import connect
from app.service.payment.plan_end import WELCOME_CHANNEL_ID  # the show every newcomer gets
from db import ai, payments, usage

ENDING_HOURS = 72  # a trial "ends soon": the D-3 reminder's window
MAX_WEEKS = 13
PAY_DAYS = 30  # "paid within the first N days": the share of newcomers that pay
_FMT = '%Y-%m-%d %H:%M:%S'


def _stamp(ts: float, *, utc=False) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc if utc else None).strftime(_FMT)


def _paid_sql(extra="") -> str:
    return ("EXISTS(SELECT 1 FROM payment_history p WHERE p.user_id = u.id "
            "AND p.status = 'paid' AND u.telegramId != :creator" + extra + ")")


_PAID = _paid_sql()
_OWN_SUB = ("EXISTS(SELECT 1 FROM user_channel_cs s WHERE s.user_telegram_id = u.telegramId "
            "AND s.channel_id != :welcome)")
_GOT_EPISODE = ("EXISTS(SELECT 1 FROM usage_events e WHERE e.user_id = u.telegramId "
                "AND e.kind IN ('rec', 'circle'))")
_ASKED_SUMMARY = "EXISTS(SELECT 1 FROM ai_requests r WHERE r.chat_id = u.telegramId AND r.kind = 'summary')"


def _newcomers(conn, params) -> tuple[dict, list]:
    rows = conn.execute(
        "SELECT u.created_at, u.deleted_at IS NOT NULL blocked, %s own_sub, %s got_episode, "
        "%s asked_summary, %s paid FROM users u WHERE u.created_at >= :since AND u.created_at < :until"
        % (_OWN_SUB, _GOT_EPISODE, _ASKED_SUMMARY, _PAID), params).fetchall()
    keys = ('own_sub', 'got_episode', 'asked_summary', 'paid', 'blocked')
    total = {'new': len(rows), **{key: 0 for key in keys}}
    weeks: dict = {}
    for row in rows:
        try:
            created = datetime.datetime.strptime(str(row['created_at'])[:19], _FMT)
        except ValueError:
            continue
        week = weeks.setdefault(created.date() - datetime.timedelta(days=created.weekday()),
                                {'new': 0, **{key: 0 for key in keys}})
        week['new'] += 1
        for key in keys:
            total[key] += int(bool(row[key]))
            week[key] += int(bool(row[key]))
    ordered = [{'week': day.isoformat(), **weeks[day]} for day in sorted(weeks, reverse=True)]
    return total, ordered[:MAX_WEEKS]


SURVEY_TEXTS = 50


def _survey(conn, params) -> dict:
    """The survey (app/jobs/why_survey.py), whatever the page's period: who it went to by group
    (the old accounts' holdout apart: marked, never sent; their return is read in Amplitude),
    the answers by group, the weeks given, those who ever paid, and the latest texts (newest
    first, up to SURVEY_TEXTS; the chat's last text, the answer it followed)."""
    flag = "json_extract(COALESCE(u.flags, '{}'), '$.%s')"
    groups = conn.execute(
        "SELECT COALESCE(%s, '?') grp, COUNT(*) n, SUM(%s IS NOT NULL) answered, "
        "SUM(%s IS NOT NULL) rewarded, SUM(u.deleted_at IS NOT NULL) blocked, SUM(%s) paid "
        "FROM users u WHERE %s = 'sent' GROUP BY grp ORDER BY grp"
        % (flag % 'why_group', flag % 'why_answer', flag % 'why_reward', _PAID, flag % 'why_survey'),
        params).fetchall()
    answers = conn.execute(
        "SELECT COALESCE(%s, '?') grp, %s answer, COUNT(*) n FROM users u WHERE %s IS NOT NULL "
        "GROUP BY grp, answer ORDER BY grp, n DESC" % (flag % 'why_group', flag % 'why_answer', flag % 'why_answer'),
        params).fetchall()
    texts = conn.execute(
        "SELECT COALESCE(%s, '?') grp, %s answer, u.lang, %s text FROM users u WHERE %s IS NOT NULL "
        "ORDER BY %s DESC LIMIT %d" % (flag % 'why_group', flag % 'why_answer', flag % 'why_text',
                                            flag % 'why_text', flag % 'why_text_at', SURVEY_TEXTS),
        params).fetchall()
    holdout = conn.execute("SELECT COUNT(*) FROM users u WHERE %s = 'control'" % (flag % 'why_survey')).fetchone()[0]
    return {
        'holdout': holdout,
        'groups': [{'group': r['grp'], 'sent': r['n'], 'answered': r['answered'] or 0,
                    'rewarded': r['rewarded'] or 0, 'blocked': r['blocked'] or 0, 'paid': r['paid'] or 0}
                   for r in groups],
        'answers': [{'group': r['grp'], 'answer': r['answer'], 'count': r['n']} for r in answers],
        'texts': [{'group': r['grp'], 'answer': r['answer'], 'lang': r['lang'], 'text': r['text']} for r in texts],
    }


def _paid_first_days(conn, params, *, plans_only=False) -> dict:
    """Newcomers of the period whose first PAY_DAYS are over, and who paid in them: all of
    them, and those who subscribed to a show of their own. A share over a fixed window does
    not move when a trial starts later or ends sooner; "paid" over the period would."""
    # Keep the original all-purchases series. The plan funnel uses the latest
    # complete cohorts, without episode packs, groups or the test account.
    payment_filter = payments.not_pack_sql(conn) if plans_only else ""
    audience = (" AND typeof(u.telegramId) = 'integer' AND u.telegramId > 0 AND u.telegramId != :creator"
                if plans_only else "")
    # Registrations are UTC. The payment adapters write datetime.now() in server local time.
    row = conn.execute(
        "SELECT COUNT(*) matured, COALESCE(SUM(paid), 0) paid, COALESCE(SUM(own_sub), 0) own_sub, "
        "COALESCE(SUM(own_sub AND paid), 0) own_sub_paid FROM (SELECT %s own_sub, "
        "EXISTS(SELECT 1 FROM payment_history p WHERE p.user_id = u.id AND p.status = 'paid' "
        "AND u.telegramId != :creator AND p.datetime >= datetime(u.created_at, 'localtime') "
        "AND p.datetime < datetime(u.created_at, :window, 'localtime')%s) paid "
        "FROM users u WHERE u.created_at >= :since AND u.created_at < :matured%s)"
        % (_OWN_SUB, payment_filter, audience),
        {**params, 'window': '+%d days' % PAY_DAYS}).fetchone()
    return {'days': PAY_DAYS, **{key: int(row[key]) for key in ('matured', 'paid', 'own_sub', 'own_sub_paid')}}


def _plans(conn, params) -> dict:
    """Plans running: paid, trial (nobody paid), trial ending; a grant's (db/plan_grants.py) apart, `granted`."""
    held = "0"
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plan_grants'").fetchone():
        held = "EXISTS(SELECT 1 FROM plan_grants g WHERE g.user_id = u.id AND g.ended_at IS NULL)"
    row = conn.execute(
        "SELECT COALESCE(SUM(%(paid)s AND NOT %(held)s), 0) paid, COALESCE(SUM(NOT %(paid)s AND NOT %(held)s), 0) "
        "trial, COALESCE(SUM(NOT %(paid)s AND NOT %(held)s AND utc.time_left <= :ending "
        "AND COALESCE(utc.balance, 0) < t.price), 0) trial_ending, COALESCE(SUM(%(held)s), 0) granted "
        "FROM users u JOIN user_tariff_cs utc ON utc.uid = u.id "
        "JOIN tariffs t ON t.id = utc.tariff_id "
        "WHERE utc.tariff_id > 0 AND utc.time_left > 0 AND u.deleted_at IS NULL"
        % {'paid': _paid_sql(payments.plan_payment_sql(conn)), 'held': held}, params).fetchone()
    return {key: int(row[key]) for key in ('paid', 'trial', 'trial_ending', 'granted')}


def _payments(conn, params) -> dict:
    row = conn.execute(
        "SELECT COUNT(*) payments, COUNT(DISTINCT p.user_id) payers, COALESCE(SUM(%s), 0) cents, "
        % payments.revenue_sql(conn) +
        "COUNT(DISTINCT CASE WHEN NOT EXISTS(SELECT 1 FROM payment_history o WHERE o.user_id = p.user_id "
        "AND o.status = 'paid' AND o.datetime < :since) THEN p.user_id END) first_time "
        "FROM payment_history p JOIN users u ON u.id = p.user_id "
        "WHERE p.status = 'paid' AND p.datetime >= :since AND p.datetime < :until "
        "AND u.telegramId != :creator", params).fetchone()
    return {'payments': int(row['payments']), 'payers': int(row['payers']),
            'first_time': int(row['first_time']), 'revenue_usd': round(row['cents'] / 100.0, 2)}


def _ai(conn, since: float, until: float) -> dict:
    row = conn.execute(
        "SELECT COALESCE(SUM(auto = 0), 0) taps, COALESCE(SUM(auto = 1), 0) auto, "
        "COALESCE(SUM(status = 'done'), 0) done, COALESCE(SUM(status = 'failed'), 0) failed, "
        "COUNT(DISTINCT chat_id) chats FROM ai_requests WHERE kind = 'summary' "
        "AND created_at >= ? AND created_at < ?", (since, until)).fetchone()
    asked = conn.execute(
        "SELECT COUNT(*) questions, COUNT(DISTINCT user_id) chats, COALESCE(SUM(cost_usd), 0) usd "
        "FROM usage_events WHERE kind = 'ask' AND at >= ? AND at < ?", (since, until)).fetchone()
    # a transcript file: made now (Whisper), before, or the feed's
    transcripts = conn.execute(
        "SELECT COUNT(*) files, COUNT(DISTINCT user_id) chats, COALESCE(SUM(cost_usd > 0), 0) made "
        "FROM usage_events WHERE kind = 'transcript' AND at >= ? AND at < ?", (since, until)).fetchone()
    spend = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM usage_events "
                         "WHERE kind IN ('ai', 'ask', 'transcript', 'studio') AND at >= ? AND at < ?",
                         (since, until)).fetchone()[0]
    auto_on = conn.execute(
        "SELECT COUNT(*) FROM users WHERE deleted_at IS NULL "
        "AND json_extract(COALESCE(flags, '{}'), '$.auto_summary')").fetchone()[0]
    return {'summary_taps': int(row['taps']), 'summary_auto': int(row['auto']),
            'summary_done': int(row['done']), 'summary_failed': int(row['failed']),
            'summary_chats': int(row['chats']), 'questions': int(asked['questions']),
            'question_chats': int(asked['chats']), 'auto_on': int(auto_on),
            'transcripts': int(transcripts['files']), 'transcript_chats': int(transcripts['chats']),
            'transcripts_made': int(transcripts['made']),
            'ai_usd': round(float(spend), 4)}


def _activity(conn, since: float, until: float) -> dict:
    row = conn.execute(
        "SELECT COUNT(DISTINCT CASE WHEN kind = 'rec' THEN user_id END) clickers, "
        "COALESCE(SUM(kind = 'rec'), 0) clicks, COALESCE(SUM(kind = 'circle'), 0) automatic, "
        "COUNT(DISTINCT CASE WHEN kind IN ('rec', 'circle') THEN user_id END) listeners "
        "FROM usage_events WHERE at >= ? AND at < ?", (since, until)).fetchone()
    return {key: int(row[key]) for key in ('clickers', 'clicks', 'automatic', 'listeners')}


def _delivery_offer(conn, since, until):
    """Distinct listeners at each step within seven days of a delivered button.
    An activation must match this offer's invoice and a charge still paid.
    A subscription reuses its nonce, so a later renewal cannot replace a refund.
    """
    row = conn.execute("""
        WITH funnel AS (
            SELECT DISTINCT o.user_id, o.at AS shown_at, t.user_id AS tapped, i.user_id AS invoiced,
                   i.kind AS method, p.rowid AS charge, p.status, %s AS cents
            FROM usage_events o JOIN users u ON u.telegramId = o.user_id
            LEFT JOIN usage_events t ON t.user_id = o.user_id AND t.kind = 'delivery_tap'
              AND t.at >= o.at AND t.at < MIN(o.at + :week, :until)
            LEFT JOIN usage_events i ON i.user_id = o.user_id
              AND i.kind IN ('delivery_invoice', 'delivery_subscription')
              AND i.at >= t.at AND i.at < MIN(o.at + :week, :until)
            LEFT JOIN usage_events a ON a.user_id = o.user_id AND a.kind = 'delivery_activated'
              AND a.ref = i.ref AND a.at >= i.at AND a.at < MIN(o.at + :week, :until)
            LEFT JOIN payment_history p ON p.user_id = u.id AND p.service_type = 'telegramStars'
              AND substr(p.invoice_hash, 1, 17) = a.ref || ':'
              AND p.datetime >= datetime(o.at, 'unixepoch', 'localtime')
              AND p.datetime < datetime(o.at + :week, 'unixepoch', 'localtime')
            WHERE o.kind = 'delivery_offer' AND o.at >= :since AND o.at < :until
              AND o.user_id > 0 AND o.user_id != :creator
        ), sales AS (
            SELECT DISTINCT charge, cents, method FROM funnel WHERE status = 'paid' AND cents > 0
        )
        SELECT COUNT(DISTINCT user_id) shown,
               COUNT(DISTINCT CASE WHEN shown_at + :week <= :until THEN user_id END) matured,
               COUNT(DISTINCT tapped) tapped, COUNT(DISTINCT invoiced) invoiced,
               COUNT(DISTINCT CASE WHEN status = 'paid' AND cents > 0 THEN user_id END) activated,
               COUNT(DISTINCT CASE WHEN status = 'paid' AND cents > 0
                 AND shown_at + :week <= :until THEN user_id END) matured_paid,
               COUNT(DISTINCT CASE WHEN status = 'refunded' THEN charge END) refunds,
               (SELECT COUNT(*) FROM sales WHERE method = 'delivery_subscription') subscriptions,
               (SELECT COUNT(*) FROM sales WHERE method = 'delivery_invoice') one_time,
               (SELECT COALESCE(SUM(cents), 0) FROM sales) / 100.0 revenue_usd
        FROM funnel
    """ % payments.revenue_sql(conn), {'since': since, 'until': until, 'week': 7 * 86400,
                                       'creator': int(config.creatorId)}).fetchone()
    return dict(row)


def _digest(conn, now: float) -> dict:
    # The scheduler also sets nosub_digest_sent_at on signup and backfill.
    # Only the sender records Telegram's acceptance. Never infer past sends.
    row = conn.execute(
        "SELECT COALESCE(SUM(json_extract(flags, '$.digest_delivered_at') BETWEEN :week AND :now), 0) last_week, "
        "COALESCE(SUM(nosub_digest_enabled = 0), 0) muted FROM users WHERE deleted_at IS NULL",
        {'week': _stamp(now - 7 * 86400, utc=True), 'now': _stamp(now, utc=True)}).fetchone()
    return {'last_week': int(row['last_week']), 'muted': int(row['muted'])}


def product(days: int = 30, database: Optional[str] = None, now: Optional[float] = None) -> dict[str, Any]:
    days = max(1, min(int(days), 365))
    until = time.time() if now is None else now
    since = until - days * 86400
    usage.connect(database).close()  # the ledger and the AI queue exist even before their first row
    ai.connect(database).close()
    params = {'since': _stamp(since, utc=True), 'until': _stamp(until, utc=True), 'creator': int(config.creatorId),
              'matured': _stamp(until - PAY_DAYS * 86400, utc=True),
              'welcome': WELCOME_CHANNEL_ID, 'ending': ENDING_HOURS}
    conn = connect(database)
    try:
        newcomers, weeks = _newcomers(conn, params)
        return {
            'days': days,
            'newcomers': newcomers,
            'weeks': weeks,
            'plans': _plans(conn, params),
            'payments': _payments(conn, {**params, 'since': _stamp(since), 'until': _stamp(until)}),
            'paid_first_days': _paid_first_days(conn, params),
            'matured_plan_payments': _paid_first_days(
                conn, {**params, 'since': _stamp(since - PAY_DAYS * 86400, utc=True)}, plans_only=True),
            'survey': _survey(conn, params),
            'ai': _ai(conn, since, until),
            'activity': _activity(conn, since, until),
            'digest': _digest(conn, until),
            'delivery_offer': _delivery_offer(conn, since, until),
            'ledger_since': _ledger_since(conn),
        }
    finally:
        conn.close()


def _ledger_since(conn) -> Optional[str]:
    first = conn.execute("SELECT MIN(at) FROM usage_events").fetchone()[0]
    return _stamp(first) if first else None
