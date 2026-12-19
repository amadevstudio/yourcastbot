# -*- coding: utf-8 -*-
"""Drain digest_outbox in the jobs process. Do not run this from updater.

The digest leads with the episodes, says in one line under them that they can
come as files from the cheapest plan's price, offers that plan first (Bronze:
files of new episodes for $1, the page the delivery offer opens; the owner's
call, 2026-12-18: the digest sold only the $5 Relay) and, to a chat that never
paid and has not spent the win-back offer, the first month of Relay at its
discount (plan_end.trial_offer, the invoice above the Stars page). It was variant "b" of an A/B (30.10-20.11.2026): Listen taps
1.03% for the old digest, 0.93% for this one (p = 0.79), blocks and mutes no
worse, so it stayed for everyone (the owner's call, 2026-11-25). The pay
buttons carry `s`. Lock: python app/jobs/test_digest_episodes.py
"""
import time
import json

import app.service.user.language
from app.core.sender.outbox import OutboxRetryableError
from app.i18n.messages import get_message
from app.jobs import digest_outbox
from app.jobs.digest_outbox import migrate_from_kv, pending_count
from app.jobs.nosub_digest import DIGEST_MUTE_ACTION, is_dormant, should_send_nosub_digest
from app.jobs.relay_remind import relay_nudge_markup
from app.service import analytics_events
from app.service.payment import plan_end, stars_subscription
from app.service.payment.storefront import SHOWCASE_TARIFF_LEVEL
from config import db_path
from db.sqliteAdapter import SQLighter
from db import activity, ai, listening
from lib.markup import telegram_html
from lib.telegram.general.message_master import outer_sender
from lib.tools.logger import logger

IDLE_SLEEP_SECONDS = 5
SEND_PAUSE_SECONDS = 1
LISTEN_PER_ROW = 3  # five episodes: two rows, not five


def _gist(entry):
    """A summary's gist line when one was made of this episode; never fails the digest."""
    try:
        return ai.gist(entry['channel_id'], entry['title'])
    except Exception as e:
        logger.warn("digest gist:", type(e).__name__, e)
        return None


def digest_message(entries, language, gist=_gist, offer=('', None), cheapest=None):
    """The episodes first (no episodes: the generic reminder), then one line on files from the
    cheapest plan's price; offer: (line, invoice row) of plan_end.trial_offer; cheapest: the
    cheapest plan that delivers files ({'id', 'price'}), its row first."""
    lead = bool(entries)
    text = '' if lead else get_message('youHaveNewEpisodes', language)
    listen = []
    if entries:
        text += ('' if lead else '\n\n') + '<b>' + get_message('digestEpisodes', language) + '</b>'
    for index, entry in enumerate(entries, 1):
        text += '\n\n' + str(index) + '. <b>' + telegram_html.escape(
            telegram_html.plain_text(entry['show_name'])[:90]) + '</b>\n'
        text += telegram_html.escape(telegram_html.plain_text(entry['title'])[:150])
        line = gist(entry) if 'channel_id' in entry else None
        if line:
            # someone's summary of it: free to show, and what Relay gives
            text += '\n📝 <i>' + telegram_html.escape(line) + '</i>'  # the model's plain text, as in summaries
        callback = json.loads(entry['callback_json'])
        # Saved old positions can no longer be trusted; hash lookup starts at 0.
        callback['dh_n'] = callback['dh_n'].split('_')[0] + '_1'
        # tapped from a digest (Amplitude: source); compact JSON keeps it in 64 bytes
        callback['s'] = analytics_events.DIGEST_SOURCE
        listen.append({'text': str(index) + ' · ' + get_message('playLater', language),
                       'callback_data': json.dumps(callback, separators=(',', ':'))})
    offer_line, offer_row = offer if lead else ('', None)
    if lead:
        price = cheapest['price'] if cheapest else RELAY_PRICE_FALLBACK
        text += '\n\n' + get_message('digestFilesLine', language).format(price=plan_end.usd(price))
        if offer_line:
            text += '\n' + offer_line
    rows = [listen[i:i + LISTEN_PER_ROW] for i in range(0, len(listen), LISTEN_PER_ROW)]
    if lead and cheapest:
        # what the line says, in one tap: the plan's page (subscription, one-time, every plan)
        rows.append([{'text': get_message('deliveryOfferButton', language).format(price=plan_end.usd(cheapest['price'])),
                      'callback_data': {'tp': stars_subscription.OFFER_CALLBACK, 'v': int(cheapest['id']),
                                        's': analytics_events.DIGEST_SOURCE}}])
    if offer_row:
        rows.append(offer_row)  # the discounted month in one tap, the Stars page of every plan next
    rows += relay_nudge_markup(language, extra_row=[{
        'text': get_message('nosubDigestMuteButton', language),
        'callback_data': {'tp': DIGEST_MUTE_ACTION},
    }], source=analytics_events.DIGEST_SOURCE)
    return {'type': 'text', 'text': text, 'reply_markup': rows, 'disable_web_page_preview': True}


