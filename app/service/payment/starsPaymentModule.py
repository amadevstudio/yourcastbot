import asyncio
import datetime
import json
import math
import time
import uuid
from typing import TypedDict

from telebot import apihelper, types
from telethon import TelegramClient
from telethon.sessions import MemorySession
from telethon.tl.functions.help import GetAppConfigRequest
from telethon.tl.types import JsonArray, JsonBool, JsonNull, JsonNumber, JsonObject, JsonString

import config
from agent.bot_telebot import bot
from app.controller.general.notify import notify
from app.i18n.messages import get_message
from app.routes.message_tools import go_back_inline_button
from app.routes.ptypes import ControllerParams
from app.service import analytics_events
from app.service.payment.paymentModule import (
    decode_tariff, get_tariff_description_and_button_text)
from app.service.payment.paymentSafeModule import (
    award_referrer_for_payment, get_tariff_info_message, get_tariff_params_by_tg,
    is_subscription_active, money_text)
from app.service.payment import delivery_offer, purchase, stars_subscription
from app.service.payment.referral import invite_row
from app.service.payment.offers import (
    BUNDLES_CALLBACK, BUNDLES_CRYPTO, charged_cents, longest_bundle, offer_open, plan_terms_open, prepaid_months_sold)
from app.service.payment.storefront import (
    CHANGE_PLAN_CALLBACK, plan_name, plan_price_button, showcase_tariff, tariffs_for_storefront)
from app.service.plan import channels as channel_plan
from config import db_path, prepay_bundles
from db import plan_grants
from db.sqliteAdapter import SQLighter
from lib.telegram.general.message_master import InlineButtonData, outer_sender, render_messages
from lib.markup import telegram_html
from lib.tools.logger import Logger

STARS_CURRENCY = "XTR"
STARS_SERVICE_TYPE = "telegramStars"
STARS_WITHDRAW_RATE_KEY = "stars_usd_withdraw_rate_x1000"
STARS_DEFAULT_WITHDRAW_RATE_X1000 = 1300
STARS_RATE_CACHE_TTL_SECONDS = 24 * 60 * 60
MAX_PACK_EPISODES = 1000

_stars_rate_x1000: int | None = None
_stars_rate_updated_at: float | None = None

logger = Logger(file="payment_stars")


class StarsRateUnavailable(Exception):
    pass


class StarsPayload(TypedDict):
    t: int  # payer chat id
    b: int  # balance credited, cents
    s: int  # stars charged
    r: int  # rate x1000 the charge was computed with
    p: str  # nonce
    m: int  # months of the plan in b (prepaid bundle), 1 for a top-up
    d: int  # % off the charge (offers.offer_discount)
    o: str  # offer the discount comes from ("" or offers.WINBACK_OFFER)
    v: int  # plan the invoice is for, turned on if none runs (0: an invoice from before)
    u: int  # 1: a Stars subscription, Telegram charges this payload every 30 days
    x: str  # source of a plan-specific purchase, absent on ordinary top-ups
    k: int  # a pack of this many episodes by click (db/click_packs.py), no balance; 0: not a pack
    e: str  # one episode's AI (db/ai_once.py): the episode's ref, no balance; "": not one
    w: str  # what that episode's tap asked for: once.SUMMARY or once.TRANSCRIPT
    a: int  # the episode's audio message, which the summary or the file replies to (0: unknown)


def _json_value_to_py(value):
    if isinstance(value, JsonObject):
        return {item.key: _json_value_to_py(item.value) for item in value.value}
    if isinstance(value, JsonArray):
        return [_json_value_to_py(item) for item in value.value]
    if isinstance(value, JsonString):
        return value.value
    if isinstance(value, JsonNumber):
        if value.value == int(value.value):
            return int(value.value)
        return value.value
    if isinstance(value, JsonBool):
        return value.value
    if isinstance(value, JsonNull):
        return None
    return None


async def _fetch_stars_withdraw_rate_x1000() -> int:
    client = TelegramClient(MemorySession(), config.app_api_id, config.app_api_hash)
    await client.connect()
    try:
        app_config = await client(GetAppConfigRequest(hash=0))
        config_data = _json_value_to_py(app_config.config)
        rate = int(config_data.get(STARS_WITHDRAW_RATE_KEY))
        if rate <= 0:
            raise ValueError("Telegram Stars withdraw rate is not positive")
        return rate
    finally:
        await client.disconnect()


def get_stars_withdraw_rate_x1000(force: bool = False, allow_fallback: bool = True) -> int:
    global _stars_rate_x1000, _stars_rate_updated_at

    now = time.time()
    if (
            not force
            and _stars_rate_x1000 is not None
            and _stars_rate_updated_at is not None
            and now - _stars_rate_updated_at < STARS_RATE_CACHE_TTL_SECONDS):
        return _stars_rate_x1000

    try:
        rate = asyncio.run(_fetch_stars_withdraw_rate_x1000())
        _stars_rate_x1000 = rate
        _stars_rate_updated_at = now
        return rate
    except Exception as e:
        logger.err(e)
        if allow_fallback:
            return _stars_rate_x1000 or STARS_DEFAULT_WITHDRAW_RATE_X1000
        raise StarsRateUnavailable("Telegram Stars withdraw rate is unavailable") from e

    return _stars_rate_x1000


