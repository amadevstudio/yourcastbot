# -*- coding: utf-8 -*-
import json
import re
from typing import TypedDict

import config
from app.controller.builders import onboarding, podcastModule, recsModule
from app.controller.general.notify import notify
from app.i18n.messages import get_message
from app.repository.storage import storage
from app.routes.ptypes import ControllerParams
from app.service import analytics_events
from app.service.payment import paymentSafeModule
from app.service.podcast.subscription import add_sub
from app.service.record.share import SHARE_MARK
from db.sqliteAdapter import SQLighter
from lib.markup import telegram_html
from lib.telegram.general.message_master import render_messages, message_editor, MessageStructuresInterface
from lib.tools.logger import logger

# t.me/<bot>?start=src_ph: where a launch post's reader came from, the /start screen as usual
SOURCE_LINK = re.compile(r'src_([a-z0-9_-]{1,32})', re.IGNORECASE)
# t.me/<bot>?start=_tgr_<referrer>: a Telegram affiliate's link (Stars affiliate program,
# the client config's starref_start_param_prefixes); Telegram pays the affiliate, the bot only notes it
AFFILIATE_PREFIX = '_tgr_'
AFFILIATE_SOURCE = 'affiliate'


# t.me/<bot>?start=<action>_...: a podcast's page or an episode to send (action_processing)
PODCAST_ACTIONS = ('podcast', 'podcastItunes')
EPISODE_ACTIONS = ('episode', 'episodeItunes')


def link_source(start_data: str) -> str | None:
    if start_data.startswith(AFFILIATE_PREFIX):
        return AFFILIATE_SOURCE
    found = SOURCE_LINK.fullmatch(start_data)
    return found.group(1).lower() if found else None


def read_link(start_data: str) -> tuple[str | None, list[str], str]:
    """(action, its parameters, the source) of a /start parameter that is neither an inviter nor a source
    link. Anything that is no action of ours (a bot directory adds its own: ?start=storebot) is a bare
    /start with the source it names: it used to skip the start screen, and nothing came at all."""
    action, *params = start_data.split('_')
    if action in PODCAST_ACTIONS and params and params[0].isdigit():
        return action, params, 'podcast_link'
    if (action in EPISODE_ACTIONS and len(params) >= 3 and params[0].isdigit() and params[1]
            and params[2].isdigit()):
        return action, params, 'share' if SHARE_MARK in params[3:] else 'episode_link'
    return None, [], start_data.lower() if re.fullmatch(r'[A-Za-z0-9_-]{1,32}', start_data) else 'other'


def start(data: ControllerParams):
    welcome_message = construct_welcome_message(data['language_code'], data['chat_id'], intro=True)

    # a command's screen is a new message: a newcomer's welcome plan (sent just before,
    # referral_processing) would else be edited into this screen and never read
    render_messages(data['chat_id'], message_structures=welcome_message, resending=bool(data['is_command']))

    if data['is_command']:
        storage.clear_user_storage(data['chat_id'])


