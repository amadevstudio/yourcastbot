import math
from typing import TypedDict, Tuple

from app.i18n.messages import get_message
from config import db_path
from config import (
    tariff_ref_period, tariff_ref_no_subscription_period,
    tariff_ref_notifies, tariff_ref_sub_period, tariff_ref_invitee_period,
    tariff_new_user_period, tariff_secret_start_cmd_period,
    tariff_period)
from db import plan_grants
from lib.tools.logger import logger
from db.sqliteAdapter import SQLighter, TARIFF_NO_ROW, tariff_state


def prepare_price(price, ensurement: float = 0) -> float:
    prepared_price: float = round((int(price) + int(ensurement)) / 100, 2)
    return prepared_price


def money_text(cents, ensurement: float = 0) -> str:
    """Dollars for a message: 5, 4.50, 0 (prepare_price printed 5.0 and 0.0)."""
    value = prepare_price(cents, ensurement)
    return "%d" % value if value == int(value) else "%.2f" % value


def days_left_text(time_left) -> str:
    """Whole days left on a plan, for our HTML messages.

    Under a day is "&lt;1": a bare "<1" is a tag to Telegram, which refused the
    whole menu on a trial's last day (2026-10-27) and the payment notices with it.
    """
    if 0 < time_left < 24:
        return "&lt;1"
    return str(math.floor(time_left / 24))


def is_subscription_active(subscription):
    return subscription is not None and (subscription['tariff_id'] > 0 and subscription['time_left'] > 0)


def get_tariff_info_message(
        tariff_str, balance, price, time_left, notify_left, language_code):
    tariff_info_message = "<b>" + \
                          get_message("curr_tariff", language_code) + ": " + tariff_str + \
                          "</b>" + "\n"
    tariff_info_message += "<b>" + \
                           (get_message(
                               "curr_balance", language_code) % money_text(balance)) + "</b>"
    if balance < price:
        tariff_info_message += " " + \
            get_message("not_enough_for_renewal", language_code) \
            % money_text(price - balance, 0.5)
    tariff_info_message += "\n"
    if time_left is not None:
        tariff_info_message += get_message("days_left", language_code) % days_left_text(time_left)
    tariff_info_message += "\n"
    if notify_left is not None:
        if notify_left == -1:
            notify_left = get_message("unlimited", language_code)
        tariff_info_message += get_message("notify_left", language_code) % str(notify_left)

    return tariff_info_message


class TariffParams(TypedDict):
    id: int
    level: int
    price: int
    notify_count: int
    compression: int


class PaymentApplyResult(TypedDict):
    result_mode: int
    current_tariff: TariffParams
    current_subscription: dict


def apply_balance_replenishment(db: SQLighter, user, amount_cents: int) -> PaymentApplyResult:
    chat_tg_id = user['telegramId']

    current_subscription = db.getUserSubscriptionByTg(chat_tg_id)
    if current_subscription is None:
        current_tariff = None
    else:
        current_subscription = {
            'id': current_subscription['id'],
            'uid': current_subscription['uid'],
            'tariff_id': current_subscription['tariff_id'],
            'balance': current_subscription['balance'],
            'time_left': current_subscription['time_left'],
            'notify_count': current_subscription['notify_count']
        }
        current_tariff = db.getTariffById(current_subscription['tariff_id'])
    if current_tariff is None:
        current_tariff = {'id': 0, 'level': 0, 'price': 0, 'notify_count': 0, 'compression': 0}

    if current_subscription is None or current_subscription['id'] == 0:
        balance = int(amount_cents)
        db.subscribeUserToTariffByTg(chat_tg_id, 0, balance, 0, 0)
        current_subscription = {
            'balance': balance,
            'time_left': 0,
            'notify_count': 0
        }
        result_mode = 0

    elif current_subscription['time_left'] > 0:
        new_user_balance = current_subscription['balance'] + int(amount_cents)
        db.subscribeUserToTariffByTg(
            chat_tg_id, current_subscription['tariff_id'],
            new_user_balance, current_subscription['time_left'],
            current_subscription['notify_count'])
        current_subscription['balance'] = new_user_balance
        result_mode = 1

    else:
        new_user_balance = current_subscription['balance'] + int(amount_cents)
        if current_tariff['price'] != 0:
            if new_user_balance >= current_tariff['price']:
                new_user_balance -= current_tariff['price']
                db.subscribeUserToTariffByTg(
                    chat_tg_id, current_subscription['tariff_id'],
                    new_user_balance, tariff_period,
                    current_tariff['notify_count'])
                current_subscription['balance'] = new_user_balance
                current_subscription['time_left'] = tariff_period
                current_subscription['notify_count'] = current_tariff['notify_count']
                result_mode = 2
            else:
                db.subscribeUserToTariffByTg(
                    chat_tg_id, current_subscription['tariff_id'],
                    new_user_balance, current_subscription['time_left'], 0)
                current_subscription['balance'] = new_user_balance
                current_subscription['notify_count'] = 0
                result_mode = 3
        else:
            db.subscribeUserToTariffByTg(
                chat_tg_id, current_subscription['tariff_id'],
                new_user_balance, current_subscription['time_left'], 0)
            current_subscription['balance'] = new_user_balance
            result_mode = 0

    if result_mode == 2:
        from app.jobs.relay_remind import clear_relay_d3_sent
        clear_relay_d3_sent(chat_tg_id)

    return {
        'result_mode': result_mode,
        'current_tariff': current_tariff,
        'current_subscription': current_subscription
    }