def get_invoice_stars_withdraw_rate_x1000() -> int:
    return get_stars_withdraw_rate_x1000(allow_fallback=False)


def stars_for_balance(balance_amount: int, rate_x1000: int) -> int:
    return max(1, math.ceil(int(balance_amount) * 1000 / int(rate_x1000)))


def balance_for_stars(stars_amount: int, rate_x1000: int) -> int:
    return max(1, round(int(stars_amount) * int(rate_x1000) / 1000))


def pretty_stars_usd_rate(rate_x1000: int) -> str:
    return money_text(rate_x1000)


def stars_to_charge(balance_amount: int, rate_x1000: int, discount: int = 0) -> int:
    return stars_for_balance(charged_cents(balance_amount, discount), rate_x1000)


def create_payload(chat_id: int, balance_amount: int, stars_amount: int, rate_x1000: int,
                   months: int = 1, discount: int = 0, offer: str = "", plan_id: int = 0,
                   subscription: bool = False, pack: int = 0, source: str = "",
                   episode: str = "", asked: str = "", audio: int = 0) -> str:
    payload = {
        "t": int(chat_id),
        "b": int(balance_amount),
        "s": int(stars_amount),
        "r": int(rate_x1000),
        "p": uuid.uuid4().hex[:16]
    }
    if months != 1 or discount:
        # a plain top-up keeps the old payload, bundles and offers add their terms
        payload.update(m=int(months), d=int(discount))
    if offer:
        payload["o"] = str(offer)
    if plan_id:
        payload["v"] = int(plan_id)
    if subscription:
        payload["u"] = 1
    if source:
        payload["x"] = source
    if pack:
        payload["k"] = int(pack)
    if episode:  # within Telegram's 128 bytes: a 16-character ref, a letter, a message id
        payload["e"] = str(episode)
        payload["w"] = str(asked)
        if audio:
            payload["a"] = int(audio)
    return json.dumps(payload, separators=(",", ":"))


def parse_payload(payload: bytes | str) -> StarsPayload | None:
    try:
        if isinstance(payload, bytes):
            payload = payload.decode("utf-8")
        data = json.loads(payload)
        if not isinstance(data, dict):
            return None
        if not all(key in data for key in ["t", "b", "s", "r", "p"]):
            return None
        return {
            "t": int(data["t"]),
            "b": int(data["b"]),
            "s": int(data["s"]),
            "r": int(data["r"]),
            "p": str(data["p"]),
            "m": int(data.get("m", 1)),
            "d": int(data.get("d", 0)),
            "o": str(data.get("o", "")),
            "v": int(data.get("v", 0)),
            "u": int(data.get("u", 0)),
            "k": int(data.get("k", 0)),
            "x": str(data.get("x", "")),
            "e": str(data.get("e", "")),
            "w": str(data.get("w", "")),
            "a": int(data.get("a", 0) or 0),
        }
    except Exception:
        return None


# purchase.refusal's reasons as the pre-checkout tells Telegram (the payer sees it)
PRECHECKOUT_REFUSALS = {
    'terms': "Invalid payment offer",
    'offer': "Offer is no longer available",
    'plan': "Another plan is running",
}


def validate_precheckout_payload(
        payload: bytes | str, user_id: int, currency: str, total_amount: int
) -> tuple[bool, str | None]:
    """Before Telegram takes the money: the payment matches its invoice, the
    discount is the one sold for those terms, a one-time offer is still open,
    and a plan's terms (its prepaid months, Relay's offer) meet that plan or none:
    a user who switched to Bronze after the invoice would have the discounted
    Relay credited to Bronze's balance. An invoice without a plan (`v`, sent
    before plans were named) is Relay's. The rules are checked only here: money
    taken is credited as it was sold, even if the config or the offer changed
    in between."""
    ok, error = validate_payment_payload(payload, user_id, currency, total_amount)
    if not ok:
        return ok, error
    data = parse_payload(payload)
    if data["k"]:
        # a pack is sold as it is now: an invoice from before a change of its size or price is not
        if data["k"] != config.click_pack_episodes or data["b"] != config.click_pack_cents:
            return False, PRECHECKOUT_REFUSALS['terms']
        return True, None
    if data["e"]:
        return _ai_once_precheckout(data, user_id)
    reason = purchase.refusal(user_id, purchase.from_payload(data, data["b"]))
    if reason is not None:
        return False, PRECHECKOUT_REFUSALS[reason]
    # The listener can change plans between opening the invoice and paying.
    # A targeted plan button must not silently buy credit for a different plan.
    if data["x"] and not plan_terms_open(user_id, data["v"]):
        return False, PRECHECKOUT_REFUSALS['plan']
    if data["u"] and stars_subscription.second_subscription(user_id, data["p"]):
        # Telegram would charge both every month; a renewal (same payload) passes
        return False, "Subscription is already active"
    return True, None


