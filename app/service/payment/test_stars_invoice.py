# -*- coding: utf-8 -*-
"""Stars invoices: prepaid months of Relay charge the discounted price and
credit the full one, once per charge; a payload cannot pick its own discount;
top-up invoices sent before bundles existed still pass; the win-back offer
is billed only to a user it was sent to, closes at the pre-checkout once
spent, and a payment that went through is credited whatever happened since.
A payment turns on the plan it was for when no plan runs (a running one is
only topped up); prepaid months and the offer are not sold to a running
Bronze or Silver, neither at the invoice nor at the pre-checkout (a switch in
between), and the longest bundle is one tap from /subscription. The end of a
trial opens the offer; payment_history keeps what a payment charged. A pack of
episodes is billed as sold now and credited once, with no balance or plan.

Needs the bot's requirements (starsPaymentModule imports telebot).
Run from the repo root: python app/service/payment/test_stars_invoice.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import types
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.payment.offers import bundle_discount, charged_cents  # noqa: E402

RATE = 1300
TARIFFS = [{'id': 1, 'level': 1, 'price': 50, 'notify_count': 30, 'compression': 0,
            'channel_control': 0},
           {'id': 3, 'level': 3, 'price': 500, 'notify_count': -1, 'compression': 0,
            'channel_control': 1}]


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


class _TariffsDB:
    subscription = None  # the payer's user_tariff_cs row

    def __init__(self, _path):
        pass

    def getTariffs(self, channel_control=None):
        return TARIFFS

    def getUserSubscriptionByTg(self, _chat_id):
        return self.subscription

    def getTariffById(self, tariff_id):
        return next((tariff for tariff in TARIFFS if tariff['id'] == tariff_id), None)

    def close(self):
        pass


def _invoice(stars, chat_id, callback):
    sent = []
    data = {'chat_id': chat_id, 'language_code': 'en', 'message': None,
            'callback': types.SimpleNamespace(data=json.dumps(callback)),
            'united_data': {k: v for k, v in callback.items() if k != 'tp'}}
    with patch.object(stars, 'SQLighter', _TariffsDB), \
            patch.object(stars, 'get_invoice_stars_withdraw_rate_x1000', lambda: RATE), \
            patch.object(stars, 'notify', lambda *a, **kw: None), \
            patch.object(stars.bot, 'send_invoice', lambda *a, **kw: sent.append(a)):
        stars.send_invoice(data)
    return sent


def pricing():
    _assert_eq(bundle_discount(1), 0, "one month is a plain top-up")
    _assert_eq(bundle_discount(5), None, "months that are not sold have no price")
    _assert_eq(charged_cents(3000, 15), 2550, "6 months at 15% off")
    _assert_eq(charged_cents(1001, 10), 901, "the discounted charge rounds up to a cent")


def _terms_open(stars):
    """No plan running: every plan's terms are open (plan_terms_open reads a real database)."""
    return patch.object(stars.purchase, 'plan_terms_open', lambda *_a, **_kw: True)


def bundle_invoice(stars):
    with _terms_open(stars):
        _bundle_invoice(stars)


def _bundle_invoice(stars):
    sent = _invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 3, 'm': 6})
    payload = json.loads(sent[0][3])
    _assert_eq((payload['b'], payload['m'], payload['d']), (3000, 6, 15),
               "6 months credit 6 prices, with the bundle's discount")
    _assert_eq(payload['s'], stars.stars_for_balance(2550, RATE), "and charge the discounted price")
    _assert_eq(sent[0][6][0].amount, payload['s'], "the invoice asks exactly that")
    _assert(stars.validate_precheckout_payload(sent[0][3], 601, 'XTR', payload['s'])[0],
            "the bundle passes the pre-checkout")
    bronze_months = _invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 1, 'm': 6})
    bronze_payload = json.loads(bronze_months[0][3])
    _assert_eq((bronze_payload['b'], bronze_payload['m'], bronze_payload['d'], bronze_payload['v']),
               (300, 6, 15, 1), "every plan has prepaid months: 6 of Bronze credit 6 Bronze prices, 15% off")
    _assert_eq(bronze_payload['s'], stars.stars_for_balance(255, RATE), "and charge 85% of them")
    _assert_eq(_invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 1, 'o': 'wb'}), [],
               "the win-back offer is Relay's only")
    _assert_eq(_invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 3, 'm': 5}), [],
               "months that are not sold get no invoice")
    _assert_eq(payload['v'], 3, "the invoice names the plan it is for")
    bronze = {'tariff_id': 1, 'balance': 0, 'time_left': 100, 'notify_count': 30}
    with patch.object(_TariffsDB, 'subscription', bronze):
        _assert_eq(_invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 3, 'm': 12}), [],
                   "a running Bronze is not sold Relay's months (it would renew Bronze)")
        _assert_eq(len(_invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 1, 'm': 12})), 1,
                   "but is sold its own months")
        _assert_eq(len(_invoice(stars, 601, {'tp': 'bs_stars_pay', 'v': 3})), 1,
                   "but can top up as before")


def precheckout(stars):
    with _terms_open(stars):
        _precheckout(stars)


