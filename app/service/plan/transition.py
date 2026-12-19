# -*- coding: utf-8 -*-
"""Unified plan transition rules: upgrade price difference, AI-aware downgrade refund,
and delivery quota carry-over.

Shared by both the confirmation preview (`paymentModule.downgrade_text`) and the write
path (`paymentModule.choose_bot_subscription_tariff`), so what a user sees is always
what the switch writes. No Telegram imports.
"""
from __future__ import annotations

import math
from typing import NamedTuple


class SwitchPlanResult(NamedTuple):
    allowed: bool
    missing_cents: int
    balance: int
    time_left: int
    notify_count: int
    refund_cents: int = 0
    upgrade_cents: int = 0


def period_since(now: float, time_left: int, period: int) -> float:
    """Start epoch of the active period (when `0 < time_left <= period`), else one `period` ago."""
    left = int(time_left or 0)
    span = int(period)
    elapsed = (span - left) if 0 < left <= span else span
    return float(now) - elapsed * 3600


def upgrade_cost_cents(current_price: int, desire_price: int, time_left: int, period: int) -> int:
    """Prorated upgrade cost rounded up to a cent (at least 1c while days remain)."""
    if int(desire_price) <= int(current_price):
        return 0
    diff = math.ceil((int(time_left) / int(period)) * (int(desire_price) - int(current_price)))
    if int(time_left) > 0:
        return max(1, diff)
    return max(0, diff)


def downgrade_refund_cents(
    current_price: int,
    desire_price: int,
    time_left: int,
    period: int,
    paid: bool = True,
    ai_spent_cents: int = 0,
    desire_ai_cap_cents: int = 0,
) -> int:
    """Half the remaining days' price difference for paid users, reduced by any 30-day
    AI spend beyond what the target plan's AI budget allows."""
    raw = int(((int(time_left) - 1) / int(period)) * (int(current_price) - int(desire_price)) / 2)
    if not paid or raw <= 0:
        return 0
    excess_ai = max(0, int(ai_spent_cents or 0) - max(0, int(desire_ai_cap_cents or 0)))
    return max(0, raw - excess_ai)


def notify_count_on_switch(
    current_notify_count: int,
    desire_notify_count: int,
    current_left: int,
    circle_used_in_period: int = 0,
) -> int:
    """Deliveries remaining after switching from `current` to `desire`.

    Leaving an unlimited plan (-1) carries over the automatic deliveries already
    consumed in the current period instead of resetting to a full target allowance.
    """
    desire_nc = int(desire_notify_count or 0)
    current_nc = int(current_notify_count or 0)
    if desire_nc == -1:
        return -1
    if current_nc == -1:
        return max(0, desire_nc - max(0, int(circle_used_in_period or 0)))
    return max(0, desire_nc - current_nc + int(current_left or 0))


def field(row, key: str, default=0):
    """Read `key` from a dict or sqlite3.Row (which has no .get())."""
    if row is None:
        return default
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def apply_plan_switch(
    current_tariff,
    desire_tariff,
    current_subscription,
    period: int,
    *,
    paid: bool = True,
    bundle_back: int = 0,
    ai_spent_cents: int = 0,
    desire_ai_cap_cents: int = 0,
    circle_used_in_period: int = 0,
) -> SwitchPlanResult:
    """Compute the post-switch `(balance, time_left, notify_count)` for any plan move."""
    cur_price = int(field(current_tariff, 'price', 0))
    des_price = int(field(desire_tariff, 'price', 0))
    des_id = int(field(desire_tariff, 'id', 0))
    des_nc = int(field(desire_tariff, 'notify_count', 0))
    cur_nc = int(field(current_tariff, 'notify_count', 0))

    balance = int(field(current_subscription, 'balance', 0)) - int(bundle_back or 0)
    raw_time_left = field(current_subscription, 'time_left', None)
    has_sub = current_subscription is not None and raw_time_left is not None
    refund_cents = 0
    upgrade_cents = 0

    if has_sub:
        time_left = int(raw_time_left)
        cur_left = int(field(current_subscription, 'notify_count', 0))
        if cur_price < des_price:
            upgrade_cents = upgrade_cost_cents(cur_price, des_price, time_left, period)
            if upgrade_cents > balance:
                return SwitchPlanResult(
                    False, upgrade_cents - balance, balance, time_left, cur_left, 0, upgrade_cents)
            balance -= upgrade_cents
        else:
            refund_cents = downgrade_refund_cents(
                cur_price, des_price, time_left, period,
                paid=paid, ai_spent_cents=ai_spent_cents, desire_ai_cap_cents=desire_ai_cap_cents,
            )
            balance += refund_cents

        notify_count = notify_count_on_switch(
            cur_nc, des_nc, cur_left, circle_used_in_period=circle_used_in_period)
    else:
        time_left = 0
        notify_count = 0

    if not time_left:
        if balance >= des_price and des_id > 0:
            balance -= des_price
            time_left = int(period)
            notify_count = des_nc
        else:
            notify_count = 0

    if des_id == 0:
        time_left = 0
        notify_count = 0

    return SwitchPlanResult(True, 0, balance, time_left, notify_count, refund_cents, upgrade_cents)