def get_tariff_params_by_tg(
        telegram_id: int, purchase=False, database=None) -> Tuple[TariffParams, int, int, int]:
    """(tariff, balance, hours left, deliveries left). `purchase`: as the pages that sell a plan see it,
    where a grant's plan (db/plan_grants.py) is no plan (what is bought replaces it): its balance only."""
    target = db_path if database is None else database
    db = SQLighter(target)
    subscription = db.getUserSubscriptionByTg(telegram_id)
    if subscription is not None and purchase and plan_grants.active_kind(telegram_id, database=target):
        subscription = {"tariff_id": 0, 'balance': subscription['balance'], 'time_left': 0, 'notify_count': 0}
    if subscription is None:
        subscription = {
            "tariff_id": 0, 'balance': 0, 'time_left': 0, 'notify_count': 0}
    tariff = db.getTariffById(subscription['tariff_id'])
    db.close()

    if tariff is None:
        tariff = {
            "id": 0, "level": 0, "price": 0, "notify_count": 0, "compression": 0}
    balance = subscription['balance']
    time_left = subscription['time_left']
    notify_left = subscription['notify_count']

    return tariff, balance, time_left, notify_left


def decode_tariff(tariff_lvl, language_code):
    if tariff_lvl == 0:
        tariff_str = get_message("not_selected", language_code)
    elif tariff_lvl == 1 or tariff_lvl == 2 or tariff_lvl == 3:
        tariff_str = get_message("tariff_lvl" + str(tariff_lvl), language_code)
    else:
        tariff_str = get_message("not_selected", language_code)

    return tariff_str


def notify_count_after_referral(notify_count, bonus) -> int:
    """Referral bonus on top of the current notify_count; -1 is unlimited and stays so."""
    if int(notify_count) == -1:
        return -1
    return int(notify_count) + int(bonus)


def award_referrer_for_payment(invitee_tg_id, database=None):
    """(referrer chat id, message) for an invitee's payment, or (None, None).

    Once per invitee, whatever the pay method: the referrer is taken off the
    invitee (claim_referrer) before the award, so a webhook retry or a second
    payment awards nothing. A crash in between loses one bonus, never doubles it.
    """
    from db.tariff_rows import ever_paid
    target = db_path if database is None else database
    if not ever_paid(invitee_tg_id, target):
        # a top-up below any plan's price is no payment for a plan: the inviter waits for one
        return None, None
    db = SQLighter(target)
    try:
        refer_tg_id = db.claim_referrer(invitee_tg_id)
    finally:
        db.close()
    if refer_tg_id is None:
        return None, None
    return refer_tg_id, giveAward(refer_tg_id, invitee_tg_id, 'replenished', database=target)


# Дать подарок за приглашение или начало использование
# A first command other than /start (/search, /menu from the bot's menu) creates
# the user with no plan; podcasts they subscribe to before /start used to make a
# newcomer "returning" (tariff_secret_start_cmd_period, 2 days instead of 14).
NEWCOMER_HOURS = 24


def _has_own_show(db, telegram_id) -> bool:
    """A subscription to a show other than the welcome one /start gives."""
    from app.service.payment.plan_end import WELCOME_CHANNEL_ID
    return db.cursor.execute(
        "SELECT 1 FROM user_channel_cs WHERE user_telegram_id = ? AND channel_id != ? LIMIT 1",
        (int(telegram_id), WELCOME_CHANNEL_ID)).fetchone() is not None


def _joined_recently(db, telegram_id) -> bool:
    """The user row is younger than NEWCOMER_HOURS (users.created_at; NULL for old users)."""
    row = db.cursor.execute(
        "SELECT created_at >= datetime('now', ?) FROM users WHERE telegramId = ?",
        ('-%d hours' % NEWCOMER_HOURS, str(telegram_id))).fetchone()
    return bool(row and row[0])


AWARD_TRIES = 3


