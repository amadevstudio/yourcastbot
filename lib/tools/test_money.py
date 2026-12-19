# -*- coding: utf-8 -*-
"""A typed or sent amount is whole cents between a cent and MAX_CENTS, or nothing.

"inf" crashed the CryptoBot page (round(float('inf') * 100)), Robokassa's "0.004" was a
payment of 0 cents marked paid.

Run: python lib/tools/test_money.py
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.tools.money import cents, MAX_CENTS  # noqa: E402
from scripts.payment.webhook_input import crypto_paid_cents  # noqa: E402


def main():
    for value, expected in (("5", 500), ("4.99", 499), (" 1.5 ", 150), (5, 500), (4.5, 450), ("0.01", 1),
                            ("4.999", 499), ("1000", 100000)):
        assert cents(value) == expected, (value, cents(value))
    for value in ("inf", "-inf", "nan", "Infinity", "", "abc", "-1", "0", "0.004", "1e9", "1000.01", None, [], "1,5"):
        assert cents(value) is None, (value, cents(value))
    assert MAX_CENTS == 100000
    print("ok  amounts: whole cents, a cent to $1000; inf, nan, 0.004 and words are none")

    assert crypto_paid_cents({"currency_type": "fiat", "fiat": "USD", "amount": "5.00"}) == 500
    assert crypto_paid_cents({"currency_type": "crypto", "asset": "USDT", "amount": "5"}) is None
    assert crypto_paid_cents({"currency_type": "fiat", "fiat": "EUR", "amount": "5.00"}) == 0
    assert crypto_paid_cents({"currency_type": "fiat", "fiat": "USD"}) == 0
    assert crypto_paid_cents({}) is None
    print("ok  a CryptoBot invoice in dollars says what was paid; one in coins says nothing; another currency 0")


if __name__ == "__main__":
    main()