def referral_processing(data: ControllerParams, refer_id: int | None, action_mode: bool = False,
                        source: str | None = None):
    db_users = SQLighter(config.db_path)

    # A link names its inviter: only an existing user other than oneself.
    # get_user_by_tg (in giveAward) would create a row for any number in the link.
    if refer_id is not None and (
            int(refer_id) == int(data['chat_id']) or not db_users.user_exists_tg(refer_id)):
        refer_id = None

    # регистрируем, если он ещё нет, с учётом рефералки
    is_new_user, is_by_refer = db_users.register_new_user(
        data['chat_id'], data['language_code'], refer_id)
    # the first link a user came by stays: a later one is not where they came from
    if is_new_user and source is not None:
        db_users.set_user_flag(data['chat_id'], 'source', source)

    if is_by_refer is True and refer_id is not None:
        result_message_for_refer = paymentSafeModule.giveAward(refer_id, data['chat_id'], 'reged')
    else:
        result_message_for_refer = None

    db_users.close()

    # даём платную подписку на неделю новому или на пару дней при /start
    # подписываем их на Ted Talks Daily
    # a friend's link (an existing user, not oneself) makes the welcome plan longer
    welcome_message = paymentSafeModule.giveAward(
        data['chat_id'], 0, "new", invited=result_message_for_refer is not None)
    if welcome_message is not None:
        # подписка на ted talks daily (только при выдаче награды, то есть в первый раз)
        pc_name, _ = add_sub(data['chat_id'], 21, 160904630, 'itunes', start_trial=False)
        if pc_name is not None:
            welcome_message += "\n\n" + \
                               get_message(
                                   "weAlsoSignedYouOnPodcastName", data['language_code']) \
                               % (config.botName, "21", "Ted Talks Daily")

    # не забудьте посетить welcome, если открытие бота по ссылке (только при выдаче награды, то есть в первый раз)
    if action_mode:
        if welcome_message is not None:
            welcome_message += "\n\n" + get_message(
                "dontForgetToVisitStart", data['language_code'])

    # По вашей ссылке зарегистрировались
    if result_message_for_refer is not None:
        render_messages(refer_id, [{
            'type': 'text',
            'text': result_message_for_refer
        }], True)
    # Отправка приветственного сообщения
    if welcome_message is not None:
        render_messages(data['chat_id'], [{
            'type': 'text',
            'text': welcome_message,
            'reply_markup': [[{
                'text': get_message("goToSearch", data['language_code']),
                'callback_data': {'tp': 'search'},
            }]]
        }], True)

    return is_new_user, is_by_refer


class StartRelatedParamsType(TypedDict):
    action: str | None
    is_new_user: bool
    is_by_refer: bool
    source: str | None


def start_related_options(data: ControllerParams) -> StartRelatedParamsType:
    action: str | None = None  # Открытие подкаста или выпуска из бота
    refer_id = None
    source = None
    action_params = []

    # a button of the welcome screen (wPick, wSub) is routed as 'start' too: its message is the
    # bot's own text, not a /start command, and its parameters must not be read from it
    if data['route_name'] != 'start' or data['callback'] is not None:
        return {
            'action': None,
            'is_new_user': False,
            'is_by_refer': False,
            'source': None
        }

    if data['message'] is not None:
        start_data = data['message'].text[7:]
        if start_data != '':
            # реферальный пользователь
            try:
                refer_id = int(start_data)
            except ValueError:
                # a source link is no action: the start route runs as for a bare /start
                source = link_source(start_data)
                if source is None:
                    action, action_params, source = read_link(start_data)

    is_new_user, is_by_refer = referral_processing(data, refer_id, action is not None, source)
    action_processing(data, action, *action_params)

    return {
        'action': action,
        'is_new_user': is_new_user,
        'is_by_refer': is_by_refer,
        'source': source
    }


def action_processing(data: ControllerParams, action: str | None, *action_params: str):
    if action is not None:
        # открываем подкаст, если ссылка на канал
        try:
            if action in PODCAST_ACTIONS and len(action_params) > 0 and data['message'] is not None:
                action_uniq_id = int(action_params[0])
                storage.del_user_state(data['chat_id'])
                storage.add_user_state(data['chat_id'], 'menu')
                storage.add_user_state(data['chat_id'], 'podcast')

                if action == "podcast":
                    data['message'].text = json.dumps({"id": action_uniq_id})
                elif action == "podcastItunes":
                    data['message'].text = json.dumps({"sId": action_uniq_id, "service": "itunes"})

                podcastModule.channel_query(data)

            elif action in EPISODE_ACTIONS and len(action_params) > 0:
                channel = int(action_params[0])
                prev_hash = action_params[1]
                from_num = int(action_params[2])

                storage.del_user_state(data['chat_id'])
                storage.add_user_state(data['chat_id'], "menu")

                if action == "episode":
                    episode_data = {"id": channel, "prev_hash": prev_hash, "from_num": from_num}
                elif action == "episodeItunes":
                    episode_data = {"sId": channel, "service": "itunes", "prev_hash": prev_hash, "from_num": from_num}
                else:
                    episode_data = {}

                recsModule.send_record_by_hash_using_start(data, episode_data)
                analytics_events.episode_opened_by_link(data['chat_id'], shared=SHARE_MARK in action_params[3:])

        except Exception as e:
            logger.err(e)


