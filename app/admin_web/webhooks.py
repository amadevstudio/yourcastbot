# -*- coding: utf-8 -*-
"""Payment webhooks, served by the admin process instead of PHP.

The PHP listeners on the server only handed the request to the Python
scripts in scripts/payment. PHP there is 7.4 (Ubuntu 20.04), open to
PHP2Shell (CVE-2026-109618/109619, 2026-10): a request is enough to run code
before any check in the script. Here the same scripts get the same input at
the same public paths (nginx proxies them), so Robokassa's and CryptoBot's
settings stay as they are.

- CryptoBot: the raw body and the signature header, as listener.php passed
  them; 200 "OK" when the script says OK, else 400.
- Robokassa: the query parameters (Result URL is a GET), only from the
  addresses Robokassa documents (nginx allows only them too); the script's
  answer as it is ("OK<inv_id>" or "bad sign").

These paths are outside /api: the admin's CSRF check would refuse a POST
without an Origin, and a webhook never sends one. Nothing here reads the
admin session or the diag token.

A request costs a process only when it can be a payment (audit 2026-12-18:
every POST started a Python with Telethon before any check, and 40 at once
held the admin's whole thread pool): a CryptoBot body is at most MAX_BODY and
its signature is checked here first (`crypto_signed`, the script checks it
again); at most SCRIPT_SLOTS scripts run at once, a request past them is
503 (CryptoBot retries, Robokassa repeats its notice). The input goes on
stdin, not argv (argv has a size limit and every local user sees it).
"""
import base64
import json
import os
import subprocess
import sys
import threading

import config
from lib.tools.logger import logger
from scripts.payment.webhook_input import crypto_signed

CRYPTOBOT_PATH = '/payment/crypto-bot/listener.php'
ROBOKASSA_PATH = '/payment/robokassa/result.php'
# docs.robokassa.ru, "Уведомления и переадресация": notices come from these addresses only
ROBOKASSA_IPS = ('185.59.216.65', '185.59.217.65')
SCRIPT_TIMEOUT = 120  # the script starts Telethon and talks to Telegram
MAX_BODY = 64 * 1024  # a CryptoBot update is a few KB
SCRIPT_SLOTS = 4
_slots = threading.BoundedSemaphore(SCRIPT_SLOTS)
BUSY = (503, '')


def _b64(text) -> str:
    return base64.b64encode(text if isinstance(text, bytes) else str(text).encode('utf-8')).decode('ascii')


def run_script(name, args, stdin: str, runner=None) -> str | None:
    """scripts/payment/<name> with `args` and `stdin`, from the bot's folder; its stdout, '' when it
    failed, None when SCRIPT_SLOTS scripts run already."""
    if not _slots.acquire(blocking=False):
        logger.warn('payment webhook: busy,', name)
        return None
    try:
        runner = runner or subprocess.run
        script = os.path.join(config.BASE_DIR, 'scripts', 'payment', name)
        try:
            done = runner([sys.executable, script] + list(args), cwd=config.BASE_DIR, capture_output=True,
                          input=stdin.encode('ascii'), timeout=SCRIPT_TIMEOUT, check=False)
        except Exception as e:
            logger.err('payment webhook:', name, type(e).__name__, e)
            return ''
        return (done.stdout or b'').decode('utf-8', 'replace')
    finally:
        _slots.release()


def cryptobot(body: bytes, signature: str, runner=None) -> tuple[int, str]:
    """(status, text) for a CryptoBot webhook, as listener.php answered it."""
    body = body or b''
    if len(body) > MAX_BODY:
        return 413, ''
    try:
        text = body.decode('utf-8')
    except UnicodeDecodeError:
        return 400, ''
    if not crypto_signed(text, signature, bool(config.server),
                         config.crypto_bot_api_key, config.crypto_bot_api_key_test):
        return 400, ''
    headers = {'Crypto-Pay-Api-Signature': signature} if signature else {}
    out = run_script('cryptoBot.py', [config.BASE_DIR], _b64(body) + '\n' + _b64(json.dumps(headers)) + '\n',
                     runner)
    if out is None:
        return BUSY
    ok = ''.join(out.split()) == 'OK'
    return (200, 'OK') if ok else (400, '')


def robokassa(params: dict, client_ip: str, runner=None) -> tuple[int, str]:
    """(status, text) for a Robokassa Result URL notice, as result.php answered it."""
    if client_ip not in ROBOKASSA_IPS:
        return 403, 'bad sign\n'
    out = run_script('subscription_income.py', ['-', config.BASE_DIR], _b64(json.dumps(dict(params))) + '\n',
                     runner)
    if out is None:
        return BUSY
    return 200, out
