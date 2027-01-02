import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Callable, Tuple

import telethon.events
from telethon import events
from telethon.tl import types as tl_types
from telethon.tl.functions.messages import SetBotPrecheckoutResultsRequest

import config
from agent.bot_telethon import thonbot
from app.controller.builders import opmlModule, welcomeModule, searchModule
from app.core.balancers import telebotAnswerer
from app.core.balancers.telebotAnswerer import TelebotBalancer
from app.core.controller import construct_params, empty_state_input_state_corrector
from app.core.navigation import goBackModule
from app.jobs.podcastsUpdater import logger
from app.repository.storage import storage
from app.routes.routes_list import AvailableActions
from app.routes.ptypes import Chat, User, ForwardedFrom, Message, Callback, HandleInThreadParams, Inline
from app.routes.routes import AvailableRoutes, RouteMap, takes_text
from app.service import chat_status
from app.service.payment import starsPaymentModule, stars_refund
from app.service.podcast import opml
from app.service.user.language import sender_language
from lib.python import dict_tools

# !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
# HELPERS
# !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!


def get_tp(data):
    try:
        return json.loads(data)['tp']
    except Exception as e:
        logger.err(e)
        return ""


async def get_call_and_message(event: telethon.events.NewMessage.Event | telethon.events.CallbackQuery.Event) \
        -> Tuple[Callback | None, Message | None]:
    if hasattr(event, 'data'):
        callback = await get_callback(event)
        return callback, callback.message
    else:
        message = await get_message(event)
        return None, message


async def get_message(event: telethon.events.NewMessage.Event) -> Message | None:
    user: User = User(sender_language(await event.get_sender(), event.chat_id))

    chat: Chat = Chat(event.chat_id)

    message: Message = Message(event.message.id, chat, user, event.text, event.message.fwd_from)

    # если переслано, получает id, откуда
    if event.message.fwd_from:
        if hasattr(event.message.fwd_from.from_id, "channel_id"):
            # В наборе данных указано без -100
            message.fwd_from = ForwardedFrom(f"-100{event.message.fwd_from.from_id.channel_id}")

    return message


async def get_callback(event: telethon.events.CallbackQuery.Event) -> Callback:
    user: User = User(sender_language(await event.get_sender(), event.chat_id))
    chat: Chat = Chat(event.chat_id)

    callback: Callback = Callback(event.original_update.query_id, event.data, user, chat)

    event_message: telethon.events.NewMessage.Event.Message | None = await event.get_message()
    if event_message:
        event_message_sender = await event_message.get_sender()
        callback.message = Message(
            event_message.id, Chat(event_message.chat_id), User(sender_language(event_message_sender, event_message.chat_id)),
            event_message.text, event_message.fwd_from)

    return callback


async def get_inline(event: telethon.events.InlineQuery.Event) -> Inline:
    return Inline(
        event.original_update.query_id, event.original_update.user_id,
        event.original_update.query, event.original_update.offset)


# TODO: remove
# Проверка на соответствие состояния
def test_message(event, state):
    pass


def test_call(event, state):
    if not (hasattr(event, 'query')):
        return False

    try:
        chat_id = event.chat_id
        return storage.get_user_curr_state(chat_id) == state

    except Exception:
        return False


def get_payment_chat_id(message) -> int | None:
    peer_id = getattr(message, 'peer_id', None)
    if hasattr(peer_id, 'user_id'):
        return peer_id.user_id

    from_id = getattr(message, 'from_id', None)
    if hasattr(from_id, 'user_id'):
        return from_id.user_id

    return None


t_answer_sender: TelebotBalancer | None = None


