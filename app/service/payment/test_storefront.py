# -*- coding: utf-8 -*-
"""Relay storefront: Stars first, change plan required, every SKU visible.

Run from the repo root: python app/service/payment/test_storefront.py
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.i18n.messages import get_message  # noqa: E402
from app.service.payment.storefront import (  # noqa: E402
    CHANGE_PLAN_CALLBACK, once_pay_rows, plan_price_button, relay_nudge_markup, showcase_tariff,
    subscription_pay_rows, tariffs_for_change_plan, tariffs_for_storefront)


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


class _SqliteRow:
    """Like sqlite3.Row: keyed access, no .get()."""

    def __init__(self, data):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]

    def keys(self):
        return self._data.keys()


def main():
    rows = [
        {"id": 1, "level": 1, "price": 50},
        {"id": 2, "level": 2, "price": 200},
        {"id": 3, "level": 3, "price": 500},
    ]
    sqlite_rows = [_SqliteRow(row) for row in rows]
    _assert_eq(
        [t["id"] for t in tariffs_for_storefront(sqlite_rows)],
        [3, 1, 2],
        "sqlite3.Row from getTariffs does not crash Stars")
    _assert_eq(
        [t["id"] for t in tariffs_for_storefront(rows)],
        [3, 1, 2],
        "Stars lists every SKU, Relay first")
    _assert_eq(
        [t["id"] for t in tariffs_for_storefront(rows, 2)],
        [3, 2, 1],
        "current Silver stays visible next to Relay")
    _assert_eq(
        [t["id"] for t in tariffs_for_storefront(rows, 0)],
        [3, 1, 2],
        "no current tariff still shows Bronze/Silver")
    _assert_eq(
        [t["id"] for t in tariffs_for_storefront(
            [{"id": 1, "level": 1, "price": 50}])],
        [1],
        "fallback if Gold is missing")
    _assert_eq(
        [t["id"] for t in tariffs_for_change_plan(rows)],
        [1, 2, 3],
        "change-plan page lists Bronze, Silver, Relay")

    # /subscription asks how to pay first (owner's call, 2026-10-22): a subscription
    # or one payment, then change plan. Every method stays one level down.
    page_types = [row[0]["callback_data"]["tp"] for row in subscription_pay_rows("en")]
    _assert_eq(page_types, ["bs_recur", "bs_once", "bs_once", CHANGE_PLAN_CALLBACK],
               "/subscription: subscription, one-time payment, no card (the same page), change plan")
    _assert(subscription_pay_rows("en")[2][0]["text"] == "🌍 Card doesn't work?",
            "the no-card row names no way to pay (crypto is not advertised: not legal everywhere)")
    _assert(all(word not in get_message("payAbroadHint", lang).lower() for lang in ("en", "ru", "fa")
                for word in ("crypto", "usdt", "ton ", "крипт", "کریپتو")),
            "the hint names Fragment and gifts, no coins")
    once_types = [row[0].get("callback_data", {}).get("tp") or row[0].get("url") for row in once_pay_rows("en")]
    _assert_eq(once_types, ["bs_stars", "https://fragment.com/stars/buy", "bs_cryptobot"],
               "one-time: Stars first, Stars on Fragment, CryptoBot kept")
    _assert_eq(
        [row[0].get("callback_data", {}).get("tp") for row in once_pay_rows("en", True)][-1],
        "bs_robokassa",
        "creator still gets Robokassa last")

    body = get_message("relay_sub_page_body", "en")
    _assert("file" in body.lower() or "deliver" in body.lower(),
            "main copy sells delivery")
    footnote = get_message("relay_sub_page_footnote", "en")
    _assert("donation" in footnote.lower(), "donation footnote stays")
    change = get_message("bot_sub_trfs_page", "en")
    _assert("Bronze" in change and "Silver" in change,
            "change-plan copy mentions older SKUs")
    _assert("Relay" in change, "change-plan copy still recommends Relay")
    stars_body = get_message("bot_sub_stars_page_body", "en")
    _assert("balance" in stars_body.lower() and "30 days" in stars_body,
            "Stars page says the plan renews from the balance")
    running = get_message("bot_sub_stars_page_running", "en")
    _assert("{plan}" in running and "Change plan" in running,
            "with a plan running it says the payment renews that plan and where another is switched on")
    title = get_message("telegram_stars_invoice_title", "en")
    _assert("Relay" not in title, "Bronze Stars invoice is not labeled Relay")

    ru_stars = get_message("payViaTelegramStars", "ru")
    _assert(len(ru_stars) <= 64, "Stars button fits Telegram")
    ru_plan = get_message("tariffs", "ru")
    _assert(len(ru_plan) <= 64, "change-plan button fits Telegram")
    _assert("план" in ru_plan.lower() or "тариф" in ru_plan.lower(),
            "RU change-plan button is readable")
    # A limit the user just hit: Relay's invoice in one tap, change-plan kept.
    paywall = relay_nudge_markup("en", invoice=True)
    _assert_eq(paywall[0][0]["callback_data"], {"tp": "bs_stars_pay"},
               "paywall CTA opens the Relay invoice, no tariff id needed")
    _assert_eq(paywall[1][0]["callback_data"]["tp"], CHANGE_PLAN_CALLBACK,
               "paywall keeps change-plan next to it")
    _assert_eq(relay_nudge_markup("en")[0][0]["callback_data"], {"tp": "bs_stars"},
               "other nudges still open the Stars page of every plan")
    _assert_eq(showcase_tariff([_SqliteRow({"id": 1, "level": 1, "price": 50}),
                                _SqliteRow({"id": 7, "level": 3, "price": 500})])["id"], 7,
               "the invoice without an id bills the Relay row")
    _assert_eq(plan_price_button("* 🥇 Relay", "385 ⭐", True, "en"), "* 🥇 Relay — 385 ⭐ (plan)",
               "plan_price_button marks active plan uniformly")
    _assert_eq(plan_price_button("🥇 Relay", "$5", False, "en"), "🥇 Relay — $5",
               "plan_price_button formats non-current plan cleanly")

    # CryptoBot, Stars, and Recurring storefronts all stay aligned on Relay-first ordering and helpers
    payment_dir = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(payment_dir, "cryptoBotPaymentModule.py"), encoding="utf-8") as f:
        crypto_src = f.read()
    _assert("tariffs_for_storefront" in crypto_src and "plan_price_button" in crypto_src
            and "CHANGE_PLAN_CALLBACK" in crypto_src and "pay_note" in crypto_src,
            "CryptoBot storefront shares Relay-first ordering, button style, change-plan, and grant note")
    with open(os.path.join(payment_dir, "starsPaymentModule.py"), encoding="utf-8") as f:
        stars_src = f.read()
    _assert("plan_price_button" in stars_src and "open_recurring_page" in stars_src,
            "Stars storefront uses unified plan_price_button")
    print("all storefront checks passed")


if __name__ == "__main__":
    main()
