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


def crypto_net(params: dict) -> str:
    """'testnet' when the invoice's own payload says so (the bot's testnet invoices), else 'mainnet'."""
    try:
        inner = json.loads(params["payload"]["payload"])
    except (KeyError, TypeError, ValueError):
        return "mainnet"
    return "testnet" if isinstance(inner, dict) and inner.get("net") == "testnet" else "mainnet"


def crypto_signed(body_text: str, signature: str, server: bool, mainnet_key, testnet_key) -> bool:
    """Is this CryptoBot webhook signed with the key of its net (Crypto Pay API: HMAC-SHA256 of
    the raw body with SHA-256 of the token)? A testnet invoice on the server is not (testnet
    coins are free). The admin process asks this before it starts the script: an unsigned
    request costs no process; the script checks it again."""
    from lib.api.payment.cryptoBotApi import CryptoBotApi
    parsed = crypto_invoice(body_text, "{}")
    if parsed is None:
        return False
    net = crypto_net(parsed[0])
    if net == "testnet" and server:
        return False
    key = testnet_key if net == "testnet" else mainnet_key
    return CryptoBotApi(key or "", net).isDataSignatureCorrect(body_text, signature or "")