def _precheckout(stars):
    forged = stars.create_payload(602, 3000, stars.stars_to_charge(3000, RATE, 60), RATE, 6, 60)
    _assert_eq(stars.validate_precheckout_payload(forged, 602, 'XTR', json.loads(forged)['s']),
               (False, "Invalid payment offer"), "a payload cannot choose its own discount")
    legacy = json.dumps({'t': 602, 'b': 500, 's': stars.stars_for_balance(500, RATE),
                         'r': RATE, 'p': 'old'})
    _assert(stars.validate_precheckout_payload(legacy, 602, 'XTR', json.loads(legacy)['s'])[0],
            "an invoice sent before bundles still passes")
    _assert_eq('m' in json.loads(stars.create_payload(602, 500, 385, RATE)), False,
               "a plain top-up keeps the old payload")
    sold = stars.create_payload(602, 3000, stars.stars_to_charge(3000, RATE, 15), RATE, 6, 15)
    with patch.object(stars.purchase, 'offer_discount', lambda *_: 20):
        _assert_eq(stars.validate_precheckout_payload(sold, 602, 'XTR', json.loads(sold)['s'])[0],
                   False, "after a discount change an old invoice is refused before payment")
        _assert_eq(stars.validate_payment_payload(sold, 602, 'XTR', json.loads(sold)['s']),
                   (True, None), "but one already paid is credited as it was sold")


