# -*- coding: utf-8 -*-
"""The page "Tariffs" in one table (plan_table.py): a column per kind of plan in order, the price
and what it brings, the budget, the worst month at the rates reckoned and made, the admin's edits
of profiles and rates in it.

Temporary file DB only. Run from the repo root:
python app/admin_web/test_plan_table.py
"""
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from app.admin_web import plan_table  # noqa: E402
from app.service.plan import features, rates  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print('ok  %s' % label)


def _close(got, expected, label):
    _assert(got is not None and abs(got - expected) < 1e-3, '%s = %s' % (label, got))


def _setup(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE tariffs (id INTEGER PRIMARY KEY, level INTEGER, price INTEGER, notify_count INTEGER,
                              compression INTEGER, channel_control INTEGER);
        INSERT INTO tariffs VALUES (1, 1, 100, 60, 0, 0), (2, 2, 200, 400, 1, 0), (3, 3, 500, -1, 1, 1);
    """)
    conn.commit()
    conn.close()


def _worst(column, reckoning):
    t = column['terms']
    call = reckoning['ai_call_usd']
    return (t['paid_hours'] * reckoning['ai_paid_transcribe_usd_hour']
            + (t['hours'] - t['paid_hours']) * reckoning['ai_transcribe_usd_hour'] + t['hours'] * call
            + t['questions'] * call + t['studio_minutes'] * reckoning['studio_tts_usd_minute'])


def test(path):
    _setup(path)
    table = plan_table.plan_table(path)
    cols = {c['name']: c for c in table['columns']}
    _assert([c['name'] for c in table['columns']][:2] == [features.NONE, features.TRIAL], 'no plan, then the trial')
    _assert([c['name'] for c in table['columns']][-1] == features.grant_key(features.CHANNELS), 'the grant last')
    relay = cols[features.level_key(3)]
    payout = config.payout_share['telegramStars']
    _close(relay['price_usd'], 5.0, "Relay's price from tariffs")
    _close(relay['net_usd'], 5 * payout, 'what it brings')
    _close(relay['cap_usd'], 5 * payout * config.ai_budget_share, 'its budget')
    _close(relay['cap_discount_usd'], 5 * payout * config.ai_budget_share * (1 - config.winback_offer_discount / 100.0),
           'its budget for a month paid at the discount')
    _assert(relay['tariff']['notify_count'] == -1 and relay['tariff']['channel_control'] == 1, "Relay's delivery")
    _assert(relay['terms']['questions'] == min(config.ai_questions_per_day[3] * 30, config.ai_questions_per_month[3]),
            'questions of the 30 days as the quota counts them')
    reckoning = rates.all_rates(path)
    _close(relay['worst_reckoned_usd'], _worst(relay, reckoning), 'the worst month at the rates reckoned')
    _close(relay['margin_usd'], relay['net_usd'] - min(relay['worst_reckoned_usd'], relay['cap_usd']),
           'what is left: the worst month stops at the budget')
    _assert(relay['worst_made_usd'] is None, 'nothing made: no month at the rates made')
    trial = cols[features.TRIAL]
    _assert(trial['cap_usd'] is None and trial['price_usd'] == 0, 'the trial: no price, no budget')
    _assert(trial['terms']['paid_hours'] == 0, 'the trial never has the paid model')
    _close(trial['margin_usd'], -trial['worst_reckoned_usd'], 'the trial costs its whole worst month')
    grant = cols[features.grant_key(features.CHANNELS)]
    _assert(grant['delivery_of'] == 1 and grant['price_usd'] == 0, "the grant: Bronze's delivery, no price")
    _assert(cols[features.NONE]['worst_reckoned_usd'] == 0, 'no plan costs no AI')

    features.save(features.TRIAL, {'studio_minutes': 10}, path)
    rates.save({'studio_tts_usd_minute': 0.02}, path)
    table = plan_table.plan_table(path)
    trial = {c['name']: c for c in table['columns']}[features.TRIAL]
    _assert(trial['terms']['studio_minutes'] == 10, "the admin's profile edit is in the table")
    _close(trial['worst_reckoned_usd'], _worst(trial, rates.all_rates(path)), "and the admin's rate")
    _assert(table['rates']['edits'] == {'studio_tts_usd_minute': 0.02}, 'the rates edited are listed')
    _assert(table['edits'] == {features.TRIAL: {'studio_minutes': 10}}, 'the profiles edited are listed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        test(os.path.join(tmp, 'bot.db'))
    print('all plan table tests passed')