def validate_payment_payload(
        payload: bytes | str, user_id: int, currency: str, total_amount: int
) -> tuple[bool, str | None]:
    data = parse_payload(payload)
    if data is None:
        return False, "Invalid payment payload"
    if currency != STARS_CURRENCY:
        return False, "Invalid payment currency"
    if int(user_id) != data["t"]:
        return False, "Invalid payment user"
    if int(total_amount) != data["s"]:
        return False, "Invalid payment amount"
    if not 0 <= data["d"] < 100 or data["m"] < 1:
        return False, "Invalid payment offer"
    if data["s"] != stars_to_charge(data["b"], data["r"], data["d"]):
        return False, "Invalid balance amount"
    if data["u"] and (data["m"] != 1 or data["d"] or data["o"] or not data["v"]):
        return False, "Invalid subscription"
    if data["k"] and (not 0 < data["k"] <= MAX_PACK_EPISODES
                      or data["m"] != 1 or data["d"] or data["o"] or data["v"] or data["u"]):
        return False, "Invalid pack"
    if data["e"] and (len(data["e"]) != 16 or data["w"] not in ('s', 't') or data["k"]
                      or data["m"] != 1 or data["d"] or data["o"] or data["v"] or data["u"]):
        return False, "Invalid episode"
    return True, None


def _ai_once_precheckout(data, user_id) -> tuple[bool, str | None]:
    """One episode's AI (app/service/ai/once.py) is sold as it is now, for an episode this chat may
    see and has not bought: a second charge would buy nothing."""
    from app.service.ai import once
    from db import ai
    if data["b"] != int(getattr(config, 'ai_once_cents', 0) or 0):
        return False, PRECHECKOUT_REFUSALS['terms']
    if not once.fits(ai.accessible_episode(data["e"], user_id)):
        return False, "Episode is not available"
    if once.bought(user_id, data["e"]):
        return False, "Already paid"
    return True, None


def open_subscription_page(data: ControllerParams):
    tariff, balance, time_left, notify_left = get_tariff_params_by_tg(data['chat_id'], purchase=True)
    rate_x1000 = get_stars_withdraw_rate_x1000()

    sub_msg = get_sub_message(
        data['language_code'], tariff['id'], tariff['level'],
        tariff['price'], balance, time_left, notify_left, rate_x1000)

    render_messages(data['chat_id'], [{
        'type': 'text', 'text': sub_msg['message'] + channel_plan.pay_note(data['chat_id'], data['language_code']),
        'reply_markup': sub_msg['markup'], 'disable_web_page_preview': True}])


def get_sub_message(
        language_code, tariff_id, tariff_lvl, tariff_price,
        balance, time_left, notify_left, rate_x1000):
    message_text = "<b>" + get_message("bot_sub_page_header", language_code) + "</b>\n\n"
    # A payment with a plan running tops that plan up (the change-plan page switches): said, not left
    # to "the usual balance rules"
    running = tariff_id > 0 and time_left is not None and time_left > 0
    message_text += (
        get_message("bot_sub_stars_page_running", language_code).format(
            plan=decode_tariff(tariff_lvl, language_code), rate=pretty_stars_usd_rate(rate_x1000))
        if running else
        get_message("bot_sub_stars_page_body", language_code).format(rate=pretty_stars_usd_rate(rate_x1000))
    ) + "\n\n"

    menu_keyboard: list[list[InlineButtonData]] = []

    db_users = SQLighter(db_path)
    tariffs = db_users.getTariffs()
    db_users.close()

    for tariff in tariffs_for_storefront(tariffs, tariff_id):
        tariff_texts = get_tariff_description_and_button_text(
            tariff, {'id': tariff_id}, language_code)
        message_text += tariff_texts["text"] + "\n\n"

        stars_amount = stars_for_balance(tariff['price'], rate_x1000)
        button_text = plan_price_button(
            tariff_texts['button_text'], f"{stars_amount} ⭐", tariff_id == tariff['id'], language_code)
        menu_keyboard.append([{
            'text': button_text,
            'callback_data': {'tp': 'bs_stars_pay', 'v': tariff['id']}
        }])
    # every plan's prepaid months on a page of their own: a row per bundle was 3 more buttons per plan
    menu_keyboard.append([{'text': get_message('bundlesButton', language_code).format(discount=longest_bundle()[1]),
                           'callback_data': {'tp': BUNDLES_CALLBACK}}])

    tariff_str = decode_tariff(tariff_lvl, language_code)
    message_text += get_tariff_info_message(
        tariff_str, balance, tariff_price, time_left, notify_left, language_code)

    if running:
        menu_keyboard.append([{'text': get_message('tariffs', language_code),
                               'callback_data': {'tp': CHANGE_PLAN_CALLBACK}}])
    menu_keyboard.append([go_back_inline_button(language_code)])

    return {
        "message": message_text,
        "markup": menu_keyboard
    }


def open_bundles_page(data: ControllerParams):
    tariff, _balance, time_left, _notify_left = get_tariff_params_by_tg(data['chat_id'], purchase=True)
    crypto = data['united_data'].get('pay') == BUNDLES_CRYPTO
    render_messages(data['chat_id'], [bundles_message(
        data['language_code'], tariff['level'], tariff['id'] > 0 and time_left is not None and time_left > 0,
        None if crypto else get_stars_withdraw_rate_x1000())])


