# -*- coding: utf-8 -*-
"""The page "Tariffs": every kind of plan in one table, a column each (no plan, the trial, each
level paid for, Bronze for channels). Its rows: the price and what it brings, delivery (the
`tariffs` row of the level), what the profile gives (features.py), and what a month of it may
cost in AI, at the rates read from what was made (economics._rates) and at the rates reckoned
before a call (rates.py), next to the budget that stops a plan paid for (quota.budget).

Edits go through the endpoints that were there (tariffs, plan profiles) and the rates'.
Lock: python app/admin_web/test_plan_table.py
"""
from __future__ import annotations

from typing import Any, Optional

import config
from app.admin_web import economics
from app.admin_web.dbutil import connect
from app.service.plan import features, rates


def _terms(rights: dict, paid: bool, paid_model: bool) -> dict:
    """The hours, questions and minutes a month of a profile may use, as the quota counts them."""
    ai = bool(rights.get('ai'))
    hours = float(rights.get('ai_hours') or 0) if ai else 0.0
    per_day = int(rights.get('ai_questions_day') or 0) if ai else 0
    month = per_day * 30
    month = min(month, int(rights.get('ai_questions_month') or 0) or month)
    # the paid model serves a plan paid for only (app/service/ai/paid_models.py)
    paid_hours = min(float(rights.get('ai_paid_hours') or 0), hours) if ai and paid and paid_model else 0.0
    return {'hours': hours, 'paid_hours': paid_hours, 'questions': month,
            'studio_minutes': int(rights.get('studio_minutes') or 0)}


def _month(terms: dict, made: dict, studio_usd_minute: float) -> Optional[float]:
    worst = economics._worst(terms['hours'], made, terms['questions'], terms['paid_hours'])
    return None if worst is None else worst + terms['studio_minutes'] * studio_usd_minute


def _reckoned(reckoning: dict) -> dict:
    """economics._rates' shape at the rates reckoned before a call."""
    call = reckoning['ai_call_usd']
    return {'whisper': {'usd': reckoning['ai_transcribe_usd_hour']},
            'speakers': {'usd': reckoning['ai_paid_transcribe_usd_hour']},
            'summary': {'usd': call}, 'question': {'usd': call}}


def _round(value):
    return None if value is None else round(value, 4)


def plan_table(database: Optional[str] = None) -> dict[str, Any]:
    conn = connect(database)
    try:
        made = economics._rates(conn)
        tariffs = [dict(zip(('id', 'level', 'price', 'notify_count', 'compression', 'channel_control'), row))
                   for row in conn.execute("SELECT id, level, price, notify_count, compression, channel_control "
                                           "FROM tariffs WHERE level > 0 ORDER BY level, id")]
    finally:
        conn.close()
    by_level = {}
    for row in tariffs:
        by_level.setdefault(row['level'], row)  # the cheapest id of a level is the one sold
    reckoning = rates.all_rates(database)
    reckoned = _reckoned(reckoning)
    studio_rate = reckoning['studio_tts_usd_minute']
    paid_model = bool(config.ai_paid_transcribe_model)
    payout = config.payout_share.get(economics.STARS, 1.0)
    discount = config.winback_offer_discount / 100.0
    edits = features.overrides(database, fresh=True)
    profiles = features.merged(edits)

    columns = [(features.NONE, 'none', None), (features.TRIAL, 'trial', None)]
    columns += [(features.level_key(level), 'paid', level) for level in features.paid_levels()
                if features.level_key(level) in profiles]
    columns += [(name, 'grant', features.GRANT_LEVELS.get(name.split(':', 1)[1]))
                for name in profiles if name.startswith('grant:')]
    result = []
    for name, kind, level in columns:
        rights = profiles[name]
        tariff = by_level.get(level) if level is not None else None
        price = (tariff['price'] or 0) / 100.0 if kind == 'paid' and tariff else 0.0
        net = price * payout
        cap = net * config.ai_budget_share if rights.get('ai_budget') and price > 0 else None
        terms = _terms(rights, kind == 'paid', paid_model)
        worst_made = _month(terms, made, studio_rate)
        worst_reckoned = _month(terms, reckoned, studio_rate)
        spent = worst_reckoned if cap is None else min(worst_reckoned, cap)
        result.append({
            'name': name, 'kind': kind, 'level': level,
            'tariff': tariff if kind == 'paid' else None,
            # whose delivery it has: a grant its level's, the trial the running plan's (Relay as a rule)
            'delivery_of': tariff['id'] if kind == 'grant' and tariff else None,
            'price_usd': price, 'net_usd': _round(net), 'cap_usd': _round(cap),
            'cap_discount_usd': _round(cap * (1 - discount)) if cap is not None else None,
            'terms': terms,
            'worst_made_usd': _round(worst_made), 'worst_reckoned_usd': _round(worst_reckoned),
            'cap_bites_made': cap is not None and worst_made is not None and worst_made > cap,
            'cap_bites_reckoned': cap is not None and worst_reckoned > cap,
            'margin_usd': _round(net - spent),
        })
    return {
        'columns': result, 'tariffs': tariffs,
        'features': features.FEATURES, 'unlimited': list(features.NULLABLE), 'defaults': features.defaults(), 'edits': edits, 'profiles': profiles,
        'rates': {'meaning': rates.RATES, 'defaults': rates.defaults(), 'edits': rates.overrides(database, fresh=True),
                  'values': reckoning, 'made': made},
        'payout_share': payout, 'budget_share': config.ai_budget_share, 'discount_percent': config.winback_offer_discount,
        'paid_model': paid_model, 'cache_seconds': features.CACHE_SECONDS,
    }