RELAY_PRICE_FALLBACK = 500


def _cheapest(db_users):
    """The cheapest plan on sale that delivers files ({'id', 'price'}), or None."""
    plans = [t for t in db_users.getTariffs()
             if int(t['price'] or 0) > 0 and int(t['notify_count'] or 0) != 0]
    plan = min(plans, key=lambda t: (int(t['price']), int(t['level'])), default=None)
    return {'id': int(plan['id']), 'price': int(plan['price'])} if plan else None


def _relay_price(db_users) -> int:
    """Relay's price in cents now (the offer's discount is taken from it)."""
    for tariff in db_users.getTariffs():
        if int(tariff['level']) == SHOWCASE_TARIFF_LEVEL:
            return int(tariff['price'])
    return RELAY_PRICE_FALLBACK


def _dormant(user_tg_id, database) -> bool:
    """Has not used the bot in nosub_digest.DORMANT_DAYS. A failed read is not dormant: the weekly
    digest as before, never a lost one."""
    try:
        return is_dormant(activity.last_used(user_tg_id, database))
    except Exception as e:
        logger.warn("digest activity:", type(e).__name__, e)
        return False


def send_digest_to_user(user_tg_id, database=None):
    """Send one reminder if the user is still eligible.

    True if Telegram was called. False if skipped. 429 raises
    OutboxRetryableError so the row stays queued.
    """
    db_users = SQLighter(db_path if database is None else database)
    try:
        user = db_users.get_user_by_tg(user_tg_id)
        if not should_send_nosub_digest(
                user,
                has_tariff=db_users.is_user_have_bot_subscription(user_tg_id),
                dormant=_dormant(user_tg_id, database)):
            return False
        user_language = app.service.user.language.user_language(user['lang'])
        entries = listening.digest(user_tg_id, database)
        if not entries and listening.has_digest(user_tg_id, database):
            # Every queued show was muted/unsubscribed. Do not replace the
            # suppressed episodes with a generic reminder of those same shows.
            return False
        offer, cheapest = ('', None), None
        if entries:
            try:
                cheapest = _cheapest(db_users)
            except Exception as e:  # never fails the digest: the line falls back to Relay's price
                logger.warn("digest cheapest plan:", type(e).__name__, e)
            offer = plan_end.trial_offer(user_tg_id, SHOWCASE_TARIFF_LEVEL, _relay_price(db_users), user_language,
                                         analytics_events.DIGEST_SOURCE, database=database)
        sent = outer_sender(user['telegramId'], [digest_message(entries, user_language, offer=offer, cheapest=cheapest)],
                            on_flood='raise')
        if sent:
            db_users.mark_nosub_digest_sent(user_tg_id)
            listening.ack_digest(user_tg_id, entries, database)
            analytics_events.track(user_tg_id, 'digest_sent', {'episodes': len(entries),
                                                               'offer': bool(offer[1])}, database)
            return True
        return False
    finally:
        db_users.close()


def digest_watcher():
    try:
        migrate_from_kv()
    except Exception as e:
        logger.err("digest_watcher/migrate:", e)
    try:
        digest_outbox.reclaim(force=True)
    except Exception as e:
        logger.err("digest_watcher/reclaim:", e)
    try:
        pending = pending_count()
    except Exception as e:
        logger.err("digest_watcher/pending:", e)
        pending = "?"
    logger.log("Digest watcher started, pending", pending)
    while True:
        try:
            try:
                digest_outbox.reclaim(force=False)
            except Exception as e:
                logger.err("digest_watcher/reclaim-loop:", e)
            job = digest_outbox.claim()
            if job is None:
                time.sleep(IDLE_SLEEP_SECONDS)
                continue
            user_tg_id = job["user_telegram_id"]
            attempts = job["attempts"]
            try:
                did_send = send_digest_to_user(user_tg_id)
            except OutboxRetryableError as e:
                logger.warn("digest_watcher/flood:", user_tg_id, e)
                digest_outbox.fail_or_retry(
                    user_tg_id, error=e, attempts=attempts)
                continue
            except Exception as e:
                logger.err("digest_watcher/send:", user_tg_id, e)
                digest_outbox.fail_or_retry(
                    user_tg_id, error=e, attempts=attempts)
                continue
            digest_outbox.mark_done(user_tg_id, attempts=attempts)
            if did_send:
                time.sleep(SEND_PAUSE_SECONDS)
        except Exception as e:
            logger.err("digest_watcher/loop:", e)
            time.sleep(IDLE_SLEEP_SECONDS)