def bundles_message(language_code, current_level, plan_running, rate_x1000):
    """Every plan's prepaid months, Relay first: the terms once, each plan's months with their price
    in dollars (as the plans are priced everywhere), in Stars (what the invoice asks) and what they
    save, its months as a row of buttons (the plan's medal and the months), one tap to the invoice. A
    running plan sees its own: the others' months would renew it, so they are named, change-plan first.
    rate_x1000 None: the page of CryptoBot's invoices (dollars only, its buttons CryptoBot's)."""
    db_users = SQLighter(db_path)
    try:
        tariffs = db_users.getTariffs()
    finally:
        db_users.close()
    months_text = lambda months: get_message('bundleMonths', language_code).format(months=months)
    plans, rows, others = [], [], []
    for tariff in tariffs_for_storefront(tariffs):
        name = decode_tariff(tariff['level'], language_code)
        if not prepaid_months_sold(current_level, plan_running, tariff['level']):
            others.append(name)
            continue
        lines = ["<b>%s</b>" % name]
        for months, discount in prepay_bundles:
            full = int(tariff['price']) * months
            price, saved = money_text(charged_cents(full, discount)), money_text(full - charged_cents(full, discount))
            lines.append(get_message('bundlePriceLineUsd', language_code).format(
                months=months_text(months), price=price, saved=saved) if rate_x1000 is None
                else get_message('bundlePriceLine', language_code).format(
                    months=months_text(months), price=price, stars=stars_to_charge(full, rate_x1000, discount),
                    saved=saved))
        plans.append("\n".join(lines))
        medal = name.split(" ", 1)[0]
        rows.append([{'text': "%s %s" % (medal, months_text(months)),
                      'callback_data': {'tp': 'bs_crbot_input', 'pl': tariff['id'], 'm': months} if rate_x1000 is None
                      else {'tp': 'bs_stars_pay', 'v': tariff['id'], 'm': months}}
                     for months, _discount in prepay_bundles])
    text = get_message('bundlesBody', language_code).format(
        terms=", ".join("%s −%d%%" % (months_text(months), discount) for months, discount in prepay_bundles),
        plans="\n\n".join(plans))
    if others:
        text += "\n\n" + get_message('bundlesOtherPlan', language_code).format(
            plans=", ".join(others), current=decode_tariff(current_level, language_code))
        rows.append([{'text': get_message('tariffs', language_code), 'callback_data': {'tp': CHANGE_PLAN_CALLBACK}}])
    rows.append([go_back_inline_button(language_code)])
    return {'type': 'text', 'text': text, 'reply_markup': rows, 'disable_web_page_preview': True}


def send_invoice(data: ControllerParams):
    db_users = SQLighter(db_path)
    try:
        tariffs = db_users.getTariffs()
        subscription = db_users.getUserSubscriptionByTg(data['chat_id'])
    finally:
        db_users.close()
    if subscription is not None and plan_grants.active_kind(data['chat_id']):
        subscription = None  # a grant's plan is no plan to buy against: the invoice's plan replaces it
    plan_running = is_subscription_active(subscription)
    current_level = next((t['level'] for t in tariffs if subscription is not None
                          and t['id'] == subscription['tariff_id']), 0)

    # A previous screen may still be open when the listener changes plans.
    if 'from_level' in data['united_data'] and data['united_data']['from_level'] != (
            int(current_level) if plan_running else 0):
        from app.service.payment.paymentModule import open_subscription_tariffs_page
        return open_subscription_tariffs_page(data)

    if 'v' not in data['united_data']:
        # RELAY_INVOICE_CALLBACK: a paywall button bills Relay without naming it
        selected_tariff = showcase_tariff(tariffs)
    else:
        try:
            tariff_id = int(data['united_data']['v'])
        except Exception:
            notify(data['callback'], data['message'], get_message('parsingError', data['language_code']), alert=True)
            return False
        selected_tariff = next((tariff for tariff in tariffs if tariff['id'] == tariff_id), None)
    terms = purchase.sell(selected_tariff, data['united_data'].get('m', 1), data['united_data'].get('o', ''))
    if (terms is None
            # a plan's terms (its months, the offer) are not sold while another plan runs
            or ((terms.months != 1 or terms.discount)
                and not prepaid_months_sold(current_level, plan_running, selected_tariff['level']))):
        notify(data['callback'], data['message'], get_message('parsingError', data['language_code']), alert=True)
        return False

    months, discount, offer = terms.months, terms.discount, terms.offer
    if not offer_open(data['chat_id'], offer):
        notify(data['callback'], data['message'], get_message('offerNotAvailable', data['language_code']), alert=True)
        return False

    source = ''
    if 'from_level' in data['united_data']:
        source = 'st' if data['united_data'].get('s') == 'st' else 'pick'
        if data['united_data'].get('s') == delivery_offer.SOURCE and selected_tariff['level'] == 1:
            source = delivery_offer.SOURCE
    amount_balance = terms.credit
    try:
        rate_x1000 = get_invoice_stars_withdraw_rate_x1000()
    except StarsRateUnavailable as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', data['language_code']), alert=True)
        return False
    amount_stars = stars_to_charge(amount_balance, rate_x1000, discount)

    payload = create_payload(
        data['chat_id'], amount_balance, amount_stars, rate_x1000, months, discount, offer,
        selected_tariff['id'], source=source)
    title = get_message("telegram_stars_invoice_title", data['language_code'])
    description = get_message(
        "telegram_stars_bundle_description" if discount else "telegram_stars_invoice_description",
        data['language_code']).format(
        balance=money_text(amount_balance),
        stars=str(amount_stars),
        rate=pretty_stars_usd_rate(rate_x1000),
        months=months, discount=discount, plan=decode_tariff(selected_tariff['level'], data['language_code']))

    try:
        bot.send_invoice(
            data['chat_id'],
            title,
            description,
            payload,
            "",
            STARS_CURRENCY,
            [types.LabeledPrice(label=title, amount=amount_stars)])
        if source == delivery_offer.SOURCE:
            delivery_offer.record(data['chat_id'], 'invoice', json.loads(payload)['p'])
    except Exception as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', data['language_code']), alert=True)
        return False


