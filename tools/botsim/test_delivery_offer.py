"""A returning listener's own episode, the Stars subscription link and the one-time alternative."""
import json
import os
import sqlite3
import sys
import time
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def run():
    from tools.botsim import sim
    sim.boot(network=False, ai='fake')
    try:
        for index, recurring in enumerate((True, False)):
            walk(sim, 9101 + index, recurring)
    finally:
        sim.shutdown()


def walk(sim, chat, recurring):
    import config
    from app.core.sender import outbox, send_record_helper
    from app.service.payment import delivery_offer, starsPaymentModule as stars
    from app.service.plan import entitlements
    from db import usage

    user = sim.BotSim(chat, 'en')
    assert not user.send('/start').errors
    info = dict(id=765, requested=True, title='Field notes', chName='A show', descr='A story',
                itunesLink='', channelLink='', pubDate='2026-01-01T00:00:00', duration_sec=300,
                service_name='rss', service_id='https://example.org/feed', itunes_listed=True,
                with_next_ep_button=True, recNum=0, recordUniqId='first')
    conn = sqlite3.connect(config.db_path)
    conn.execute("INSERT INTO user_channel_cs(user_telegram_id,channel_id,notify) VALUES (?,765,1)", (chat,))
    conn.commit()
    for day in range(1, 5):
        usage.record_deliveries([chat], 'rec', 'show-%d' % day, at=time.time() - day * 86400)
    config.delivery_offer_enabled = True
    assert delivery_offer.button(chat, info, 'en') is None, 'the pending trial comes first'
    conn.execute("UPDATE users SET flags = '{}' WHERE telegramId = ?", (chat,))
    conn.commit()
    assert delivery_offer.button(chat, dict(info, requested=False), 'en') is None
    assert delivery_offer.button(chat, dict(info, id=766), 'en') is None
    assert delivery_offer.button(chat, info, 'es') is not None
    config.delivery_offer_enabled = False
    assert delivery_offer.button(chat, info, 'en') is None
    config.delivery_offer_enabled = True
    outbox.enqueue_user_rec({'action': 'rec', 'user_id': chat, 'func_params': {
        'link': 'https://example.org/%d.mp3' % chat, 'chat_ids': {chat: {}}, 'utglangs': {chat: 'en'},
        'bitratestg': {chat: None}, 'podcastInfo': info, 'with_status_message': False}})
    with patch.object(send_record_helper, 'get_file_size_HTTP', return_value=12345):
        delivered = user.deliver()
    assert not delivered.errors, delivered.errors
    audio = next(m for m in delivered.new if m.kind == 'audio')
    assert 'Next episode' in audio.button_texts()[0] and '$1' in audio.button_texts()[-1], audio.button_texts()
    assert delivery_offer.button(chat, info, 'en') is None, 'no repeat offer after a delivered file'
    with patch.object(stars, 'create_subscription_link', return_value='https://t.me/example') as link:
        opened = user.tap('Auto-deliver', audio)
    assert not opened.errors and '60' in opened.texts[-1], opened.errors
    screen = opened.new[-1]
    actions = [json.loads(b['callback_data'])['tp'] for row in screen.buttons for b in row if b.get('callback_data')]
    assert actions == ['bs_stars_pay', 'bs_once', 'bs_trfs'], actions
    payload, amount = link.call_args.args[2:]
    assert len(payload.encode()) <= 128 and json.loads(payload)['v'] == 1
    assert stars.validate_precheckout_payload(payload, chat, 'XTR', amount)[0]
    conn.execute("UPDATE user_tariff_cs SET tariff_id = 3, time_left = 48 "
                 "WHERE uid = (SELECT id FROM users WHERE telegramId = ?)", (chat,))
    conn.commit()
    assert not stars.validate_precheckout_payload(payload, chat, 'XTR', amount)[0], 'another plan started'
    conn.execute("UPDATE user_tariff_cs SET tariff_id = 0, time_left = 0 "
                 "WHERE uid = (SELECT id FROM users WHERE telegramId = ?)", (chat,))
    conn.commit()
    if recurring:
        assert stars.process_successful_payment(chat, 'XTR', amount, payload, 'first-sim', recurring='first')
        assert not stars.process_successful_payment(chat, 'XTR', amount, payload, 'first-sim', recurring='first')
    else:
        assert not user.tap('One-time', screen).errors
        paid = user.pay()
        assert not paid.errors and not paid.notes, paid.notes
    rights = entitlements.of(chat)
    assert rights.paid and rights.level == 1
    events = conn.execute("SELECT kind,ref FROM usage_events WHERE user_id = ? AND kind LIKE 'delivery_%' "
                          "ORDER BY id", (chat,)).fetchall()
    expected = ['delivery_offer', 'delivery_tap', 'delivery_subscription']
    if not recurring:
        expected.append('delivery_invoice')
    assert [k for k, _ in events] == expected + ['delivery_activated'], events
    assert events[-1][1] == events[-2][1], events
    from app.admin_web.product import _delivery_offer
    conn.row_factory = sqlite3.Row
    now = time.time()
    stats = _delivery_offer(conn, now - 86400, now)
    assert stats == dict(shown=1, matured=0, tapped=1, invoiced=1, activated=1, matured_paid=0,
                         refunds=0, subscriptions=int(recurring), one_time=int(not recurring), revenue_usd=1), stats
    conn.execute("INSERT INTO usage_events(at,user_id,kind,ref) SELECT at,user_id,kind,ref FROM usage_events "
                 "WHERE kind IN ('delivery_tap','delivery_invoice','delivery_subscription')")
    conn.execute("UPDATE payment_history SET charged = 90 WHERE status = 'paid'")
    later = _delivery_offer(conn, now - 86400, now + 8 * 86400)
    assert later['matured'] == later['matured_paid'] == 1 and later['revenue_usd'] == 0.9, later
    conn.execute("UPDATE payment_history SET status = 'refunded'")
    refunded = _delivery_offer(conn, now - 86400, now)
    assert refunded['refunds'] == 1 and refunded['activated'] == refunded['revenue_usd'] == 0, refunded
    conn.execute("DELETE FROM usage_events WHERE user_id = ?", (chat,))
    conn.commit()
    conn.close()
    print('ok  delivery to paid Bronze', 'subscription' if recurring else 'one-time')


if __name__ == '__main__':
    run()