def _temp_db():
    from db.sqliteAdapter import SQLighter
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, telegramId INTEGER UNIQUE,
            lang TEXT, ref_id INTEGER, bitrate INTEGER);
        CREATE TABLE tariffs (id INTEGER PRIMARY KEY, level INTEGER, price INTEGER,
            notify_count INTEGER, compression INTEGER, channel_control INTEGER);
        CREATE TABLE user_tariff_cs (id INTEGER PRIMARY KEY, uid INTEGER, tariff_id INTEGER,
            balance INTEGER, notify_count INTEGER, time_left INTEGER);
        CREATE TABLE payment_history (id INTEGER PRIMARY KEY, user_id INTEGER,
            service_type TEXT, invoice_id TEXT, invoice_hash TEXT, status TEXT,
            amount INTEGER, datetime TEXT);
        INSERT INTO tariffs VALUES (1, 1, 50, 30, 0, 0), (3, 3, 500, -1, 0, 1);
    """)
    conn.commit()
    conn.close()
    db = SQLighter(path)
    db.register_new_user(603, 'en')
    db.subscribeUserToTariffByTg(603, 3, 0, 0, -1)  # the Relay trial has ended
    db.close()
    return path


def _pay(stars, path, chat_id, payload, charge):
    with patch.object(stars.config, 'db_path', path), \
            patch.object(stars, 'outer_sender', lambda *a, **kw: True), \
            patch.object(stars, 'award_referrer_for_payment', lambda _tg: (None, None)):
        return stars.process_successful_payment(
            chat_id, 'XTR', json.loads(payload)['s'], payload, charge)


def plan_turns_on(stars):
    from db.sqliteAdapter import SQLighter
    path = _temp_db()
    db = SQLighter(path)
    try:
        for tg in (611, 612, 613, 614, 615):
            db.register_new_user(tg, 'en')
        db.subscribeUserToTariffByTg(612, 1, 0, 0, 0)      # Bronze has ended
        db.subscribeUserToTariffByTg(613, 1, 0, 100, 30)   # Bronze runs
        db.subscribeUserToTariffByTg(615, 0, 400, 720, 0)  # no plan, days and money from before
    finally:
        db.close()
    relay = stars.stars_for_balance(500, RATE)
    try:
        _pay(stars, path, 611, stars.create_payload(611, 500, relay, RATE, plan_id=3), 'c-611')
        _pay(stars, path, 612, stars.create_payload(612, 500, relay, RATE, plan_id=3), 'c-612')
        _pay(stars, path, 613, stars.create_payload(613, 500, relay, RATE, plan_id=3), 'c-613')
        legacy = json.dumps({'t': 614, 'b': 500, 's': relay, 'r': RATE, 'p': 'old'})
        _pay(stars, path, 614, legacy, 'c-614')
        _pay(stars, path, 615, stars.create_payload(615, 50, stars.stars_for_balance(50, RATE),
                                                    RATE, plan_id=1), 'c-615')
        db = SQLighter(path)
        try:
            plans = {tg: db.getUserSubscriptionByTg(tg) for tg in (611, 612, 613, 614, 615)}
        finally:
            db.close()
        state = {tg: (p['tariff_id'], p['time_left'], p['balance']) for tg, p in plans.items()}
        period = stars.config.tariff_period
        _assert_eq(state[611], (3, period, 0), "a free user who paid for Relay has Relay on")
        _assert_eq(state[612], (3, period, 0), "an ended Bronze paid for Relay switches to Relay")
        _assert_eq(state[613], (1, 100, 500), "a running Bronze is only topped up")
        _assert_eq(state[614], (0, 0, 500), "an invoice from before keeps the old top-up")
        _assert_eq(state[615], (1, period, 400),
                   "days on no plan are not a running plan: Bronze's invoice turns Bronze on")
    finally:
        os.remove(path)


def old_price_invoice(stars):
    """An invoice sent before a price rise and paid after it still turns its plan on."""
    from db.sqliteAdapter import SQLighter
    path = _temp_db()
    db = SQLighter(path)
    try:
        for tg in (621, 622, 623):
            db.register_new_user(tg, 'en')
        db.subscribeUserToTariffByTg(623, 1, 0, 100, 30)   # Bronze runs
    finally:
        db.close()
    old = stars.stars_for_balance(50, RATE)
    old_invoices = {tg: stars.create_payload(tg, 50, old, RATE, plan_id=1) for tg in (621, 623)}
    conn = sqlite3.connect(path)
    conn.execute("UPDATE tariffs SET price = 100 WHERE id = 1")   # Bronze: 50 -> 100 cents
    conn.commit()
    conn.close()
    new_invoice = stars.create_payload(622, 100, stars.stars_for_balance(100, RATE), RATE, plan_id=1)
    try:
        _pay(stars, path, 621, old_invoices[621], 'c-621')
        _pay(stars, path, 622, new_invoice, 'c-622')
        _pay(stars, path, 623, old_invoices[623], 'c-623')
        db = SQLighter(path)
        try:
            state = {tg: (p['tariff_id'], p['time_left'], p['balance'])
                     for tg, p in ((tg, db.getUserSubscriptionByTg(tg)) for tg in (621, 622, 623))}
        finally:
            db.close()
        period = stars.config.tariff_period
        _assert_eq(state[621], (1, period, 0), "an invoice sold at 50 turns Bronze on after it costs 100")
        _assert_eq(state[622], (1, period, 0), "an invoice at the new price turns it on as before")
        _assert_eq(state[623], (1, 100, 50), "a running plan is only topped up, whatever the invoice said")
    finally:
        os.remove(path)


def credit_once(stars):
    from db.sqliteAdapter import SQLighter
    path = _temp_db()
    try:
        s = stars.stars_to_charge(3000, RATE, 15)
        payload = stars.create_payload(603, 3000, s, RATE, 6, 15)
        with patch.object(stars.config, 'db_path', path), \
                patch.object(stars, 'outer_sender', lambda *a, **kw: True), \
                patch.object(stars, 'award_referrer_for_payment', lambda _tg: (None, None)):
            first = stars.process_successful_payment(603, 'XTR', s, payload, 'charge-1')
            again = stars.process_successful_payment(603, 'XTR', s, payload, 'charge-1')
        db = SQLighter(path)
        try:
            plan = db.getUserSubscriptionByTg(603)
        finally:
            db.close()
        _assert_eq((first, again), (True, False), "a charge is applied once, a redelivery is not")
        _assert_eq(sqlite3.connect(path).execute("SELECT amount, charged FROM payment_history").fetchall(),
                   [(3000, 2550)], "the payment credits 6 months and keeps what it charged: the revenue")
        _assert_eq((plan['tariff_id'], plan['time_left'], plan['balance']),
                   (3, stars.config.tariff_period, 2500),
                   "Relay renews at once and 5 more months stay on the balance")
    finally:
        os.remove(path)


def winback_offer(stars):
    from db import winback
    from db.sqliteAdapter import SQLighter
    from app.service.payment import offers
    path = _temp_db()
    try:
        with patch.object(offers, 'db_path', path), patch.object(winback, 'db_path', path):
            _assert_eq(_invoice(stars, 603, {'tp': 'bs_stars_pay', 'o': 'wb'}), [],
                       "no offer invoice for a user who was not sent the offer")
            winback.start(603, now=0)
            winback.claim(603, 0)  # the first win-back message went out
            sent = _invoice(stars, 603, {'tp': 'bs_stars_pay', 'o': 'wb'})
            payload = json.loads(sent[0][3])
            _assert_eq((payload['b'], payload['m'], payload['d'], payload['o']), (500, 1, 30, 'wb'),
                       "the offer credits one month of Relay at 30% off")
            _assert_eq(payload['s'], stars.stars_for_balance(350, RATE), "and charges 70%")
            _assert(stars.validate_precheckout_payload(sent[0][3], 603, 'XTR', payload['s'])[0],
                    "an open offer passes the pre-checkout")
            with patch.object(stars.config, 'db_path', path), \
                    patch.object(stars, 'outer_sender', lambda *a, **kw: True), \
                    patch.object(stars, 'award_referrer_for_payment', lambda _tg: (None, None)):
                _assert_eq(stars.process_successful_payment(
                    603, 'XTR', payload['s'], sent[0][3], 'charge-wb-1'), True, "the offer is paid")
                _assert_eq(stars.validate_precheckout_payload(
                    sent[0][3], 603, 'XTR', payload['s']),
                    (False, "Offer is no longer available"), "a spent offer closes at the pre-checkout")
                _assert_eq(stars.process_successful_payment(
                    603, 'XTR', payload['s'], sent[0][3], 'charge-wb-2'), True,
                    "a second payment that got through anyway is still credited")
            db = SQLighter(path)
            try:
                _assert_eq(db.get_user_flag(603, offers.WINBACK_OFFER_FLAG), 1,
                           "the offer is spent with the payment that used it")
                _assert_eq(db.getUserSubscriptionByTg(603)['balance'], 500,
                           "both payments credited: Relay renewed and a month on the balance")
                _assert_eq(db.connection.execute("SELECT amount, charged FROM payment_history").fetchall()[0][:],
                           (500, 350), "a month credited, 70% of it charged")
            finally:
                db.close()
    finally:
        os.remove(path)


def relay_terms(stars):
    """Relay's terms (the offer, prepaid months) meet a Relay plan or none: not a running
    Bronze, whose balance would renew Bronze with them, even after the invoice was sent.
    The end of a trial opens the offer without a win-back schedule."""
    from db import winback
    from db.sqliteAdapter import SQLighter
    from app.service.payment import offers
    path = _temp_db()
    db = SQLighter(path)
    try:
        for tg in (631, 632):
            db.register_new_user(tg, 'en')
        db.subscribeUserToTariffByTg(631, 3, 0, 0, -1)   # the Relay trial has ended
        db.subscribeUserToTariffByTg(632, 3, 0, 60, -1)  # the Relay trial ends in 2.5 days (D-3)
    finally:
        db.close()
    try:
        with patch.object(offers, 'db_path', path), patch.object(winback, 'db_path', path):
            offers.mark_offer_sent(631)
            offers.mark_offer_sent(632)
            sent = _invoice(stars, 631, {'tp': 'bs_stars_pay', 'o': 'wb', 's': 'po'})
            _assert_eq(len(sent), 1, "the plan-off notice opened the offer: its invoice is sent, no schedule needed")
            offer = sent[0][3]
            months = stars.create_payload(631, 6000, stars.stars_to_charge(6000, RATE, 25), RATE, 12, 25, plan_id=3)
            terms = {'offer': (offer, json.loads(offer)['s']), 'months': (months, json.loads(months)['s'])}
            for what, (payload, amount) in terms.items():
                _assert(stars.validate_precheckout_payload(payload, 631, 'XTR', amount)[0],
                        "%s: no plan running, Relay's terms pass the pre-checkout" % what)
            d3 = _invoice(stars, 632, {'tp': 'bs_stars_pay', 'o': 'wb', 's': 'd3'})
            _assert(stars.validate_precheckout_payload(d3[0][3], 632, 'XTR', json.loads(d3[0][3])['s'])[0],
                    "a Relay trial still running (D-3) may take the offer: Relay renews from it")
            db = SQLighter(path)
            try:
                db.subscribeUserToTariffByTg(631, 1, 0, 100, 30)  # switched to Bronze after the invoice
            finally:
                db.close()
            for what, (payload, amount) in terms.items():
                _assert_eq(stars.validate_precheckout_payload(payload, 631, 'XTR', amount),
                           (False, "Another plan is running"),
                           "%s: refused at the pre-checkout once Bronze runs (Bronze would get it)" % what)
            own = stars.create_payload(631, 600, stars.stars_to_charge(600, RATE, 25), RATE, 12, 25, plan_id=1)
            _assert(stars.validate_precheckout_payload(own, 631, 'XTR', json.loads(own)['s'])[0],
                    "a running Bronze may take Bronze's own months")
            db = SQLighter(path)
            try:
                db.subscribeUserToTariffByTg(631, 3, 0, 100, -1)  # and now Relay runs
            finally:
                db.close()
            _assert_eq(stars.validate_precheckout_payload(own, 631, 'XTR', json.loads(own)['s']),
                       (False, "Another plan is running"), "Bronze's months are refused once Relay runs")
            db = SQLighter(path)
            try:
                db.subscribeUserToTariffByTg(631, 1, 0, 100, 30)
            finally:
                db.close()
            plain = stars.create_payload(631, 500, stars.stars_for_balance(500, RATE), RATE, plan_id=3)
            _assert(stars.validate_precheckout_payload(plain, 631, 'XTR', json.loads(plain)['s'])[0],
                    "a plain top-up of Relay's price still passes: it tops Bronze up, as before")
            bronze = {'tariff_id': 1, 'balance': 0, 'time_left': 100, 'notify_count': 30}
            with patch.object(_TariffsDB, 'subscription', bronze):
                _assert_eq(_invoice(stars, 631, {'tp': 'bs_stars_pay', 'o': 'wb'}), [],
                           "and a running Bronze is not sent the offer's invoice")
    finally:
        os.remove(path)


def page_rows(stars):
    from app.service.payment import paymentModule

    def months(tariff_id, level, time_left):
        """{plan id: months} on the page of prepaid months of a user on that plan."""
        page = stars.bundles_message('en', level, tariff_id > 0 and time_left > 0, RATE)
        found = {}
        for row in page['reply_markup']:
            for button in row:
                data = button.get('callback_data') or {}
                if data.get('m'):
                    found.setdefault(data['v'], []).append(data['m'])
        return found

    def stars_page(tariff_id, level, time_left):
        markup = stars.get_sub_message('en', tariff_id, level, 0, 0, time_left, 0, RATE)['markup']
        return [button['callback_data'] for row in markup for button in row if button.get('callback_data')]

    def main_page(level, time_left):
        """The one-time payment page (bs_once) of a user on that plan."""
        sent = []
        tariff = {'id': level, 'level': level, 'price': 500}
        with patch.object(paymentModule, 'get_tariff_params_by_tg', lambda _c, **_kw: (tariff, 0, time_left, 0)), \
                patch.object(paymentModule, 'render_messages', lambda _c, msgs: sent.append(msgs[0])):
            paymentModule.open_once_page({'chat_id': 1, 'language_code': 'en'})
        return [row[0]['callback_data'] for row in sent[0]['reply_markup']
                if row[0].get('callback_data', {}).get('m')]
    every = {3: [3, 6, 12], 1: [3, 6, 12]}
    with patch.object(stars, 'SQLighter', _TariffsDB):
        _assert_eq(months(0, 0, 0), every, "no plan running: every plan's months, Relay first")
        _assert_eq(months(1, 1, 0), every, "a Bronze that has ended: the same")
        _assert_eq(months(3, 3, 100), {3: [3, 6, 12]}, "a running Relay: its own months")
        _assert_eq(months(1, 1, 100), {1: [3, 6, 12]}, "a running Bronze: its own months, not Relay's")
        _assert({'tp': 'bs_long'} in stars_page(0, 0, 0) and {'tp': 'bs_long'} in stars_page(1, 1, 100)
                and not any(data.get('m') for data in stars_page(0, 0, 0)),
                "the Stars page: one button to the months, not a row per bundle")
    _assert_eq(main_page(0, 0), [], "the one-time page bills no bundle itself")
    with patch.object(stars, 'SQLighter', _TariffsDB):
        page = stars.bundles_message('en', 0, False, RATE)['text']
        running = stars.bundles_message('en', 1, True, RATE)['text']
    _assert('3 mo: $13.50 (%d ⭐), you save $1.50' % stars.stars_to_charge(1500, RATE, 10) in page
            and '12 mo: $45 (%d ⭐), you save $15' % stars.stars_to_charge(6000, RATE, 25) in page,
            "each term in dollars with its Stars and what it saves")
    _assert('Relay' in running.split('change plan first')[0] and 'renew' in running and 'Bronze' in running,
            "a running plan is told which plans' months need a switch, and why")

    def once_rows(level, time_left):
        sent = []
        tariff = {'id': level, 'level': level, 'price': 500}
        with patch.object(paymentModule, 'get_tariff_params_by_tg', lambda _c, **_kw: (tariff, 0, time_left, 0)), \
                patch.object(paymentModule, 'render_messages', lambda _c, msgs: sent.append(msgs[0])):
            paymentModule.open_once_page({'chat_id': 1, 'language_code': 'en'})
        return [row[0].get('callback_data') for row in sent[0]['reply_markup']]
    _assert({'tp': 'bs_long'} in once_rows(0, 0) and {'tp': 'bs_long'} in once_rows(1, 100),
            "it opens the months, for a running Bronze too (its own)")


def bundle_take_back(stars):
    """Leaving a plan before its prepaid months are used takes back the discount on the months still
    on the balance, to the cent and once: what stays is what was paid for those months. It never
    takes more than the months the balance holds, nor for a month the tick may already have renewed;
    a refund of the bundle afterwards takes back only what is left of it."""
    import datetime
    from app.service.payment import offers
    from db import payments, stars_refund
    from db.sqliteAdapter import SQLighter
    path = _temp_db()
    now = datetime.datetime(2026, 11, 8, 12, 0, 0)
    db = SQLighter(path)
    try:
        for tg in range(651, 667):
            db.register_new_user(tg, 'en')
    finally:
        db.close()

    def paid(tg, amount, charged, hours_ago, status='paid', service='telegramStars'):
        conn = sqlite3.connect(path)
        try:
            payments.ensure_charged_column(conn)
            uid = conn.execute("SELECT id FROM users WHERE telegramId = ?", (tg,)).fetchone()[0]
            charge = 'c-%d-%s-%d' % (tg, hours_ago, amount)
            conn.execute(
                "INSERT INTO payment_history (user_id, service_type, invoice_id, status, amount, charged, datetime) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (uid, service, charge, status, amount, charged,
                 str(now - datetime.timedelta(hours=hours_ago))))
            conn.commit()
        finally:
            conn.close()
        return charge

    def back(tg, price, balance):
        return offers.bundle_discount_back(tg, price, balance, now=now, database=path)[0]

    # Relay $5, 12 months 25% off: $60 credited, $45 charged, $1.25 off each month
    _assert_eq((charged_cents(6000, 25), charged_cents(3000, 15), charged_cents(1500, 10)), (4500, 2550, 1350),
               "the bundles' charges")
    paid(651, 6000, 4500, 960)
    _assert_eq(back(651, 500, 5000), 1250, "40 days in: 2 months used, 10 on the balance, 10 x $1.25 back")
    _assert_eq(5000 - 1250, 10 * 4500 // 12, "what stays is what was paid for those 10 months")
    paid(652, 6000, 4500, 718)
    _assert_eq(back(652, 500, 5500), 11 * 125, "718 h in: the first month runs, 11 on the balance")
    paid(653, 6000, 4500, 719.5)
    _assert_eq(back(653, 500, 5500), 10 * 125,
               "719.5 h in, the renewal may be due: counted as renewed (less taken, never more)")
    paid(654, 6000, 4500, 960)
    _assert_eq(back(654, 500, 1200), 2 * 125, "never more months than the balance holds")
    paid(655, 6000, 4500, 960)
    _assert_eq(back(655, 500, 9000), 1250, "a top-up on top is not a bundle: still 10 months")
    paid(656, 3000, 2550, 240)
    _assert_eq(back(656, 500, 2500), 5 * 450 // 6, "6 months 15% off, 10 days in: 5 months of $0.75")
    paid(657, 500, 350, 10)
    _assert_eq(back(657, 500, 0), 0, "the win-back month is no bundle")
    paid(658, 6000, 4500, 960, status='refunded')
    _assert_eq(back(658, 500, 5000), 0, "a refunded bundle is not taken back again")
    paid(659, 6000, 4500, 12 * 720)
    _assert_eq(back(659, 500, 0), 0, "a bundle used up: nothing")
    paid(660, 150, 135, 0)
    _assert_eq(back(660, 50, 100), 2 * 15 // 3, "Bronze's 3 months at 10%, just bought: 2 months on the balance")
    paid(661, 6000, 4500, 960)
    paid(661, 1500, 1350, 100)
    taken = back(661, 500, 6500)
    _assert_eq(taken, 1250 + 2 * 50, "two bundles: each by its own clock")
    _assert(taken <= 10 * 125 + 3 * 50, "never more than the discount truly left (the second's 3 months)")
    _assert_eq(back(662, 500, 5000), 0, "no bundle: nothing")
    paid(663, 6000, 4545, 960)
    _assert_eq(back(663, 500, 5000), 0, "a charge no bundle gives (another discount): not taken")
    paid(665, 6000, 4500, 960, service='cryptoBot')
    _assert_eq(back(665, 500, 5000), 1250, "a bundle paid through CryptoBot is taken back the same way")
    paid(666, 500, None, 10, service='robokassa')
    _assert_eq(back(666, 500, 500), 0, "a payment with no charge beside it (Robokassa, Patreon) is no bundle")

    cents, settle = offers.bundle_discount_back(651, 500, 5000, now=now, database=path)
    offers.settle_bundles(settle, database=path)
    _assert_eq(back(651, 500, 3750), 0, "taken back once: a second switch takes nothing")

    charge = paid(664, 6000, 4500, 960)
    cents, settle = offers.bundle_discount_back(664, 500, 5000, now=now, database=path)
    offers.settle_bundles(settle, database=path)
    db = SQLighter(path)
    try:
        db.subscribeUserToTariffByTg(664, 1, 5000 - cents, 400, 30)
    finally:
        db.close()
    refund = stars_refund.apply_refund(charge, database=path)
    _assert_eq(refund['amount'], 6000 - 1250, "a refund afterwards takes what is left of the bundle, not the discount twice")
    os.remove(path)


def subscription(stars):
    """Relay by a Stars subscription: an invoice link Telegram charges every 30 days;
    each charge is credited once, the first turns Relay on past the next charge."""
    import time
    from db.sqliteAdapter import SQLighter
    from app.service.payment import stars_subscription as sub
    path = _temp_db()
    links, messages, toasts = [], [], []

    def offer(chat_id, subscription_row=None, plan=None):
        data = {'chat_id': chat_id, 'language_code': 'en', 'message': None,
                'callback': types.SimpleNamespace(data='{"tp": "bs_stars_sub"}'),
                'united_data': {} if plan is None else {'v': plan}}
        del links[:], messages[:], toasts[:]
        with patch.object(stars, 'SQLighter', _TariffsDB), \
                patch.object(_TariffsDB, 'subscription', subscription_row), \
                patch.object(stars, 'get_invoice_stars_withdraw_rate_x1000', lambda: RATE), \
                patch.object(stars, 'notify', lambda _c, _m, text, **kw: toasts.append(text)), \
                patch.object(stars.apihelper, '_make_request',
                             lambda _token, method_name, method=None, **kw: links.append((method_name, kw['params'])) or 'https://t.me/$sub'), \
                patch.object(stars, 'outer_sender', lambda chat, msgs: messages.append(msgs[0])), \
                patch.object(sub, 'db_path', path):
            stars.send_subscription_offer(data)

    try:
        offer(603)
        method, params = links[0]
        payload = stars.parse_payload(params['payload'])
        _assert_eq((method, params['subscription_period'], params['currency']), ('createInvoiceLink', 2592000, 'XTR'),
                   "a subscription is an invoice link charged every 30 days")
        _assert_eq((payload['u'], payload['v'], payload['b'], payload['m']), (1, 3, 500, 1),
                   "for one month of Relay")
        _assert_eq(json.loads(params['prices'])[0]['amount'], payload['s'], "at the price the payload names")
        _assert_eq(messages[0]['reply_markup'][0][0]['url'], 'https://t.me/$sub', "the offer carries the link")
        _assert(stars.validate_precheckout_payload(params['payload'], 603, 'XTR', payload['s'])[0],
                "the first charge passes the pre-checkout")
        bronze = {'tariff_id': 1, 'balance': 0, 'time_left': 100, 'notify_count': 30}
        offer(603, bronze, plan=3)
        _assert_eq(links, [], "a running Bronze is not sold Relay's subscription (it would renew Bronze)")
        offer(603, bronze)
        _assert_eq(stars.parse_payload(links[0][1]['payload'])['v'], 1,
                   "without a plan on the button: the user's own plan, Bronze")
        offer(603, plan=1)
        _assert_eq((stars.parse_payload(links[0][1]['payload'])['v'], json.loads(links[0][1]['prices'])[0]['amount']),
                   (1, stars.stars_for_balance(50, RATE)), "every plan has its subscription, at its price")
        forged = stars.create_payload(603, 3000, stars.stars_to_charge(3000, RATE, 15), RATE, 6, 15,
                                      plan_id=3, subscription=True)
        _assert_eq(stars.validate_payment_payload(forged, 603, 'XTR', json.loads(forged)['s']),
                   (False, "Invalid subscription"), "a subscription is one month, no discount")

        until = time.time() + 30 * 86400
        with patch.object(stars.config, 'db_path', path), patch.object(sub, 'db_path', path), \
                patch.object(stars, 'outer_sender', lambda *a, **kw: True), \
                patch.object(stars, 'award_referrer_for_payment', lambda _tg: (None, None)):
            first = stars.process_successful_payment(
                603, 'XTR', payload['s'], params['payload'], 'sub-1', recurring='first', subscription_until=until)
            db = SQLighter(path)
            plan = db.getUserSubscriptionByTg(603)
            db.close()
            _assert_eq((first, plan['tariff_id'], plan['time_left'], plan['balance']),
                       (True, 3, stars.config.tariff_period + sub.GRACE_HOURS, 0),
                       "the first charge turns Relay on until a day after the next charge")
            _assert(sub.active(603, database=path), "the subscription is running")
            _assert(stars.validate_precheckout_payload(params['payload'], 603, 'XTR', payload['s'])[0],
                    "a renewal (the running subscription's payload) passes a pre-checkout, if Telegram asks one")
            other = stars.create_payload(603, 500, payload['s'], RATE, plan_id=3, subscription=True)
            _assert_eq(stars.validate_precheckout_payload(other, 603, 'XTR', payload['s']),
                       (False, "Subscription is already active"), "a second subscription is refused before payment")
            offer(603)
            _assert_eq((links, toasts), ([], [stars.get_message('starsSubActive', 'en')]), "and not offered")
            renewal = stars.process_successful_payment(
                603, 'XTR', payload['s'], params['payload'], 'sub-2', recurring='renewal',
                subscription_until=until + 30 * 86400)
            again = stars.process_successful_payment(
                603, 'XTR', payload['s'], params['payload'], 'sub-2', recurring='renewal',
                subscription_until=until + 30 * 86400)
            db = SQLighter(path)
            plan = db.getUserSubscriptionByTg(603)
            flags = json.loads(db.connection.execute("SELECT flags FROM users WHERE telegramId = 603").fetchone()[0])
            db.close()
            _assert_eq((renewal, again, plan['balance']), (True, False, 500),
                       "a renewal is credited once: the tick renews the plan from it")
            _assert_eq((flags[sub.FLAG_UNTIL], flags[sub.FLAG_CHARGE]), (int(until + 30 * 86400), 'sub-1'),
                       "the paid period moves on, the subscription keeps its first charge id")
            _assert_eq((flags[sub.FLAG_PLAN], flags[sub.FLAG_CENTS]), (3, 500), "and what a charge pays for")
            _assert(sub.covers(603, 3, 500, database=path), "it covers Relay at its price: no D-3")
            _assert(not sub.covers(603, 1, 100, database=path), "it does not cover another plan")
            _assert(not sub.covers(603, 3, 600, database=path), "nor Relay after a price rise")

        def recurring_page(chat_id):
            sent = []
            with patch.object(stars, 'SQLighter', _TariffsDB), patch.object(sub, 'db_path', path), \
                    patch.object(stars, 'get_stars_withdraw_rate_x1000', lambda: RATE), \
                    patch.object(stars, 'get_tariff_params_by_tg', lambda _c, **_kw: ({'id': 0, 'level': 0, 'price': 0}, 0, 0, 0)), \
                    patch.object(stars, 'render_messages', lambda _c, msgs: sent.append(msgs[0])):
                stars.open_recurring_page({'chat_id': chat_id, 'language_code': 'en'})
            return sent[0], [row[0].get('callback_data', {}) for row in sent[0]['reply_markup']]
        _page, rows = recurring_page(604)
        _assert_eq([row['tp'] + str(row.get('v', '')) for row in rows], ['bs_stars_sub3', 'bs_stars_sub1', 'bs_patr', 'bck'],
                   "the subscription page: every plan by Stars (Relay first), Patreon, back")
        page, rows = recurring_page(603)
        _assert_eq([row['tp'] for row in rows], ['bs_patr', 'bck'], "a subscriber sees no second subscription")
        _assert('next charge' in page['text'], "but when the next charge is")

        # the change-plan page switched the subscriber: the charges paid for the old plan
        edits = []

        def plan_change(new_plan, request=None):
            def make_request(_token, method_name, method=None, **kw):
                if request:
                    raise request
                edits.append((method_name, kw['params']))
                return True
            with patch.object(stars, 'SQLighter', _TariffsDB), patch.object(sub, 'db_path', path), \
                    patch.object(stars.apihelper, '_make_request', make_request):
                return stars.plan_change_notice(603, new_plan, 'en')
        relay = next(tariff for tariff in TARIFFS if tariff['id'] == 3)
        bronze_plan = next(tariff for tariff in TARIFFS if tariff['id'] == 1)
        _assert_eq(plan_change(relay), (None, []), "a change to the plan the subscription pays for: nothing")
        notice, rows = plan_change(bronze_plan, RuntimeError('Bad Request'))
        _assert_eq((notice, rows), (stars.get_message('starsSubCancelFailed', 'en'), []),
                   "a cancel Telegram refused: the user hears how to cancel it by hand")
        _assert(sub.active(603, database=path), "and the flags stay (the charges still come)")
        notice, rows = plan_change(bronze_plan)
        _assert_eq(edits, [('editUserStarSubscription',
                            {'user_id': 603, 'telegram_payment_charge_id': 'sub-1', 'is_canceled': True})],
                   "another plan: the subscription is canceled by its first charge id")
        _assert('Relay' in notice and 'canceled' in notice, "the user is told which one")
        _assert_eq(rows, [[{'text': stars.get_message('starsSubButton', 'en'),
                            'callback_data': {'tp': 'bs_stars_sub', 'v': 1}}]],
                   "and offered a subscription to the new plan")
        _assert(not sub.active(603, database=path) and not sub.second_subscription(603, 'other', database=path),
                "the canceled one is forgotten: a new one can be sold")
        _assert_eq(plan_change({'id': 0, 'price': 0}), (None, []), "nothing left to cancel")
    finally:
        os.remove(path)


def renewal_line(stars):
    """Money that covers the plan's price exactly renews it (the tick renews at >=): the payment's message
    said "not enough to renew" for a $5 payment on Relay."""
    from app.i18n.messages import get_message
    message = stars._payment_result_message(1, {'level': 3, 'price': 500},
                                            {'balance': 500, 'time_left': 100, 'notify_count': -1}, 'en')
    _assert(get_message('enough_to_prolongation', 'en') in message, "exactly the price is enough to renew")
    message = stars._payment_result_message(1, {'level': 3, 'price': 500},
                                            {'balance': 499, 'time_left': 100, 'notify_count': -1}, 'en')
    _assert(get_message('not_enough_to_prolongation', 'en') in message, "a cent short is not")


def click_pack(stars):
    """A pack of episodes (db/click_packs.py): its invoice bills the pack as config has it, the
    pre-checkout refuses one whose size or price changed, a payload cannot mix a pack with a plan's
    terms, and its payment is a pack once: no balance, no plan, no referral award."""
    from app.i18n.messages import get_message
    sent, said = [], []
    data = {'chat_id': 603, 'language_code': 'en', 'message': None, 'callback': None, 'united_data': {}}
    with patch.object(stars, 'get_invoice_stars_withdraw_rate_x1000', lambda: RATE), \
            patch.object(stars, 'notify', lambda *a, **kw: said.append(a[2])), \
            patch.object(stars.bot, 'send_invoice', lambda *a, **kw: sent.append(a)):
        with patch.object(stars.config, 'click_pack_episodes', 0):  # as config has it since 2026-12-26
            _assert(stars.send_pack_invoice(data) is False and not sent and said == [get_message('screenOutdated', 'en')],
                    "an old message's button once packs are not sold: no invoice, the screen is outdated")
        stars.send_pack_invoice(data)
    payload = json.loads(sent[0][3])
    episodes, cents = stars.config.click_pack_episodes, stars.config.click_pack_cents
    _assert_eq((payload['k'], payload['b'], payload['s']), (episodes, cents, stars.stars_for_balance(cents, RATE)),
               "the pack's invoice: its episodes, its price, its Stars")
    _assert(('+%d episodes' % episodes) in sent[0][1] and sent[0][5] == 'XTR', "titled with the episodes, in Stars")
    _assert(stars.validate_precheckout_payload(sent[0][3], 603, 'XTR', payload['s'])[0], "the pre-checkout lets it through")
    with patch.object(stars.config, 'click_pack_episodes', episodes + 10):
        _assert_eq(stars.validate_precheckout_payload(sent[0][3], 603, 'XTR', payload['s']),
                   (False, "Invalid payment offer"), "a pack sold before its size changed is refused before the money")
    mixed = stars.create_payload(603, cents, payload['s'], RATE, plan_id=3, pack=episodes)
    _assert_eq(stars.validate_payment_payload(mixed, 603, 'XTR', payload['s']), (False, "Invalid pack"),
               "a pack never carries a plan")

    path = _temp_db()
    try:
        def no_award(_tg):
            raise AssertionError("a pack must not award the inviter")
        messages = []
        with patch.object(stars.config, 'db_path', path), \
                patch.object(stars, 'outer_sender', lambda chat, msgs: messages.append(msgs[0])), \
                patch.object(stars, 'award_referrer_for_payment', no_award), \
                patch('db.click_packs.db_path', path), patch('app.core.sender.outbox.open_user_rec_links', lambda *_: set()):
            first = stars.process_successful_payment(603, 'XTR', payload['s'], sent[0][3], 'pack-charge-1')
            again = stars.process_successful_payment(603, 'XTR', payload['s'], sent[0][3], 'pack-charge-1')
        _assert_eq((first, again), (True, False), "a pack's charge is credited once")
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute("SELECT service_type, status, amount, charged FROM payment_history").fetchall()
            plan = conn.execute("SELECT tariff_id, balance, time_left FROM user_tariff_cs").fetchone()
        finally:
            conn.close()
        _assert_eq(rows, [('telegramStarsPack', 'paid', cents, cents)], "one pack payment: revenue, not a top-up")
        _assert_eq(plan, (3, 0, 0), "no balance and no plan: a pack is clicks, not days")
        _assert(('Left in your packs: %d' % episodes) in messages[0]['text'], "the payer hears how many episodes they have")
    finally:
        os.remove(path)


def main():
    pricing()
    from app.controller.builders.test_open_recs import import_builder
    if import_builder("podcastModule") is None:
        return
    from app.service.payment import starsPaymentModule as stars
    bundle_invoice(stars)
    precheckout(stars)
    credit_once(stars)
    plan_turns_on(stars)
    old_price_invoice(stars)
    winback_offer(stars)
    relay_terms(stars)
    page_rows(stars)
    bundle_take_back(stars)
    subscription(stars)
    with patch.object(stars.config, 'click_pack_episodes', 30):
        click_pack(stars)
    renewal_line(stars)
    print("all Stars invoice checks passed")


if __name__ == "__main__":
    main()