def send_pack_invoice(data: ControllerParams):
    """The pack of episodes (db/click_packs.py) from the free limit's button: its invoice, the pack's
    size and price as config has them now (the pre-checkout asks them again)."""
    language_code = data['language_code']
    episodes, cents = int(config.click_pack_episodes or 0), int(config.click_pack_cents or 0)
    if episodes <= 0 or cents <= 0:  # not sold any more: the button of an old message
        notify(data['callback'], data['message'], get_message('screenOutdated', language_code), alert=True)
        return False
    try:
        rate_x1000 = get_invoice_stars_withdraw_rate_x1000()
    except StarsRateUnavailable as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', language_code), alert=True)
        return False
    stars = stars_for_balance(cents, rate_x1000)
    title = get_message('clickPackInvoiceTitle', language_code).format(episodes=episodes)[:32]
    try:
        bot.send_invoice(
            data['chat_id'], title,
            get_message('clickPackInvoiceDescription', language_code).format(episodes=episodes)[:255],
            create_payload(data['chat_id'], cents, stars, rate_x1000, pack=episodes),
            "", STARS_CURRENCY, [types.LabeledPrice(label=title, amount=stars)])
    except Exception as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', language_code), alert=True)
        return False


def send_ai_once_invoice(data: ControllerParams):
    """One episode's AI (app/service/ai/once.py) from its button under the plans: its invoice at the
    price config has now (the pre-checkout asks it again)."""
    from app.service.ai import once
    from db import ai
    language_code = data['language_code']
    try:  # the button's own data, as the Summary button's (summaryModule)
        united = json.loads(data['callback'].data)
    except (AttributeError, TypeError, ValueError):
        united = data.get('united_data') or {}
    ref, asked = str(united.get('r') or ''), str(united.get('k') or once.SUMMARY)
    episode = ai.accessible_episode(ref, data['chat_id']) if ref else None
    if not once.fits(episode) or asked not in (once.SUMMARY, once.TRANSCRIPT):
        notify(data['callback'], data['message'], get_message('screenOutdated', language_code))
        return False
    if once.bought(data['chat_id'], ref):  # paid before: the tap gets it, no second charge
        notify(data['callback'], data['message'], '')
        from app.controller.builders.summaryModule import start_bought
        start_bought(data['chat_id'], ref, asked, int(united.get('m') or 0) or None, language_code)
        return False
    cents = int(config.ai_once_cents)
    try:
        rate_x1000 = get_invoice_stars_withdraw_rate_x1000()
    except StarsRateUnavailable as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', language_code), alert=True)
        return False
    stars = stars_for_balance(cents, rate_x1000)
    title = get_message('aiOnceInvoiceTitle', language_code)[:32]
    description = get_message('aiOnceInvoiceDescription', language_code).format(
        title=telegram_html.plain_text(episode['title']))
    try:
        bot.send_invoice(
            data['chat_id'], title, description[:255],
            create_payload(data['chat_id'], cents, stars, rate_x1000, episode=ref, asked=asked,
                           audio=int(united.get('m') or 0)),
            "", STARS_CURRENCY, [types.LabeledPrice(label=title, amount=stars)])
    except Exception as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', language_code), alert=True)
        return False


def _process_ai_once_payment(chat_id, payload_data, charge_id, provider_charge_id) -> bool:
    """One episode's AI: its row once (db/ai_once.py), no balance, no plan, no referral award or payment
    effect; then what was asked, at once."""
    from db import ai_once
    if not ai_once.credit(chat_id, charge_id, payload_data['e'], payload_data['b'],
                          invoice_hash=f"{payload_data['p']}:{payload_data['r']}:{provider_charge_id or ''}"):
        return False  # credited before (or no such user: nothing to credit)
    analytics_events.track(chat_id, 'payment', {
        'method': ai_once.SERVICE_TYPE, 'amount_cents': payload_data['b'],
        'charged_cents': payload_data['b'], 'asked': payload_data['w']})
    db = SQLighter(config.db_path)
    try:
        user = db.get_user_by_tg(chat_id)
    finally:
        db.close()
    language_code = (user['lang'] if user is not None else None) or 'en'
    try:
        from app.controller.builders.summaryModule import start_bought
        start_bought(chat_id, payload_data['e'], payload_data['w'], payload_data['a'] or None, language_code)
    except Exception as e:  # paid and kept: a tap on Summary or Transcript gets it
        logger.err("ai once after payment:", type(e).__name__, e)
    if config.server:
        from app.controller.builders.adminModule import send_message_to_creator
        send_message_to_creator("New income by Telegram Stars: one episode's AI", level='info')
    return True


