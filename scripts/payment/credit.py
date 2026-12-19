# -*- coding: utf-8 -*-
"""A webhook's payment, credited once per invoice.

CryptoBot sends a webhook "at least one time" and retries one that failed
(Crypto Pay API docs, Webhooks). A Robokassa ResultURL is signed with
OutSum:InvId:Password#2:Shp_*, the same for every delivery of that invoice:
whoever has the URL (a log line) can send it again. The invoice is looked up
and written in the transaction that credits it (applyPaymentReplenishmentOnce,
as for Stars): a second delivery finds it and credits nothing.
"""
import datetime

import config
from app.service.payment import purchase
from db.sqliteAdapter import SQLighter


def credit_once(tg_id, service: str, invoice_id, cents: int, invoice_hash=None, terms=None):
    """(user, result): result['already_processed'] for an invoice credited before,
    else result_mode, current_tariff and current_subscription for the message.
    terms: what the invoice sold (purchase.at_credit; it credits terms.credit): a plan's
    invoice turns that plan on when none runs, a bundle credits its months."""
    db = SQLighter(config.db_path)
    try:
        user = db.get_user_by_tg(tg_id)
        result = db.applyPaymentReplenishmentOnce(
            user, service, invoice_id, datetime.datetime.now(), int(terms.credit if terms else cents),
            config.tariff_period, invoiceHash=invoice_hash, status="paid",
            # terms checked before the credit (at_credit): an offer spent meanwhile is a top-up
            offerOnce=True, **(purchase.credit_args(terms) if terms else {}))
        return user, result
    finally:
        db.close()


def telegram_bot():
    """The bot's Telethon client for a webhook's notices, its session in memory only.

    The scripts shared session files ('www-data', 'yourcastbot': SQLite in DELETE mode): two
    webhooks at once failed with "database is locked", the CryptoBot one before its credit.
    Started after the credit: a login that fails loses a notice, never a payment."""
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    return TelegramClient(MemorySession(), config.app_api_id, config.app_api_hash).start(
        bot_token=config.token)


def payment_log_path(now=None) -> str:
    """Today's payment log, dated as every log is: the 3-day cleaner removes old days, not a file that
    grew for ever or was lost whole after three quiet days."""
    now = now or datetime.datetime.now()
    return "%s/log/payment_%s.log" % (config.BASE_DIR, now.strftime("%d_%m_%Y"))


def notify(bot, coroutine, what: str) -> bool:
    """Run one Telegram notice of a payment already credited; a failure is logged, never raised.

    The payer or the inviter may have blocked the bot (Telethon raises
    UserIsBlockedError): what comes after the notice (the inviter's bonus, the
    payment event, the creator's note) must still run.
    """
    try:
        bot.loop.run_until_complete(coroutine)
        return True
    except Exception as e:
        line = "%s %s: payment notice to the %s failed\n" % (type(e).__name__, e, what)
        if config.server:
            with open(payment_log_path(), 'a+') as log:
                log.write(line)
        else:
            print(line, flush=True)
        return False