def construct_welcome_message(language_code, chat_id=None, intro=False) -> list[MessageStructuresInterface]:
    # popular podcasts in the user's language as checkboxes, a tap subscribes to one
    top_list, mark, ticked = onboarding.picker(language_code, chat_id)
    return onboarding.welcome_message(language_code, top_list, ticked, mark, intro=intro)


def _redraw(data: ControllerParams, screen: list[MessageStructuresInterface]):
    if data['callback'] is not None and data['callback'].message is not None:
        try:
            message_editor(data['chat_id'], screen[0], data['callback'].message.message_id)
            return
        except Exception:
            pass
    render_messages(data['chat_id'], screen)


def show_picker(data: ControllerParams, toast: str = ''):
    """Open the picker or redraw it when an older button is out of date."""
    notify(data['callback'], data['message'], toast)
    intro = onboarding.from_intro(data['callback'].data if data['callback'] else None)
    _redraw(data, construct_welcome_message(data['language_code'], data['chat_id'], intro))


def toggle_pick(data: ControllerParams):
    # a tap is the subscription (ticks were left unsubscribed): a ticked one again unsubscribes
    index, _, checksum, mark = onboarding.read_tap(data['callback'].data if data['callback'] else None)
    if mark is None:
        return show_picker(data)
    top_list, mark, ticked = onboarding.picker(data['language_code'], data['chat_id'], mark)
    if index is None or index >= len(top_list) or checksum != onboarding.list_checksum(top_list):
        return show_picker(data)
    row, note = top_list[index], None
    if row['id'] in ticked:
        notify(data['callback'], data['message'], '')
        onboarding.unsubscribe(data['chat_id'], row)
        ticked.discard(row['id'])
    elif onboarding.subscribe_room(data['chat_id']) == 0:
        notify(data['callback'], data['message'], get_message('freeLimitReached', data['language_code']).format(
            limit=config.max_subscriptions_without_tariff), alert=True)
        return
    else:
        notify(data['callback'], data['message'], get_message("welcomeSubscribing", data['language_code']))
        done, failed, over = onboarding.subscribe(data['chat_id'], [row])
        if done:
            ticked.add(row['id'])
            recsModule.send_latest_episode_later(row['id'], data['chat_id'], data['language_code'])
        elif failed or over:
            note = onboarding.result_message(data['language_code'], [], failed, over)[0]['text']
    _redraw(data, onboarding.welcome_message(
        data['language_code'], top_list, ticked, mark, note, onboarding.from_intro(data['callback'].data)))


def subscribe_picked(data: ControllerParams):
    _, mask, checksum, mark = onboarding.read_tap(data['callback'].data if data['callback'] else None)
    if mark is not None:
        # "Done": the ticks are subscribed already, this sums them up
        top_list, mark, ticked = onboarding.picker(data['language_code'], data['chat_id'], mark)
        if checksum != onboarding.list_checksum(top_list):
            return show_picker(data, get_message("screenOutdated", data['language_code']))
        names = [telegram_html.plain_text(row['name']) for row in top_list if row['id'] in ticked]
        if not names:
            notify(data['callback'], data['message'], get_message("welcomePickNothing", data['language_code']))
            return
        notify(data['callback'], data['message'], '')
        _redraw(data, onboarding.result_message(data['language_code'], names, [], []))
        return
    # a button drawn before: its ticks were never subscribed, subscribe them now
    top_list = onboarding.top_podcasts(data['language_code'], data['chat_id'])
    if checksum != onboarding.list_checksum(top_list):
        return show_picker(data, get_message("screenOutdated", data['language_code']))
    rows = onboarding.picked(top_list, mask)
    if not rows:
        notify(data['callback'], data['message'], get_message("welcomePickNothing", data['language_code']))
        return
    notify(data['callback'], data['message'], get_message("welcomeSubscribing", data['language_code']))
    done, failed, over = onboarding.subscribe(data['chat_id'], rows)
    _redraw(data, onboarding.result_message(data['language_code'], done, failed, over))


def maintenance(data: ControllerParams):
    render_messages(data['chat_id'], [{
        'type': 'text', 'text': get_message("maintenance", data['language_code'])
    }], True)

    # Don't change state after
    return False