def _process_pack_payment(chat_id, payload_data, charge_id, provider_charge_id) -> bool:
    """A pack's payment: its row and its episodes once (db/click_packs.py), no balance, no plan, no
    referral award or payment effect: a payment for clicks opens no paid plan's rights."""
    from app.core.sender import outbox
    from db import click_packs
    if not click_packs.credit(chat_id, charge_id, payload_data['k'], payload_data['b'],
                              invoice_hash=f"{payload_data['p']}:{payload_data['r']}:{provider_charge_id or ''}"):
        return False  # credited before (or no such user: nothing to credit)
    analytics_events.track(chat_id, 'payment', {
        'method': click_packs.SERVICE_TYPE, 'amount_cents': payload_data['b'],
        'charged_cents': payload_data['b'], 'pack': payload_data['k']})
    db = SQLighter(config.db_path)
    try:
        user = db.get_user_by_tg(chat_id)
    finally:
        db.close()
    language_code = (user['lang'] if user is not None else None) or 'en'
    try:
        left = click_packs.left(chat_id, outbox.open_user_rec_links(chat_id))
    except Exception as e:
        logger.warn("pack left after payment:", type(e).__name__, e)
        left = payload_data['k']
    outer_sender(chat_id, [{
        'type': 'text',
        'text': get_message('clickPackBought', language_code).format(episodes=payload_data['k'], left=left),
        'reply_markup': [[{'text': get_message('goBackMenu', language_code), 'callback_data': {'tp': 'menu'}}]]}])
    if config.server:
        from app.controller.builders.adminModule import send_message_to_creator
        send_message_to_creator("New income by Telegram Stars: a pack of %d episodes" % payload_data['k'], level='info')
    return True


def cancel_subscription(user_id, charge_id) -> None:
    """Stop a user's Stars subscription from renewing (the paid period runs to its
    end). editUserStarSubscription is not in pyTelegramBotAPI 4.11: the raw request."""
    apihelper._make_request(bot.token, 'editUserStarSubscription', method='post', params={
        'user_id': int(user_id), 'telegram_payment_charge_id': charge_id, 'is_canceled': True})


def plan_change_notice(chat_id, new_plan, language_code):
    """After the change-plan page switched the user to new_plan: a Stars subscription
    paying for the old plan is canceled (its charges would renew the new plan at the
    old price: short for a dearer one, overpaid for a cheaper one). Returns the line
    and the rows to add to the page's answer, (None, []) when there was nothing.
    Never fails the change: a cancel that failed says how to cancel by hand."""
    try:
        old_plan_id = stars_subscription.cancel_for_plan_change(chat_id, new_plan['id'], cancel_subscription)
    except Exception as e:
        logger.warn("stars subscription cancel on plan change:", chat_id, type(e).__name__, e)
        return get_message('starsSubCancelFailed', language_code), []
    if old_plan_id is None:
        return None, []
    db_users = SQLighter(db_path)
    try:
        old_plan = db_users.getTariffById(old_plan_id) if old_plan_id else None
    finally:
        db_users.close()
    old_name = (plan_name(old_plan['level'], language_code) if old_plan else None) or 'Yourcast'
    rows = []
    if int(new_plan['price'] or 0) > 0:
        rows.append([{'text': get_message('starsSubButton', language_code),
                      'callback_data': {'tp': stars_subscription.OFFER_CALLBACK, 'v': new_plan['id']}}])
    return get_message('starsSubCanceledOnChange', language_code).format(plan=old_name), rows


def create_subscription_link(title, description, payload, stars) -> str:
    """An invoice link Telegram charges every 30 days. Only createInvoiceLink takes
    subscription_period, and pyTelegramBotAPI 4.11 has neither: the raw request."""
    return apihelper._make_request(bot.token, 'createInvoiceLink', method='post', params={
        'title': title, 'description': description, 'payload': payload, 'provider_token': '',
        'currency': STARS_CURRENCY,
        'prices': json.dumps([{'label': title, 'amount': int(stars)}]),
        'subscription_period': stars_subscription.PERIOD_SECONDS})


