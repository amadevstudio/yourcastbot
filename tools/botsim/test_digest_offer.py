"""The weekly digest offers the cheapest plan's files first: its line names that price, its first pay
row opens Bronze's page (subscription, one-time, the way to pay abroad, every plan), Relay's rows stay
under it, and the delivery pilot's funnel does not count the digest's taps."""
import json
import os
import sqlite3
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def run():
    from tools.botsim import sim
    sim.boot(network=False, ai='fake')
    try:
        walk(sim, 9201)
    finally:
        sim.shutdown()


def _data(button):
    data = button.get('callback_data')
    return json.loads(data) if isinstance(data, str) else (data or {})


def walk(sim, chat):
    import config
    from app.jobs import digest_watcher
    from app.service.payment import starsPaymentModule as stars
    from app.service.plan import entitlements
    from db import episodes, listening

    user = sim.BotSim(chat, 'en')
    assert not user.send('/start').errors
    conn = sqlite3.connect(config.db_path)
    conn.execute("INSERT OR IGNORE INTO channels(id, name) VALUES (17, 'A show')")
    conn.execute("INSERT INTO user_channel_cs(user_telegram_id,channel_id,notify) VALUES (?,17,1)", (chat,))
    conn.execute("UPDATE users SET nosub_digest_sent_at = '2026-01-01 00:00:00' WHERE telegramId = ?", (chat,))
    conn.commit()
    episodes.remember('Episode one', 'A show', {'tp': 'rec', 'id': 17, 'dh_n': 'abcdef_9'},
                       config.db_path, channel_id=17, latest_cursor='c')
    listening.flag_digest([chat], 17, 'c', config.db_path)

    result = []
    sent = user._observe('digest', lambda: result.append(digest_watcher.send_digest_to_user(chat)))
    assert result == [True], result
    assert not sent.errors, sent.errors
    digest = next(m for m in sent.new if 'New episodes' in (m.text or ''))
    assert 'from $1/mo' in digest.text and '$5/mo' not in digest.text, digest.text
    first_pay = [_data(row[0]) for row in digest.buttons][1]
    assert first_pay == {'tp': 'bs_stars_sub', 'v': 1, 's': 'd'}, first_pay
    actions = [_data(row[0])['tp'] for row in digest.buttons]
    assert actions[-3:] == ['bs_stars', 'bs_trfs', 'digestMute'], actions
    assert '$1' in digest.buttons[1][0]['text'], digest.buttons[1][0]['text']

    with patch.object(stars, 'create_subscription_link', return_value='https://t.me/example'):
        opened = user.tap('Auto-deliver', digest)
    assert not opened.errors and '60' in opened.texts[-1], opened.errors
    page = opened.new[-1]
    rows = [_data(b) for row in page.buttons for b in row if b.get('callback_data')]
    assert [r['tp'] for r in rows] == ['bs_stars_pay', 'bs_once', 'bs_trfs'], rows
    assert all(r.get('s') == 'd' for r in rows), 'the page says: digest'

    assert not user.tap('One-time', page).errors
    paid = user.pay()
    assert not paid.errors and not paid.notes, paid.notes
    rights = entitlements.of(chat)
    assert rights.paid and rights.level == 1, 'Bronze runs'
    pilot = conn.execute("SELECT COUNT(*) FROM usage_events WHERE user_id = ? AND kind LIKE 'delivery_%'",
                         (chat,)).fetchone()[0]
    assert pilot == 0, 'the delivery pilot counts its own button only'
    conn.close()
    print('ok  digest: the cheapest plan first, Bronze paid from its page')


if __name__ == '__main__':
    run()