def initialize_routes(t_answer_sender_outer: TelebotBalancer, answer_sender_queue, threads_to_watch):
    global t_answer_sender
    t_answer_sender = t_answer_sender_outer

    def handle_event_in_thread(params: HandleInThreadParams):
        global t_answer_sender
        if isinstance(t_answer_sender, threading.Thread):
            if not t_answer_sender.is_alive():
                t_answer_sender = telebotAnswerer.TelebotBalancer(
                    answer_sender_queue, threads_to_watch)
            t_answer_sender.main_queue.put(params)

    @thonbot.on(events.Raw(tl_types.UpdateBotPrecheckoutQuery))
    async def telegram_stars_precheckout(update: tl_types.UpdateBotPrecheckoutQuery):
        try:
            # an offer's check reads the database: off the event loop
            success, error = await asyncio.get_running_loop().run_in_executor(
                None, starsPaymentModule.validate_precheckout_payload,
                update.payload, update.user_id, update.currency, update.total_amount)
        except Exception as e:
            logger.err(e)
            success, error = False, "Invalid payment payload"
        try:
            await thonbot(SetBotPrecheckoutResultsRequest(
                query_id=update.query_id,
                success=success,
                error=error if not success else None))
        except Exception as e:
            logger.err(e)

    @thonbot.on(events.Raw((tl_types.UpdateNewMessage, tl_types.UpdateNewChannelMessage)))
    async def telegram_stars_successful_payment(update):
        message = getattr(update, 'message', None)
        action = getattr(message, 'action', None)
        if not isinstance(action, tl_types.MessageActionPaymentSentMe):
            return

        chat_id = get_payment_chat_id(message)
        if chat_id is None:
            logger.err("Telegram Stars successful payment without user chat id")
            return

        charge_id = getattr(action.charge, 'id', None)
        if charge_id is None:
            logger.err("Telegram Stars successful payment without charge id")
            return

        # a Stars subscription: the first charge and each renewal (the same payload)
        recurring = ('first' if getattr(action, 'recurring_init', None)
                     else 'renewal' if getattr(action, 'recurring_used', None) else None)
        until = getattr(action, 'subscription_until_date', None)

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            partial(
                starsPaymentModule.process_successful_payment,
                chat_id,
                action.currency,
                action.total_amount,
                action.payload,
                charge_id,
                getattr(action.charge, 'provider_charge_id', None),
                recurring=recurring,
                subscription_until=until.timestamp() if until else None))

    @thonbot.on(events.Raw((tl_types.UpdateNewMessage, tl_types.UpdateNewChannelMessage)))
    async def telegram_stars_refunded_payment(update):
        message = getattr(update, 'message', None)
        action = getattr(message, 'action', None)
        if not isinstance(action, tl_types.MessageActionPaymentRefunded):
            return
        charge_id = getattr(getattr(action, 'charge', None), 'id', None)
        if charge_id is None:
            logger.err("Telegram Stars refund without charge id")
            return
        # the charge id names the payment and its user (db/stars_refund.py)
        refund = await asyncio.get_running_loop().run_in_executor(
            None, stars_refund.process_refund, charge_id, 'message')
        if refund is None:
            logger.warn("Telegram Stars refund of no paid payment", charge_id, get_payment_chat_id(message))

    # one thread: "blocked" and "let back" seconds apart are written in the order they came
    chat_status_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='chat_status')

    @thonbot.on(events.Raw(tl_types.UpdateBotStopped))
    async def bot_stopped(update: tl_types.UpdateBotStopped):
        try:
            await asyncio.get_running_loop().run_in_executor(
                chat_status_writer, chat_status.changed, update.user_id, bool(update.stopped))
        except Exception as e:  # a refused message marks the chat later
            logger.warn("Bot stopped update:", type(e).__name__, e)

    # Outer middlewares
    # Catch all message when under maintenance
    if config.maintenance:
        async def maintenance_catcher(event: telethon.events.NewMessage.Event | telethon.events.CallbackQuery.Event):
            callback, message = await get_call_and_message(event)
            method_params = construct_params(callback, message, None)
            handle_event_in_thread(
                {'action': welcomeModule.maintenance, 'data': method_params})

        thonbot.add_event_handler(maintenance_catcher, events.NewMessage(incoming=True))
        thonbot.add_event_handler(maintenance_catcher, events.CallbackQuery())
        return

    from app.service.ai import voice

    async def voice_file(event):
        await voice.receive(event)
        raise events.StopPropagation

    thonbot.add_event_handler(voice_file, events.NewMessage(
        incoming=True, func=lambda event: event.is_private and bool(getattr(event.message, 'voice', None))))

    async def voice_tap(event):
        callback, message = await get_call_and_message(event)
        handle_event_in_thread({'action': voice.callback, 'data': construct_params(callback, message, None)})
        raise events.StopPropagation

    try:
        # the recordings reserved at a start are downloaded in the background, restart-safe
        thonbot.loop.create_task(voice.pump(thonbot))
    except AttributeError:
        pass  # botsim's client has no loop: it calls voice.download_pending itself

    # the menu's page (`studio`, once `voiceHelp`) is a route; the card's buttons are not
    thonbot.add_event_handler(voice_tap, events.CallbackQuery(func=lambda call: get_tp(call.data) == 'v'))

    # An OPML file (subscriptions from another app), in any state: before the routes,
    # which would read a document as an empty text
    async def opml_file(event: telethon.events.NewMessage.Event):
        file = event.file
        if file is None or not opml.looks_like_opml(file.name, file.mime_type):
            return
        message = await get_message(event)
        method_params = construct_params(None, message, None)
        try:
            method_params['opml'] = (await event.message.download_media(file=bytes)
                                     if (file.size or 0) <= opml.MAX_BYTES else b'')
        except Exception as e:
            logger.warn("opml download:", event.chat_id, type(e).__name__, e)
            method_params['opml'] = b''
        handle_event_in_thread({'action': opmlModule.import_file, 'data': method_params})
        raise events.StopPropagation
    thonbot.add_event_handler(opml_file, events.NewMessage(
        incoming=True, func=lambda event: event.is_private and event.message.document is not None))

    # A file to make a podcast of (app/service/studio): a type the studio reads, in a private chat,
    # after OPML (an .xml of subscriptions is an import); off while the studio is not configured
    from app.service.studio import screens as studio_screens, source as studio_source

    async def studio_file(event: telethon.events.NewMessage.Event):
        file = event.file
        if file is None or not studio_screens.wants_file(file.name, file.mime_type):
            return
        message = await get_message(event)
        method_params = construct_params(None, message, None)
        method_params.update(studio_name=file.name, studio_mime=file.mime_type, studio_file=None)
        # "Reading the file…" at once, before the download: the card, or why not, is this line edited
        method_params['studio_status'] = await asyncio.get_running_loop().run_in_executor(
            None, studio_screens.reading_status, method_params['chat_id'], method_params['language_code'], None,
            getattr(message, 'message_id', None))
        if (file.size or 0) <= studio_source.MAX_FILE_BYTES:
            try:
                method_params['studio_file'] = await event.message.download_media(file=bytes)
            except Exception as e:
                logger.warn("studio download:", event.chat_id, type(e).__name__, e)
                method_params['studio_broken'] = True  # the status line says the file could not be read
        handle_event_in_thread({'action': studio_screens.receive_file, 'data': method_params})
        raise events.StopPropagation
    thonbot.add_event_handler(studio_file, events.NewMessage(
        incoming=True, func=lambda event: event.is_private and event.message.document is not None))

    async def studio_tap(event):
        callback, message = await get_call_and_message(event)
        handle_event_in_thread({'action': studio_screens.callback, 'data': construct_params(callback, message, None)})
        raise events.StopPropagation
    thonbot.add_event_handler(studio_tap, events.CallbackQuery(func=lambda call: get_tp(call.data) == studio_screens.ACTION))

    # If status is 'empty' and previous waits for text, goback to previously and process
    async def process_empty_state_input(event: telethon.events.NewMessage.Event):
        empty_state_input_state_corrector(event)
    thonbot.add_event_handler(process_empty_state_input, events.NewMessage(incoming=True))

    # /Outer middlewares

    # -----
    # MAIN PROCESSOR

    def _access_allowed(route_name: AvailableRoutes, method_params,
                        action_name: AvailableActions = None) -> bool:
        route_validator = dict_tools.deep_get(RouteMap.ROUTES, route_name, 'validator')
        if route_validator is not None and not route_validator(method_params):
            return False
        if action_name is not None:
            action_validator_fn = dict_tools.deep_get(
                RouteMap.ROUTES, route_name, 'actions', action_name, 'validator')
            if action_validator_fn is not None and not action_validator_fn(method_params):
                return False
        return True

    async def processor(route_name: AvailableRoutes,
                        event: telethon.events.NewMessage.Event | telethon.events.CallbackQuery.Event):

        # ---
        # Inner middlewares
        # Access filter, bot is blocked for channels (group is channel type)
        if event.is_channel and not event.is_group:
            return
        # ---

        call, message = await get_call_and_message(event)

        menu_route: AvailableRoutes = 'menu'
        method_params = construct_params(call, message, route_name)

        # Validate access
        if not _access_allowed(route_name, method_params):
            return

        if call is None and message is not None:
            # Telethon may not have event.chat. Use the same signed id as the route, including in groups.
            chat_id = method_params['chat_id']
            if method_params['is_command']:
                storage.clear_user_storage(chat_id)
                storage.add_user_state(chat_id, menu_route)
            storage.set_user_resend_flag(chat_id)

        method: Callable = dict_tools.deep_get(RouteMap.ROUTES, route_name, 'method')

        # succeed = await method(method_params)
        handle_event_in_thread(
            {'action': method, 'data': method_params}
        )
        # if succeed is not False:  # returns None by default
        #     storage.add_user_state(method_params['chat_id'], route_name)

    async def action_processor(
            route_name: AvailableRoutes, action_name: AvailableActions, call: telethon.events.CallbackQuery.Event):
        call, message = await get_call_and_message(call)
        method_params = construct_params(call, message, route_name, action_name)
        if not _access_allowed(route_name, method_params, action_name):
            return
        method: Callable = dict_tools.deep_get(RouteMap.ROUTES, route_name, 'actions', action_name, 'method')
        handle_event_in_thread({'action': method, 'data': method_params})

    # Goback module
    @thonbot.on(events.CallbackQuery(func=lambda call: get_tp(call.data) == 'bck'))
    async def go_back(event: events.CallbackQuery.Event):
        callback, message = await get_call_and_message(event)
        method_params = construct_params(callback, message, None)
        handle_event_in_thread(
            {'action': goBackModule.go_back, 'data': method_params})

    def commands_list_validator(commands: list[str], incoming_command: str):
        return incoming_command[1:] in commands

    def message_validator(states: list[str], message: telethon.events.NewMessage.Event, anywhere: bool = False):
        if message.text != '' and message.text[0] == '/':
            return False

        state = storage.get_user_curr_state(message.chat_id)
        # anywhere: a private chat's text no screen reads is a search. A name typed on a podcast's page, in
        # settings or with no saved screen got no answer at all. Not in groups: people talk there.
        return state in states or (anywhere and message.text != '' and message.chat_id > 0
                                   and not takes_text(state))

    def callback_validator(tested_route: str, call: telethon.events.CallbackQuery.Event):
        return get_tp(call.data) == tested_route

    def action_validator(tested_route: str, tested_action: str, call: telethon.events.CallbackQuery.Event):
        return (
                    # Current state
                    storage.get_user_curr_state(call.chat_id) == tested_route
                    # or state independent action
                    or dict_tools.deep_get(
                            RouteMap.ROUTES, tested_route, 'actions', tested_action, 'state_independent'
                    ) is True
                    # And current callback
                ) and callback_validator(tested_action, call)

    route: AvailableRoutes
    for route in RouteMap.ROUTES:
        route_params = RouteMap.ROUTES[route]
        if route_params is None:
            continue

        handler = partial(processor, route)

        if 'command' in route_params.get('available_from', []):
            # Custom commands
            if 'commands' in route_params:
                commands_list_validator_partial = partial(commands_list_validator, route_params['commands'])
                thonbot.add_event_handler(handler, events.NewMessage(
                    incoming=True, pattern=commands_list_validator_partial))
            # Default commands – route name
            else:
                thonbot.add_event_handler(handler, events.NewMessage(incoming=True, pattern=f"/{route}"))

        if 'message' in route_params.get('available_from', []):
            message_validator_partial = partial(message_validator, route_params.get('states_for_input', [route]),
                                                anywhere=route == 'search')
            thonbot.add_event_handler(handler, events.NewMessage(incoming=True, func=message_validator_partial))

        if 'call' in route_params.get('available_from', []):
            callback_validator_partial = partial(callback_validator, route)
            thonbot.add_event_handler(handler, events.CallbackQuery(func=callback_validator_partial))

        if 'actions' in route_params and route_params['actions'] is not None:
            for action in route_params['actions']:
                action_handler = partial(action_processor, route, action)
                action_validator_partial = partial(action_validator, route, action)
                thonbot.add_event_handler(action_handler, events.CallbackQuery(func=action_validator_partial))

    # TODO: realize the methods
    # # настройки
    # @thonbot.on(events.NewMessage(incoming=True, pattern="/settings"))
    # @thonbot.on(events.CallbackQuery(
    #     func=lambda call: get_tp(call.data) == 'setts'))
    # async def settings(event):
    #     data = await get_call_and_message(event)
    #     handle_event_in_thread({'action': settingsModule.openSettings, 'data': data})
    #
    # # страница настроек битрейта
    # @thonbot.on(events.CallbackQuery(
    #     func=lambda call: get_tp(call.data) == 's_btrt'))
    # async def bitrate_page(event):
    #     data = await get_call_and_message(event)
    #     handle_event_in_thread({'action': settingsModule.bitrateSettings, 'data': data})
    #
    # # изменения битрейта
    # @thonbot.on(events.CallbackQuery(
    #     func=lambda call: get_tp(call.data) == 'chbtrt'))
    # async def change_bitrate(event):
    #     data = await get_call_and_message(event)
    #     handle_event_in_thread({'action': settingsModule.changeBitrate, 'data': data})

    # Переписано на бота-агента!
    # обработка аудио до 2 гигов
    # @bot.message_handler(content_types=['document', 'audio'])
    # def agent_processing(message):
    # 	recsModule.catch_big_record(bot, message)

    # Ответ на сообщения, если не прошло верхнее, заглушка
    # @thonbot.on(events.NewMessage(incoming=True))
    # async def answer_on_message(event):
    #     # не команда
    #     if event.text != '' and event.text[0] != '/':
    #         chat_id = event.chat_id
    #         # если не принимающее текст состояние
    #         if storage.get_user_curr_state(chat_id) not in config.waitForTextStates:
    #             data = await get_message(event)
    #             handle_event_in_thread({'action': helpModule.shortHelp, 'data': data})

    # !!!!!!!!!!!
    # INLINE MODES
    @thonbot.on(events.InlineQuery)
    async def inline_queries_handler(event):
        inline = await get_inline(event)
        handle_event_in_thread({
            'action': searchModule.inline_podcast_searcher,
            'data': {'inline': inline}, 'special': 'inline'})
