# -*- coding: utf-8 -*-
"""Amounts of money typed or sent to us, as whole cents."""
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Optional

# what one typed amount or invoice may be, in cents: a plan's 12 months are $60
MAX_CENTS = 100_000


def cents(value) -> Optional[int]:
    """Dollars ("4.99", 5, 4.5) as whole cents, rounded down; None for anything that is not a
    finite amount between a cent and MAX_CENTS ("inf", "nan", "-1", "", "1e9")."""
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not amount.is_finite():
        return None
    result = int((amount * 100).to_integral_value(rounding=ROUND_DOWN))
    if result < 1 or result > MAX_CENTS:
        return None
    return result
