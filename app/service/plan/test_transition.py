# -*- coding: utf-8 -*-
"""Unified plan transition rules: upgrade diff, AI-aware downgrade refund, delivery carry-over.

Run from the repo root: python app/service/plan/test_transition.py
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def main():
    from app.service.plan.transition import (
        apply_plan_switch, downgrade_refund_cents, notify_count_on_switch, period_since,
        upgrade_cost_cents)

    PERIOD = 30 * 24  # 720 hours
    BRONZE = {'id': 1, 'level': 1, 'price': 100, 'notify_count': 60}
    SILVER = {'id': 2, 'level': 2, 'price': 200, 'notify_count': 400}
    RELAY = {'id': 3, 'level': 3, 'price': 500, 'notify_count': -1}
    OFF = {'id': 0, 'level': 0, 'price': 0, 'notify_count': 0}

    # 1. Unlimited (Relay, -1) -> capped (Bronze 60 / Silver 400) carries over circle deliveries used
    _assert_eq(notify_count_on_switch(-1, 60, -1, circle_used_in_period=0), 60,
               "Relay -> Bronze with 0 deliveries used gives full 60")
    _assert_eq(notify_count_on_switch(-1, 60, -1, circle_used_in_period=45), 15,
               "Relay -> Bronze with 45 deliveries used leaves 15")
    _assert_eq(notify_count_on_switch(-1, 60, -1, circle_used_in_period=120), 0,
               "Relay -> Bronze with >60 deliveries used leaves 0")
    _assert_eq(notify_count_on_switch(-1, 400, -1, circle_used_in_period=150), 250,
               "Relay -> Silver with 150 deliveries used leaves 250")

    # Bounded -> bounded keeps delta (preserving referral bonuses)
    _assert_eq(notify_count_on_switch(400, 60, 350), 10,
               "Silver(350 left) -> Bronze(60): 50 used -> 10 left")
    _assert_eq(notify_count_on_switch(400, 60, 300), 0,
               "Silver(300 left) -> Bronze(60): 100 used -> clamped to 0")
    _assert_eq(notify_count_on_switch(60, 400, 70), 410,
               "Bronze(60 + 10 referral bonus) -> Silver(400): bonus preserved")
    _assert_eq(notify_count_on_switch(60, -1, 10), -1,
               "Bronze -> Relay always becomes unlimited (-1)")

    # 2. Downgrade refund: half of price difference for remaining days, reduced by AI spent past target cap
    full_half = int((719 / PERIOD) * (500 - 100) / 2)  # 199c
    _assert_eq(downgrade_refund_cents(500, 100, 720, PERIOD, paid=True, ai_spent_cents=0, desire_ai_cap_cents=66),
               full_half, "no AI spent -> full half-days refund")
    _assert_eq(downgrade_refund_cents(500, 100, 720, PERIOD, paid=True, ai_spent_cents=50, desire_ai_cap_cents=66),
               full_half, "AI within target Bronze cap -> full half-days refund")
    _assert_eq(downgrade_refund_cents(500, 100, 720, PERIOD, paid=True, ai_spent_cents=200, desire_ai_cap_cents=66),
               full_half - (200 - 66), "excess AI past Bronze cap is deducted from downgrade refund")
    _assert_eq(downgrade_refund_cents(500, 100, 720, PERIOD, paid=True, ai_spent_cents=320, desire_ai_cap_cents=66),
               0, "heavy Relay AI burn leaves 0 downgrade refund")
    _assert_eq(downgrade_refund_cents(500, 100, 720, PERIOD, paid=False, ai_spent_cents=0, desire_ai_cap_cents=66),
               0, "unpaid trial gets 0 refund")

    # 3. Upgrade cost: ceil, min 1c while time_left > 0; non-upgrade returns 0
    _assert_eq(upgrade_cost_cents(500, 100, 360, PERIOD), 0, "non-upgrade returns 0 cost")
    _assert_eq(upgrade_cost_cents(100, 500, 1, PERIOD), 1, "1 hour left upgrade still costs at least 1 cent")
    _assert_eq(upgrade_cost_cents(100, 500, 360, PERIOD), 200, "half month Bronze -> Relay costs 200c")

    # Period start window scopes to active period when 0 < time_left <= PERIOD
    _assert_eq(period_since(1_000_000.0, 600, PERIOD), 1_000_000.0 - 120 * 3600,
               "600h left of 720h scopes usage to last 120h")
    _assert_eq(period_since(1_000_000.0, 0, PERIOD), 1_000_000.0 - PERIOD * 3600,
               "inactive falls back to full period")
    _assert_eq(period_since(1_000_000.0, 900, PERIOD), 1_000_000.0 - PERIOD * 3600,
               "extended >period falls back to full period")

    # 4. Full switch result: Relay -> Bronze with spent AI and deliveries
    res = apply_plan_switch(
        RELAY, BRONZE,
        {'tariff_id': 3, 'balance': 500, 'time_left': 720, 'notify_count': -1},
        PERIOD, paid=True, bundle_back=100, ai_spent_cents=200, desire_ai_cap_cents=66,
        circle_used_in_period=45,
    )
    _assert(res.allowed and res.refund_cents == full_half - 134, "switch applies AI-adjusted refund")
    _assert_eq(res.balance, 500 - 100 + res.refund_cents, "balance deducts bundle_back and adds refund")
    _assert_eq(res.notify_count, 15, "switch carries over 45 Relay deliveries into Bronze 60")
    _assert_eq(res.time_left, 720, "time_left preserved on downgrade")

    # Turning off plan zeros time_left and notify_count
    off_res = apply_plan_switch(
        RELAY, OFF,
        {'tariff_id': 3, 'balance': 100, 'time_left': 360, 'notify_count': -1},
        PERIOD, paid=True,
    )
    _assert(off_res.allowed and off_res.time_left == 0 and off_res.notify_count == 0,
            "switching off zeros time_left and notify_count")

    # Insufficient balance for upgrade
    poor = apply_plan_switch(
        BRONZE, RELAY,
        {'tariff_id': 1, 'balance': 50, 'time_left': 360, 'notify_count': 60},
        PERIOD, paid=True,
    )
    _assert(not poor.allowed and poor.missing_cents == 150, "upgrade shortage reports exact missing cents")

    # Inactive plan with enough balance turns on for a fresh period
    activate = apply_plan_switch(
        OFF, SILVER,
        {'tariff_id': 0, 'balance': 250, 'time_left': 0, 'notify_count': 0},
        PERIOD, paid=True,
    )
    _assert(activate.allowed and activate.balance == 50 and activate.time_left == PERIOD and activate.notify_count == 400,
            "inactive switch with sufficient balance activates fresh period")

    # Inactive switch without enough balance keeps notify_count at 0
    still_off = apply_plan_switch(
        RELAY, BRONZE,
        {'tariff_id': 3, 'balance': 50, 'time_left': 0, 'notify_count': 0},
        PERIOD, paid=True,
    )
    _assert(still_off.allowed and still_off.time_left == 0 and still_off.notify_count == 0,
            "inactive switch short of price leaves notify_count 0")

    # Real sqlite3.Row rows (no .get() method) work identically
    import sqlite3
    mem = sqlite3.connect(":memory:")
    mem.row_factory = sqlite3.Row
    mem.execute("CREATE TABLE t (id INTEGER, level INTEGER, price INTEGER, notify_count INTEGER)")
    mem.execute("CREATE TABLE s (tariff_id INTEGER, balance INTEGER, time_left INTEGER, notify_count INTEGER)")
    mem.execute("INSERT INTO t VALUES (3, 3, 500, -1), (1, 1, 100, 60)")
    mem.execute("INSERT INTO s VALUES (3, 200, 720, -1)")
    row_cur, row_des = mem.execute("SELECT * FROM t ORDER BY id DESC").fetchall()
    row_sub = mem.execute("SELECT * FROM s").fetchone()
    row_res = apply_plan_switch(row_cur, row_des, row_sub, PERIOD, paid=True, circle_used_in_period=12)
    _assert(row_res.allowed and row_res.notify_count == 48 and row_res.refund_cents == full_half,
            "sqlite3.Row inputs work without .get()")


if __name__ == "__main__":
    main()