def open_recurring_page(data: ControllerParams):
    """Pay by a subscription: every plan by a Stars subscription (Relay first, as
    on the Stars page), and Patreon. A running Stars subscription shows its next
    charge instead of the plans: Telegram would charge two."""
    language_code = data['language_code']
    tariff, _balance, time_left, _notify_left = get_tariff_params_by_tg(data['chat_id'], purchase=True)
    text = (get_message('payRecurringBody', language_code)
            + channel_plan.pay_note(data['chat_id'], language_code, database=stars_subscription.db_path))
    menu_keyboard: list[list[InlineButtonData]] = []
    until = stars_subscription.until(data['chat_id'])
    running = tariff['id'] > 0 and time_left is not None and time_left > 0
    if until:
        text += "\n\n" + get_message('starsSubActiveUntil', language_code).format(
            date=datetime.datetime.fromtimestamp(until).strftime('%d.%m.%Y'))
    else:
        rate_x1000 = get_stars_withdraw_rate_x1000()
        db_users = SQLighter(db_path)
        try:
            tariffs = db_users.getTariffs()
        finally:
            db_users.close()
        for plan in tariffs_for_storefront(tariffs, tariff['id']):
            if int(plan['price']) <= 0:
                continue
            menu_keyboard.append([{
                'text': get_message('starsSubPlanButton', language_code).format(
                    plan=plan_name(plan['level'], language_code) or decode_tariff(plan['level'], language_code),
                    stars=stars_for_balance(plan['price'], rate_x1000)),
                'callback_data': {'tp': stars_subscription.OFFER_CALLBACK, 'v': plan['id']}}])
    menu_keyboard.append([{'text': get_message('payViaPatreon', language_code), 'callback_data': {'tp': 'bs_patr'}}])
    if running:
        menu_keyboard.append([{'text': get_message('tariffs', language_code),
                               'callback_data': {'tp': CHANGE_PLAN_CALLBACK}}])
    menu_keyboard.append([go_back_inline_button(language_code)])
    render_messages(data['chat_id'], [{'type': 'text', 'text': text, 'reply_markup': menu_keyboard}])


def send_subscription_offer(data: ControllerParams):
    """A plan by subscription: what it is and its invoice link. The plan is the
    button's ('v'), else the user's own (D-3, plan-off), else Relay. Sold when no
    plan runs or that plan runs: a running other plan would renew itself from
    the charges (as prepaid months). Never twice."""
    language_code = data['language_code']
    db_users = SQLighter(db_path)
    try:
        tariffs = db_users.getTariffs()
        subscription = db_users.getUserSubscriptionByTg(data['chat_id'])
    finally:
        db_users.close()
    try:
        plan_id = int(data['united_data'].get('v') or 0)
    except (TypeError, ValueError):
        plan_id = 0
    if subscription is not None and plan_grants.active_kind(data['chat_id']):
        subscription = None  # a grant's plan is no plan to buy against (db/plan_grants.py): Relay unless named
    if not plan_id and subscription is not None:
        plan_id = int(subscription['tariff_id'] or 0)
    plan = next((_t for _t in tariffs if int(_t['id']) == plan_id), None) if plan_id else None
    source = data['united_data'].get('s')
    delivery = source == delivery_offer.SOURCE  # the pilot's funnel counts its own button only
    # Bronze's page of files (what it delivers, subscription, one-time, every plan): the delivery
    # offer's and the digest's button
    files_page = source in (delivery_offer.SOURCE, analytics_events.DIGEST_SOURCE)
    if delivery:
        delivery_offer.record(data['chat_id'], 'tap')
    if files_page:
        if not plan or plan['level'] != 1 or is_subscription_active(subscription):
            from app.service.payment.paymentModule import open_subscription_tariffs_page
            return open_subscription_tariffs_page(data)
    plan = plan if plan is not None else showcase_tariff(tariffs)
    if plan is None or int(plan['price']) <= 0:
        notify(data['callback'], data['message'], get_message('parsingError', language_code), alert=True)
        return False
    if is_subscription_active(subscription) and int(subscription['tariff_id']) != int(plan['id']):
        notify(data['callback'], data['message'], get_message('starsSubNotForPlan', language_code), alert=True)
        return False
    if stars_subscription.active(data['chat_id']):
        notify(data['callback'], data['message'], get_message('starsSubActive', language_code), alert=True)
        return False
    try:
        rate_x1000 = get_invoice_stars_withdraw_rate_x1000()
        stars = stars_for_balance(plan['price'], rate_x1000)
        payload = create_payload(data['chat_id'], int(plan['price']), stars, rate_x1000,
                                 plan_id=plan['id'], subscription=True, source=delivery_offer.SOURCE if delivery else '')
        name = plan_name(plan['level'], language_code) or 'Yourcast'
        link = create_subscription_link(
            get_message('starsSubTitle', language_code).format(plan=name)[:32],
            get_message('starsSubDescription', language_code).format(plan=name)[:255],
            payload, stars)
    except Exception as e:
        logger.err(e)
        notify(data['callback'], data['message'], get_message('telegram_stars_invoice_error', language_code), alert=True)
        return False
    text = get_message('starsSubOffer', language_code).format(plan=name, stars=stars)
    rows = [[{'text': get_message('starsSubPayButton', language_code).format(stars=stars), 'url': link}]]
    if files_page:
        from app.service.payment.storefront import pay_abroad_row
        text = get_message('deliveryOfferBody', language_code).format(count=plan['notify_count']) + '\n\n' + text
        rows.extend([
            [{'text': f"{get_message('payOnceButton', language_code)} · {stars} ⭐",
              'callback_data': {'tp': 'bs_stars_pay', 'v': plan['id'], 'from_level': 0, 's': source}}],
            pay_abroad_row(language_code, source),
            [{'text': get_message('tariffs', language_code),
              'callback_data': {'tp': CHANGE_PLAN_CALLBACK, 's': source}}],
        ])
    sent = outer_sender(data['chat_id'], [{'type': 'text', 'text': text, 'reply_markup': rows}])
    if delivery and sent:
        delivery_offer.record(data['chat_id'], 'subscription', json.loads(payload)['p'])


