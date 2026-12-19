# -*- coding: utf-8 -*-
"""Parse Crypto Pay / Robokassa webhook bodies. Empty probes are not payments."""
from __future__ import annotations

import json
from typing import Any, Optional

from lib.tools.money import cents


def crypto_paid_cents(invoice: dict) -> Optional[int]:
    """What a CryptoBot invoice in dollars was paid, in cents, from the invoice the signature
    covers (Invoice: `currency_type`, `fiat`, `amount`). None for an invoice in coins (the bot
    made those before 2026-11-04): nothing to compare. 0 for a fiat invoice the bot never makes
    (another currency, no amount): it credits nothing."""
    if not isinstance(invoice, dict) or invoice.get("currency_type") != "fiat":
        return None
    if invoice.get("fiat") != "USD":
        return 0
    return cents(invoice.get("amount")) or 0


def crypto_invoice(params_s: str, headers_s: str) -> Optional[tuple[dict, dict]]:
    if not (params_s or "").strip():
        return None
    try:
        params = json.loads(params_s)
        headers = json.loads(headers_s or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(params, dict):
        return None
    payload = params.get("payload")
    if not isinstance(payload, dict) or "invoice_id" not in payload:
        return None
    inner = payload.get("payload")
    if not isinstance(inner, str) or not inner.strip():
        return None
    if not isinstance(headers, dict):
        headers = {}
    return params, headers


def robokassa_result(raw: str) -> Optional[dict[str, Any]]:
    if not (raw or "").strip():
        return None
    try:
        params = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(params, dict):
        return None
    needed = ("OutSum", "InvId", "SignatureValue", "Shp_uid", "Shp_summa")
    if any(key not in params for key in needed):
        return None
    return params