def _award_row(mode, current, granted, db):
    """((tariff_id, balance, time_left, notify_count), message key) of a referral award, from the
    referrer's row as read; `granted`: a grant holds it and ends with the award (its days are none)."""
    if mode == 'reged':  # приглашённый начал пользоваться
        if granted:
            # +days of a free Bronze that runs with no end would end it in days: Relay for them instead
            # (Check turns the free Bronze on again after)
            extreme = db.getExtremeTariff('max')
            return ((extreme['id'], current['balance'], int(tariff_ref_period), extreme['notify_count']),
                    "award_with_s_new_user")
        if current is None:
            extreme = db.getExtremeTariff('min')
            # по вашей ссылке зарегался реферал, теперь у вас бронза
            return ((extreme['id'], 0, tariff_ref_no_subscription_period, extreme['notify_count']),
                    "award_without_s_new_user")
        # по вышей ссылке зарегался, текущие условия улучшены
        return ((current['tariff_id'], current['balance'],
                 int(current['time_left']) + int(tariff_ref_period),
                 notify_count_after_referral(current['notify_count'], tariff_ref_notifies)),
                "award_with_s_new_user")
    # приглашённый купил подписку: максимальный тариф на х дней, или улучшен до него и продлён на х
    extreme = db.getExtremeTariff('max')
    if current is None:
        return ((extreme['id'], 0, tariff_ref_sub_period, extreme['notify_count']),
                "award_without_s_subscribed")
    days = 0 if granted else int(current['time_left'])
    return ((extreme['id'], current['balance'], days + int(tariff_ref_sub_period), extreme['notify_count']),
            "award_with_s_subscribed")


def giveAward(refer_tg_id, refered_tg_id, mode, invited=False, database=None):
    if not mode:
        mode = 'reged'

    target = db_path if database is None else database
    db = SQLighter(target)
    user = db.get_user_by_tg(refer_tg_id)

    if user is None:
        return None

    message = ""
    language_code = user['lang'] if user['lang'] is not None else 'en'

    # a grant's plan (db/plan_grants.py) is no plan to an award: it ends, the award's days count from none
    # (its check would take days on top of it back). The row is read, the award computed and written
    # only while the row is still the one read, the grant's end with it: a payment in between (the
    # referrer's own Stars) was overwritten, and two awards at once gave one.
    if mode in ('reged', 'replenished'):
        for _attempt in range(AWARD_TRIES):
            current_subscription = db.getUserSubscriptionByTg(refer_tg_id)
            seen = tariff_state(current_subscription)
            granted = db.has_plan_grant(user['id'])
            row, key = _award_row(mode, current_subscription, granted, db)
            if db.subscribeUserToTariffByTg(refer_tg_id, *row, expected=seen,
                                            end_grant='award' if granted else None,
                                            restore_grant=False):
                message += get_message(key, language_code)
                break
        else:
            logger.err("giveAward: the row kept changing", refer_tg_id, mode)
            db.close()
            return None

    # новым пользователям — подписка
    if mode == 'new':
        pc_count = db.select_users_subs_count(refer_tg_id)
        newcomer = pc_count == 0 or _joined_recently(db, refer_tg_id)

        if newcomer:
            on_period = tariff_new_user_period
            if invited:
                # a friend's link: the welcome plan is longer
                on_period += tariff_ref_invitee_period
                message += get_message("award_welcome_invited", language_code).format(
                    days=tariff_ref_invitee_period // 24) + "\n\n"
        else:
            on_period = tariff_secret_start_cmd_period
            message += get_message("secret_award_welcome", language_code)

        current_subscription = db.getUserSubscriptionByTg(refer_tg_id)

        if current_subscription is None and newcomer and not _has_own_show(db, refer_tg_id):
            # the trial waits for the chat's first show of its own (app/service/plan/trial.py): the
            # "no plan" row now (a second /start gives nothing), the plan with that subscription
            from app.service.plan.trial import PENDING_FLAG, days_args
            if not db.subscribeUserToTariffByTg(refer_tg_id, 0, 0, 0, 0, expected=TARIFF_NO_ROW):
                db.close()
                return None  # a row made meanwhile (a second /start): as a row that was there
            db.set_user_flag(refer_tg_id, PENDING_FLAG, int(on_period))
            db.close()
            return message + get_message("award_welcome_pending", language_code).format(**days_args(on_period, language_code))
        if newcomer:
            message += get_message("award_welcome", language_code)

        if current_subscription is None:
            extreme = db.getExtremeTariff('max')

            if not db.subscribeUserToTariffByTg(
                    refer_tg_id, extreme['id'], 0,
                    on_period, extreme['notify_count'], expected=TARIFF_NO_ROW):
                db.close()
                return None

        else:
            db.close()
            return None
        # db.subscribeUserToTariffByTg(
        # 	refer_tg_id, extreme['id'],
        # 	current_subscription['balance'],
        # 	int(current_subscription['time_left']) + int(tariff_new_user_period),
        # 	extreme['notify_count'])
        # # реферал купил подписку, тариф улучшен до максимального и продлён на х
        # message += get_message("award_welcome", language_code)

    db.close()
    tariff, balance, time_left, notify_left = get_tariff_params_by_tg(refer_tg_id, database=target)
    tariff_str = decode_tariff(tariff['level'], language_code)
    message += "\n\n" + get_tariff_info_message(
        tariff_str, balance, tariff['price'], time_left, notify_left, language_code)

    return message