def _payment_result_message(result, current_tariff, current_subscription, language_code):
    tariff_str = decode_tariff(current_tariff['level'], language_code)
    tariff_info_message = get_tariff_info_message(
        tariff_str, current_subscription['balance'],
        current_tariff['price'], current_subscription['time_left'],
        current_subscription['notify_count'], language_code)

    if result == 0:
        message = get_message('money_came', language_code) \
            + " " + get_message('subscribe_now', language_code) \
            + "\n\n" + tariff_info_message
    elif result == 1:
        if current_subscription['balance'] >= current_tariff['price']:  # the tick renews at >=
            prolongation = get_message('enough_to_prolongation', language_code)
        else:
            prolongation = get_message('not_enough_to_prolongation', language_code)
        message = get_message('money_came', language_code) \
            + "\n" + prolongation \
            + "\n\n" + tariff_info_message
    elif result == 2:
        message = get_message('money_came', language_code) \
            + " " + get_message('tariff_prolonged', language_code) \
            + "\n\n" + tariff_info_message
    elif result == 3:
        message = get_message('money_came', language_code) \
            + " " + get_message('not_enough_to_prolongation', language_code) \
            + "\n\n" + tariff_info_message
    else:
        message = get_message('money_came', language_code)

    return message


def process_successful_payment(
        chat_id: int, currency: str, total_amount: int, payload: bytes | str,
        charge_id: str, provider_charge_id: str | None = None,
        recurring: str | None = None, subscription_until: float | None = None):
    """recurring: 'first' or 'renewal' for a subscription's charges (each has its own
    charge id and is credited once); subscription_until: when its paid period ends."""
    ok, error = validate_payment_payload(payload, chat_id, currency, total_amount)
    if not ok:
        logger.err(error)
        return False

    payload_data = parse_payload(payload)
    if payload_data is None:
        return False
    if payload_data['k']:
        return _process_pack_payment(chat_id, payload_data, charge_id, provider_charge_id)
    if payload_data['e']:
        return _process_ai_once_payment(chat_id, payload_data, charge_id, provider_charge_id)
    subscription = bool(payload_data['u'])

    db = SQLighter(config.db_path)
    try:
        user = db.get_user_by_tg(chat_id)
        if user is None:
            logger.err("Telegram Stars payment user not found", chat_id)
            return False

        result_data = db.applyPaymentReplenishmentOnce(
            user, STARS_SERVICE_TYPE, charge_id, datetime.datetime.now(),
            # a plan a subscription charge turns on outlasts the next charge (stars_subscription)
            payload_data["b"], config.tariff_period + (stars_subscription.GRACE_HOURS if subscription else 0),
            invoiceHash=f"{payload_data['p']}:{payload_data['r']}:{provider_charge_id or ''}",
            status="paid", **purchase.credit_args(purchase.from_payload(payload_data, payload_data["b"])))
        if result_data['already_processed']:
            return False
    finally:
        db.close()

    if payload_data['x'] == delivery_offer.SOURCE and recurring != 'renewal' and result_data['result_mode'] == 2:
        delivery_offer.record(chat_id, 'activated', payload_data['p'])
    if subscription:
        try:
            stars_subscription.note_charge(
                user['telegramId'], subscription_until or time.time() + stars_subscription.PERIOD_SECONDS,
                payload_data['p'], charge_id if recurring != 'renewal' else None,
                plan_id=payload_data['v'] or None, cents=payload_data['b'])
        except Exception as e:
            logger.warn("stars subscription flag:", type(e).__name__, e)

    analytics_events.track(user['telegramId'], 'payment', {
        'method': STARS_SERVICE_TYPE, 'amount_cents': payload_data['b'],
        'charged_cents': charged_cents(payload_data['b'], payload_data['d']), 'plan': payload_data['v'] or None,
        'months': payload_data['m'], 'offer': payload_data['o'] or None,
        'recurring': recurring if subscription else None})
    # the balance is in; the referral bonus goes before any message can fail
    refer_tg_id, award_message = award_referrer_for_payment(user['telegramId'])

    language_code = user['lang'] if user['lang'] is not None else 'en'
    message = _payment_result_message(
        result_data['result_mode'], result_data['current_tariff'],
        result_data['current_subscription'], language_code)
    buttons = [[
        {'text': get_message('tariffs', language_code), 'callback_data': {'tp': 'bs_trfs'}},
        {'text': get_message('goBackMenu', language_code), 'callback_data': {'tp': 'menu'}}
    ], invite_row(chat_id, language_code)]
    outer_sender(chat_id, [{'type': 'text', 'text': message, 'reply_markup': buttons}])

    if award_message is not None:
        try:
            outer_sender(refer_tg_id, [{'type': 'text', 'text': award_message}])
        except Exception as e:
            logger.warn("referral award notice:", type(e).__name__)

    if config.server:
        from app.controller.builders.adminModule import send_message_to_creator
        send_message_to_creator("New income by Telegram Stars", level='info')

    return True
