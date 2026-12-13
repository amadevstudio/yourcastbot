"""One Bronze offer under a requested episode of a show the listener follows.

The rec pool serializes deliveries per chat. Count the button once, after
Telegram accepts the audio, even when the sender built its keyboard twice.
No extra message, no change to the free limit or to the trial.
"""
import json
import time
from contextlib import closing

import config
from app.i18n.messages import get_message
from app.service.payment import stars_subscription
from app.service.payment.plan_end import WELCOME_CHANNEL_ID, usd
from db import usage
from lib.tools.logger import logger

SOURCE = 'ad'
DAY = 86400


def button(chat_id, info, language, database=None):
    """Offer the live Bronze plan only on a listener's own recent request."""
    if not config.delivery_offer_enabled or not info.get('requested') or not info.get('id'):
        return None
    if int(chat_id) <= 0 or int(chat_id) == int(config.creatorId) or int(info['id']) == WELCOME_CHANNEL_ID:
        return None
    now = time.time()
    with closing(usage.connect(database)) as conn:
        row = conn.execute(
            "SELECT t.id, t.price FROM tariffs t, users u WHERE t.level = 1 AND t.price > 0 "
            "AND t.notify_count > 0 AND u.telegramId = :chat AND u.deleted_at IS NULL "
            "AND COALESCE(json_extract(u.flags, '$.trial_pending'), 0) = 0 "
            "AND COALESCE(json_extract(u.flags, '$.stars_sub_until'), 0) <= :now "
            "AND EXISTS (SELECT 1 FROM user_channel_cs s WHERE s.user_telegram_id = :chat "
            "AND s.channel_id = :channel AND s.notify = 1) "
            "AND NOT EXISTS (SELECT 1 FROM user_tariff_cs p WHERE p.uid = u.id "
            "AND ((p.tariff_id > 0 AND p.time_left > 0) OR p.balance < 0)) "
            "AND NOT EXISTS (SELECT 1 FROM usage_events WHERE user_id = :chat "
            "AND kind = 'delivery_offer' AND at >= :cooldown) "
            "AND (SELECT COUNT(DISTINCT date(at, 'unixepoch')) FROM usage_events "
            "WHERE user_id = :chat AND kind = 'rec' AND at >= :since) >= 4",
            {'chat': int(chat_id), 'channel': int(info['id']), 'now': now,
             'since': now - 30 * DAY, 'cooldown': now - 14 * DAY}).fetchone()
    if not row:
        return None
    label = get_message('deliveryOfferButton', language).format(price=usd(row['price']))
    return label, json.dumps({'tp': stars_subscription.OFFER_CALLBACK, 's': SOURCE, 'v': row['id']})


def record(chat_id, step, nonce=None, database=None):
    """Only an invoice's random nonce links the button to a charge. Never block a delivery or payment."""
    try:
        with closing(usage.connect(database)) as conn, conn:
            conn.execute('INSERT INTO usage_events(at, user_id, kind, ref) VALUES (?, ?, ?, ?)',
                         (time.time(), int(chat_id), 'delivery_' + step, nonce))
    except Exception as exc:
        logger.warn('delivery offer event', step, type(exc).__name__)
