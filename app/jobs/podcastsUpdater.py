# -*- coding: utf-8 -*-
import asyncio
import time
import typing

from telebot import types  # type: ignore
from telethon import TelegramClient
from telethon.sessions import StringSession

import app.i18n.messages
import app.service.podcast.podcast
import app.service.podcast.rss
import app.service.record.helpers
import app.service.user.language
from lib.markup import telegram_html
from lib.requests.url import normalize_url
from agent.bot_telethon import thobot_session_handler
from app.controller.builders.helpModule import get_promo_messages
from app.controller.general.notify import notify
from app.core.sender.send_record_helper import ChatParamsType, DescriptionModeOptions
from app.routes.message_tools import go_back_inline_markup
from app.service.payment.paymentSafeModule import is_subscription_active
from app.service.record.free_limit import plans_offer
from app.service.record.media import item_media
from lib.telegram.general.message_master import message_master, outer_sender, render_messages
import lib.tools.time_tools.general
from app.controller.builders.adminModule import send_message_to_creator
from app.core.sender import outbox, send_record_helper
from app.i18n.messages import get_message, format_feed_notice
from app.jobs.circle_health import mark_circle_finished, mark_circle_started
from app.jobs.circle_pace import HostPacer, circle_rest_seconds
from app.jobs.feed_health import (
    should_skip_feed_fetch, note_feed_ok, note_feed_failure, failures_threshold,
    paid_targets_behind, feed_version, refetch_allowed, note_refetched,
    channel_feed_url, queue_feed_recovery)
from app.jobs.digest_outbox import pending_count
from app.jobs.updater_resume import consume_clean_stop, resume_point
from app.jobs.nosub_digest import (
    is_empty_cursor, latest_episode_id, nosub_users_behind, should_skip_item_parse)
from app.repository.storage import storage
from config import (
    db_path, std_bitrate, server,
    another_projects_texts, max_subscriptions_without_tariff,
    app_api_id, app_api_hash, token, botName)
from db.sqliteAdapter import SQLighter
from db import listening
from app.service.podcast.listening import remember_latest
from lib.tools.logger import Logger
from app.routes.ptypes import ControllerParams

MAX_EPISODES_PER_PODCAST = 3

# skipped — канал без получателей, not_modified — HTTP 304, fetched — качали/парсили
class ChannelUpdateResult(typing.NamedTuple):
    new_recs: bool = False
    outcome: str = 'fetched'

    def __bool__(self):
        return self.new_recs


_channel_feed_url = channel_feed_url


logger = Logger(file="updater")


def main(interval=120):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop = asyncio.get_event_loop()

    asyncio.set_event_loop(loop)
    thonbot = TelegramClient(
        StringSession(thobot_session_handler), app_api_id, app_api_hash, loop=loop
    ).start(bot_token=token)
    thonbot.disconnect()

    # Polite to each host, not slow to all (app/jobs/circle_pace.py).
    pacer = HostPacer()

    stopped_cleanly = consume_clean_stop()
    while True:
        if not server:
            send_message_to_creator("Started", level='info')
            time.sleep(60 * 60)
            storage.set_last_channel_id(1)

        circle_seconds = 0  # the rest below is computed even when the circle raised
        try:
            # если поток упал, то пропустить то, что уронило;
            # после деплоя (SIGTERM) пройти тот же канал заново и молчать
            crashed = storage.is_last_channel_restarted()
            logger.log("Restarted?", crashed, "clean stop:", stopped_cleanly)
            last_updated_channel_id, restart_alert = resume_point(
                storage.get_last_channel_id(), crashed, stopped_cleanly)
            stopped_cleanly = False
            if crashed:
                storage.set_last_channel_restarted(False)
            if restart_alert:
                send_message_to_creator(restart_alert, level='warning')

            logger.log("New circle, luci: ", last_updated_channel_id, "| ", time.ctime())
            # Telegram #new_circle every pass was noise: a full round is ~hourly
            # and luci is 1 except after a crash. Completion is a daily heartbeat;
            # live numbers are on /usersCount.
            mark_circle_started()

            db_users = SQLighter(db_path)
            # только каналы, по которым есть кому слать (notify=1, живой юзер
            # или активный tg-канал). Пустые больше не крутим и не sleep(6).
            channel = db_users.get_channel_or_next_to_poll(last_updated_channel_id)
            db_users.close()

            while channel is not None:

                # if not server:
                logger.log("Processig channel", channel['id'])

                db_users = SQLighter(db_path)
                # работаем только с пользователями, у которых есть включены уведомления
                # именно благодаря им у остальных будет появляться надпись "new"
                # ...
                # пользователи с подпиской на бота и уведомлениями
                connections = db_users.get_uccs_by_channel(
                    channel['id'], have_subscription=True, notifications_enabled=True)
                # пользователи без подписки на бота и уведомлениями
                nosubs_connections = db_users.get_uccs_by_channel(
                    channel['id'], have_subscription=False, notifications_enabled=True)
                # каналы, владельцы которых подписаны на бота
                tg_channel_connections = db_users.getTgChannelSubConnectionsByPodcast(
                    channel['id'], have_subscription=True, notifications_enabled=True)
                db_users.close()

                storage.set_last_channel_id(channel['id'])

                # The same host is not fetched in full again within 6 s.
                feed_url_to_pace = _channel_feed_url(channel)
                pacer.wait(feed_url_to_pace)

                update_result = ChannelUpdateResult(False, 'skipped')
                try:
                    if connections is not None:
                        update_result = send_new_records_by_channel(
                            channel, connections, thonbot=thonbot,
                            nosubs_connections=nosubs_connections,
                            tg_channel_connections=tg_channel_connections)
                except Exception as e:
                    logger.err(
                        "podcastsUpdater/send_new_records_by_channel:",
                        channel['id'], e)
                    update_result = ChannelUpdateResult(False, 'fetched')

                db_users = SQLighter(db_path)
                channel = db_users.get_next_channel_to_poll(channel['id'])
                db_users.close()

                if channel is None:
                    logger.log("Next channel is None!")
                else:
                    logger.log("Next channel is:", channel['id'])

                # Не молотить хосты: после реальной загрузки фида тот же хост
                # ждёт 6 с (pacer.wait выше), остальные — нет. 304 и каналы без
                # получателей пауз не ставят, как и раньше.
                if update_result.outcome == 'fetched':
                    pacer.fetched(feed_url_to_pace)

            storage.set_last_channel_id(1)
            storage.set_last_channel_restarted(False)

            circle_result = mark_circle_finished()
            circle_seconds = circle_result['duration_sec']
            logger.log(
                "Circle finished, digest pending:", pending_count(),
                "; duration_sec:", circle_result['duration_sec'],
                "; circles_today:", circle_result['circles_today'],
                "; circles_yesterday:", circle_result.get('circles_yesterday'),
                "; notify:", circle_result['notify'])
            if circle_result['notify']:
                send_message_to_creator(
                    "Circle finished #circle_finished; "
                    + circle_result['summary'],
                    level='info')
        except Exception as e:
            logger.err("podcastsUpdater/circle: ", e)

        # The circle is shorter now; a circle still starts about once an hour,
        # so the feed hosts are asked as often as before.
        rest_seconds = circle_rest_seconds(circle_seconds, interval)
        logger.log("Circle rest, sec:", int(rest_seconds))
        time.sleep(rest_seconds)


def send_new_records_by_channel(
        channel, connections, manual=False, thonbot=None,
        nosubs_connections=None, tg_channel_connections=None
):
    new_recs_flag = False
    # print(channel['id'], flush=True)
    # print((channel['name']).encode('utf-8'), flush=True)
    # connections = list(filter(lambda c: c['notify'] != 0, connections))
    # if not manual:
    # 	connections = list(filter(lambda c: (
    # 		c['notify_count'] is not None and c['notify_count'] != 0), connections))

    # if len(connections) == 0:
    if len(connections) == 0 \
            and (nosubs_connections is None or len(nosubs_connections) == 0) \
            and (tg_channel_connections is None or len(tg_channel_connections) == 0):
        # # обновление инф. о последнем обновлении канала
        # updatePodcastLastGuidDate(channel)
        return ChannelUpdateResult(new_recs_flag, 'skipped')

    if should_skip_feed_fetch(channel['id'], manual=manual):
        logger.log(
            "Feed dead cooldown, skip fetch for channel", channel['id'])
        return ChannelUpdateResult(new_recs_flag, 'skipped')

    root, pc_info, service_name, service_id = \
        app.service.podcast.podcast.fetch_channel_feed(channel, manual=manual)

    if pc_info.get('notModified'):
        # 304 — «фид тот же, что при прошлом разборе», а не «все платные его
        # получили»: ручное «обновить» разбирает фид для одного чата и сохраняет
        # ETag за всех. Если кто-то из платных отстал от канала — полный фид,
        # но один раз на версию: channels.last_* пишут и список выпусков, и
        # add_sub, и после разбора той же версии «отставание» может остаться.
        behind = paid_targets_behind(
            channel, list(connections) + list(tg_channel_connections or []))
        version = feed_version(pc_info, channel)
        if behind and refetch_allowed(channel['id'], version):
            logger.log(
                "Feed not modified for channel", channel['id'],
                "; paid listeners behind:",
                [c['user_telegram_id'] for c in behind],
                "; refetching without validators")
            root, pc_info, service_name, service_id = \
                app.service.podcast.podcast.fetch_channel_feed(
                    channel, manual=manual, conditional=False)
            if root is not False:
                note_refetched(channel['id'], version)

    if pc_info.get('notModified'):
        # 304: фид живой и не менялся. Не парсим, не шлём, счётчик сбоев не трогаем
        # (сбрасываем — это успех «фид доступен»).
        note_feed_ok(channel['id'])
        _persist_channel_http_validators(channel, pc_info)
        if nosubs_connections:
            nosub_connections_to_pgd = {}
            nosub_cursor_dates = {}
            for connection in nosubs_connections:
                nosub_connections_to_pgd[connection['user_telegram_id']] = \
                    connection['last_guid']
                nosub_cursor_dates[connection['user_telegram_id']] = \
                    connection['last_date']
            flag_nosubs_for_digest(
                nosub_connections_to_pgd,
                latest_episode_id(channel, connections),
                _channel_last_date(channel),
                channel['id'],
                cursor_dates=nosub_cursor_dates,
                latest_at=_when(_channel_last_date(channel)))
        logger.log(
            "Feed not modified for channel", channel['id'],
            "; etag:", pc_info.get('http_etag'))
        return ChannelUpdateResult(False, 'not_modified')

    if root is False:
        failure_reason = pc_info.get(
            'failureReason', app.service.podcast.rss.FEED_STATUS_UNAVAILABLE)

        # Ручное обновление по кнопке ничего не выключает:
        # пользователь не должен терять уведомления из-за того,
        # что нажал 'обновить' в неудачный момент.
        if manual:
            queue_feed_recovery(channel['id'], failure_reason, manual=True)
            logger.log(
                "Feed is not available for channel", channel['id'],
                "; reason:", failure_reason,
                "; manual update, notifications are left untouched")

            # Пользователь нажал «обновить» и должен узнать, что лента не ответила.
            # Иначе update_feed_thread покажет «новых эпизодов нет» — как будто
            # подкаст просто молчит. Уведомления при этом не трогаем: один неудачный
            # клик не должен гасить подписку. connections здесь — инициатор запроса
            # (update_feed_thread передаёт ровно один connection).
            # new_recs_flag=True, чтобы в конце не приклеилось ещё и «новых эпизодов нет».
            podcast_name = (pc_info or {}).get("collectionName") or channel["name"] or ""
            for connection in connections:
                try:
                    db_users = SQLighter(db_path)
                    user = db_users.get_user_by_tg(connection['user_telegram_id'])
                    db_users.close()

                    user_language = app.service.user.language.user_language(
                        user['lang'] if user is not None else None)
                    title = telegram_html.text(str(podcast_name))
                    body = format_feed_notice(
                        user_language, 'feedTemporarilyUnavailable',
                        _channel_feed_url(channel, pc_info))
                    text = ("<b>" + title + "</b>\n\n" + body) if title else body
                    outer_sender(connection['user_telegram_id'], [{
                        'type': 'text',
                        'text': text
                    }])
                    new_recs_flag = True
                except Exception as e:
                    logger.err("podcastsUpdater/manualFeedUnavailableNotice: ", e)

            return ChannelUpdateResult(new_recs_flag, 'fetched')

        outcome = note_feed_failure(channel['id'], failure_reason)
        failures = storage.get_channel_feed_failures(channel['id'])
        if outcome == 'counting':
            logger.log(
                "Feed is not available for channel", channel['id'],
                "; reason:", failure_reason,
                "; consecutive failures:", failures, "of",
                failures_threshold(failure_reason),
                "; notifications are left enabled")
            return ChannelUpdateResult(new_recs_flag, 'fetched')
        if outcome == 'still_dead':
            logger.log(
                "Feed still dead for channel", channel['id'],
                "; reason:", failure_reason,
                "; cooldown extended")
            return ChannelUpdateResult(new_recs_flag, 'fetched')

        nosubs_n = 0 if nosubs_connections is None else len(nosubs_connections)
        log_fn = logger.warn if (connections or nosubs_n) else logger.log
        log_fn(
            "Feed is stably unavailable for channel", channel['id'],
            "; reason:", failure_reason,
            "; consecutive failures:", failures,
            "; pausing delivery for", len(connections), "subscribers and",
            nosubs_n, "users without a tariff")
        # Recovery and user notices run in jobs. Keep notify and both cursors:
        # the next healthy circle must still deliver to everyone who opted in.
        return ChannelUpdateResult(new_recs_flag, 'fetched')

    # фид получен — серия неудач прервана
    note_feed_ok(channel['id'])
    _persist_channel_http_validators(channel, pc_info)

    # A digest bookmark: it must never cost this circle its delivery.
    try:
        remember_latest(root, channel)
    except Exception as e:
        logger.warn("podcastsUpdater/rememberLatest:", channel['id'], e)

    if service_name == 'itunes':
        # # flag = True
        # # но itunes иногда отдаёт неправильные даты
        # flag = False
        last_date = pc_info["lastDate"]
        itunes_link = pc_info["itunesLink"]
        feed_url = pc_info["feedUrl"]
    elif service_name == 'rss':
        # flag = False
        last_date = pc_info["lastDate"]  # None
        itunes_link = pc_info["itunesLink"]  # None
        feed_url = pc_info["feedUrl"]
    else:
        return ChannelUpdateResult(False, 'fetched')

    # объединение связей с пользователями и каналами
    all_target_connections = connections
    if tg_channel_connections is not None:
        all_target_connections += tg_channel_connections

    # Notifications left, per billed user: a channel is billed to its owner, so
    # the owner and all their channels draw from one budget.
    notify_left_tg = {}
    billed_to: dict[int, int] = {}  # chat_id -> billed user's id
    last_saved_guids_map: dict[str, list[int]] = {}  # guid -> [chat_id]
    last_saved_dates_map: dict[str, list[int]] = {}  # date -> [chat_id]
    target_users_tg_set: dict[int, ChatParamsType] = {}  # chat_id ->
    try:
        channel_latest_guid = channel['last_guid']
    except (KeyError, IndexError, TypeError):
        channel_latest_guid = None
    channel_latest_date = _channel_last_date(channel)
    # Core logic!
    for connection in all_target_connections:
        # Пустой курсор ("__") при известном последнем выпуске канала — «видел то,
        # что было у канала в прошлый раз», как при подписке (add_sub ставит так
        # же): следующий выпуск он получит. «Тихий старт» (ниже) — только когда
        # и у канала последнего выпуска ещё нет: первый разбор починенного фида.
        cursor_guid, cursor_date = connection['last_guid'], connection['last_date']
        if is_empty_cursor(cursor_guid) and not is_empty_cursor(channel_latest_guid) \
                and channel_latest_date:
            cursor_guid, cursor_date = channel_latest_guid, channel_latest_date
        # продолжаем, если хотя бы у одного дата отличается
        # flag = flag and (lastDate == connection['last_date'])
        # но itunes иногда отдаёт неправильные даты

        # список юзеров, которым отправляем
        target_users_tg_set[connection['user_telegram_id']] = {}

        # обработка каналов: в их связях есть дополнительные поля
        if 'user_type' in connection.keys() and \
                connection['user_type'] == 'channel' and 'owner_id' in connection.keys():
            target_users_tg_set[connection['user_telegram_id']]['silent'] = True
            target_users_tg_set[connection['user_telegram_id']]['dont_set_resend'] = True
            target_users_tg_set[connection['user_telegram_id']]['based_on_user_id'] = \
                connection['owner_id']
            target_users_tg_set[connection['user_telegram_id']]['bot_reference'] = False
            target_users_tg_set[connection['user_telegram_id']]['show_updated_text'] = \
                False
            target_users_tg_set[connection['user_telegram_id']]['description_mode'] = typing.cast(
                DescriptionModeOptions, 'none')

        # для данного последнего guid создаём массив с пользователями
        if cursor_guid not in last_saved_guids_map:
            last_saved_guids_map[cursor_guid] = []
        # то же для даты
        if cursor_date \
                and cursor_date not in last_saved_dates_map:
            last_saved_dates_map[cursor_date] = []

        # и добавляем туда текущего юзера (там уже могут быть другие)
        last_saved_guids_map[cursor_guid].append(
            connection['user_telegram_id'])
        # то же для даты (курсор без даты раньше ронял весь канал KeyError)
        if cursor_date:
            last_saved_dates_map[cursor_date].append(
                connection['user_telegram_id'])

        billed_id = connection['user_telegram_id']
        if 'user_type' in connection.keys() and \
                connection['user_type'] == 'channel' and 'owner_id' in connection.keys():
            billed_id = connection['owner_id']
        billed_to[connection['user_telegram_id']] = billed_id
        if connection['notify_count'] is None:
            notify_left_tg[billed_id] = 0
        else:
            notify_left_tg[billed_id] = connection['notify_count']

    # для пользователей без подписки, аналогично
    nosub_connections_to_pgd = {}
    nosub_cursor_dates = {}
    if nosubs_connections is not None:
        for connection in nosubs_connections:
            nosub_connections_to_pgd[connection['user_telegram_id']] = \
                connection['last_guid']
            nosub_cursor_dates[connection['user_telegram_id']] = \
                connection['last_date']

    # if flag:  # если можно получить и сравнить lastDate до rss, обычно из itunes
    #     return new_recs_flag

    target_chats = dict(target_users_tg_set)

    # «Тихий старт»: курсор "__" записан, пока фид не разбирался (Acast/BBC до
    # feed_xml.channel_element), — чат не видел ни одного выпуска. Первый разбор
    # ставит его на последний выпуск (синхронизация target_chats в конце),
    # ничего не отправляя: иначе починка фида разом шлёт до 4 старых выпусков.
    # Ручное «обновить» работает как обычно.
    quiet_start = set()
    if not manual:
        quiet_start = {
            utg for guid, users in last_saved_guids_map.items()
            if is_empty_cursor(guid) for utg in users}
        quiet_start &= set(target_users_tg_set)
        if quiet_start:
            logger.log(
                "Quiet start for channel", channel['id'],
                "; chats with an empty cursor:", len(quiet_start))
            for utg in quiet_start:
                del target_users_tg_set[utg]

    utg_langs: dict[int, str] = {}
    bitrates_tg: dict[int, int | None] = {}
    db_users = SQLighter(db_path)
    for utg in target_users_tg_set:
        user = db_users.get_user_by_tg(utg)
        utg_langs[utg] = app.service.user.language.user_language(user['lang'])

        subscription = db_users.getUserSubscriptionByTg(utg)
        if user['bitrate'] is not None and is_subscription_active(subscription):
            bitrates_tg[utg] = int(user['bitrate'])
        else:
            bitrates_tg[utg] = std_bitrate
    db_users.close()

    ch_name = ""
    flag_have_users = 0
    i = 0
    links = []
    media = []
    descrs = []
    titles = []
    pub_dates = []
    pub_dates_strped = []
    durations = []
    guids = []
    last_guids_to_users: dict[str, dict[int, ChatParamsType]] = {}
    channel_link = ""

    for channelDescr in root.getchildren():
        if channelDescr.tag == "link":
            try:
                channel_link = normalize_url(channelDescr.text)
            except Exception:
                channel_link = channelDescr.text

        elif channelDescr.tag == "title":
            ch_name = str(channelDescr.text)

        # получение lastDate из RSS в формате itunes
        elif channelDescr.tag in ["lastBuildDate", "pubDate"] and last_date is None:
            try:
                last_date = lib.tools.time_tools.general.format_rss_last_date(str(channelDescr.text))
            except Exception:
                last_date = str(channelDescr.text)

            # если lastDate можно получить только из rss и все платные уже
            # текущие. Пустой all_target_connections не считается «все текущие»
            # — иначе каналы только с бесплатными слушателями никогда не
            # доходят до дайджеста.
            if should_skip_item_parse(all_target_connections, last_date):
                latest_pgd = latest_episode_id(channel, all_target_connections)
                flag_nosubs_for_digest(
                    nosub_connections_to_pgd, latest_pgd, last_date,
                    channel['id'], cursor_dates=nosub_cursor_dates,
                    latest_at=_when(_channel_last_date(channel)))
                return ChannelUpdateResult(new_recs_flag, 'fetched')

        elif channelDescr.tag == "item":
            if flag_have_users == 1 or i > MAX_EPISODES_PER_PODCAST:  # ограничение на кол-во подкастов
                break
            links.append("")
            titles.append("")
            descrs.append("")
            pub_dates.append("")
            durations.append("")
            guids.append("")
            pub_dates_strped.append("")

            for record in channelDescr.getchildren():
                if record.tag == "enclosure":
                    try:
                        links[len(links) - 1] = normalize_url(record.attrib["url"])
                    except Exception:
                        links[len(links) - 1] = ""
                elif record.tag == "description":
                    try:
                        descrs[len(descrs) - 1] = str(record.text)
                    except Exception:
                        descrs[len(descrs) - 1] = record.text
                elif record.tag == "title":
                    titles[len(titles) - 1] = str(record.text)
                elif record.tag == "pubDate":
                    try:
                        pub_dates[len(pub_dates) - 1] = app.service.podcast.podcast.prepare_string_from_rss(
                            lib.tools.time_tools.general.format_rss_last_date(str(record.text)))
                    except Exception:
                        pub_dates[len(pub_dates) - 1] = app.service.podcast.podcast.prepare_string_from_rss(
                            str(record.text))

                    # dt = datetime.strptime(str(record.text), '%a, %d %b %Y %H:%M:%S %z')
                    # pubDatesStrped[len(pubDatesStrped) - 1] = dt
                    pub_dates_strped[len(pub_dates_strped) - 1] = app.service.podcast.podcast.prepare_string_from_rss(
                        str(record.text))
                elif record.tag == "{http://www.itunes.com/dtds/podcast-1.0.dtd}duration":
                    durations[len(durations) - 1] = record.text
                elif record.tag == "guid":
                    guids[len(guids) - 1] = str(record.text)

            media.append(item_media(channelDescr, links[-1], channel_link if channel['itunes_id'] else ''))
            # Core logic!
            # подготавливаем для данного guid массив юзеров
            # pgd = guids[-1] + "_" + pubDatesStrped[-1]
            pgd = app.service.record.helpers.get_record_uniq_id(guids[-1], pub_dates_strped[-1], titles[-1])

            if pgd not in last_guids_to_users:
                last_guids_to_users[pgd] = {}

            # если этот guid — последний для юзеров,
            # то убираем этих юзеров из целевых для данной записи
            if pgd in last_saved_guids_map:
                for u in last_saved_guids_map[pgd]:
                    if u in target_users_tg_set:
                        del target_users_tg_set[u]

            # также перебираем даты, если последняя дата юзера больше даты подкаста
            # то игнорируем этого юзера
            # это нужно, если подкастер перезальёт подкаст
            if pub_dates[-1]:
                record_date = lib.tools.time_tools.general.prepare_date_time_from_formatted(pub_dates[-1])
                if record_date:
                    for last_saved_date in last_saved_dates_map:
                        last_saved_date_formatted = lib.tools.time_tools.general.prepare_date_time_from_formatted(
                            last_saved_date)
                        if last_saved_date_formatted >= record_date:
                            for u in last_saved_dates_map[last_saved_date]:
                                if u in target_users_tg_set:
                                    del target_users_tg_set[u]

            # для оставшихся юзеров заполняем цели по id
            for u in target_users_tg_set:
                last_guids_to_users[pgd][u] = target_users_tg_set[u]

            # если юзеров не осталось — выходим
            if len(target_users_tg_set) == 0:
                flag_have_users = 1
            i += 1

    if len(links) < 1:
        return ChannelUpdateResult(new_recs_flag, 'fetched')

    last_date = app.service.podcast.podcast.set_last_date(last_date, pub_dates_strped[0])

    last_guid = guids[0]
    last_pub_date_strped = pub_dates_strped[0]
    last_title = titles[0]
    newest_pub_date = pub_dates[0]

    # удалить тот, который уже был отправлен, если были такие пользователи
    if flag_have_users != 0:
        links.pop()
        media.pop()
        descrs.pop()
        titles.pop()
        pub_dates.pop()
        pub_dates_strped.pop()
        durations.pop()
        guids.pop()

    # хронологический порядок
    links.reverse()
    media.reverse()
    descrs.reverse()
    titles.reverse()
    pub_dates.reverse()
    pub_dates_strped.reverse()
    durations.reverse()
    guids.reverse()

    if itunes_link is None or itunes_link == "None":
        itunes_link = ""
    if channel_link is None or channel_link == "None":
        channel_link = ""

    for i, link in enumerate(links):

        if link == "":
            continue

        descr = descrs[i]
        title = titles[i]
        pubDate = pub_dates[i]
        pubDateStrped = pub_dates_strped[i]
        duration = durations[i]
        guid = guids[i]

        pgd = app.service.record.helpers.get_record_uniq_id(guid, pubDateStrped, title)

        if pgd == '':
            send_message_to_creator(
                "BAD GUID: " + str(pgd) + "; "
                + str(title) + "; " + link,
                level='warning')
            logger.warn((
                                "BAD GUID: " + str(pgd) + "; "
                                + str(title) + "; " + str(link)
                        ).encode('utf-8'))

        if not manual:
            # notify_left_tg уменьшается в этом же проходе, поэтому ноль на втором
            # эпизоде — штатное состояние. Один выпуск резервирует по одному
            # уведомлению на получателя: владелец и его каналы делят один счётчик
            # (-1 — безлимит, не уменьшается). Без list() del во время итерации
            # роняет поток апдейтера RuntimeError.
            for utg in list(last_guids_to_users[pgd]):
                billed_id = billed_to.get(utg, utg)
                if notify_left_tg[billed_id] == 0:
                    del last_guids_to_users[pgd][utg]
                elif notify_left_tg[billed_id] > 0:
                    notify_left_tg[billed_id] -= 1
        if len(last_guids_to_users[pgd]) == 0:
            continue
        new_recs_flag = True

        if descr is None or descr == "None":
            descr = ""
        if title is None or title == "None":
            title = ""
        if pubDate is None or pubDate == "None":
            pubDate = ""
        if ch_name is None or ch_name == "None" or ch_name == "":
            ch_name = channel['name']

        # Raw feed text: whoever shows it decodes it once (lib.markup.telegram_html).

        duration_sec = send_record_helper.transform_duration(duration)

        # INFO: для тестов
        # if True:  # not server:
        # 	if 6070615 in lastGuidsToUsers[pgd]:
        # 		lastGuidsToUsers[pgd] = [6070615]
        # 		utglangs = {6070615: "ru"}
        # 		print("locale", flush=True)
        # 	else:
        # 		lastGuidsToUsers[pgd] = []
        # 		utglangs = {}

        podcast_info = {
            'id': channel['id'],
            'title': title,
            'descr': descr,
            'itunesLink': itunes_link,
            'channelLink': channel_link,
            'chName': ch_name,
            'pubDate': pubDate,
            'duration_sec': duration_sec,
            'media': media[i],
            'service_name': service_name,
            'service_id': service_id,
            'itunes_listed': bool(channel['itunes_id']),
            'with_next_ep_button': False,
            'recNum': i,
            'recordUniqId': pgd
        }

        logger.log("Sending automatically...\n", (
                "Channel id: " + str(channel['id'])
                + ", '" + str(podcast_info['title'])
                + "' (itunes id:" + str(channel['itunes_id']) + ") "
                + "to " + str(last_guids_to_users[pgd])
                + " ___ link: " + str(link)
                + " ___ (feed: " + str(feed_url) + ")").encode('utf-8'))

        recipients = last_guids_to_users[pgd]
        recipient_langs = {
            uid: utg_langs[uid] for uid in recipients if uid in utg_langs}
        recipient_bitrates = {
            uid: bitrates_tg[uid] for uid in recipients if uid in bitrates_tg}
        outbox.enqueue({
            'action': 'circle',
            'user_id': 'c%s' % channel['id'],
            'func_params': {
                'link': link,
                'chat_ids': recipients,
                'utglangs': recipient_langs,
                'bitratestg': recipient_bitrates,
                'podcastInfo': podcast_info,
                'with_status_message': False,
                'consume_notify': not manual,
            },
        })

        logger.log("ENQUEUED AUTOMATICALLY! To: ", list(recipients))

    db_users = SQLighter(db_path)

    pgd = app.service.record.helpers.get_record_uniq_id(last_guid, last_pub_date_strped, last_title)
    # INFO: обновление инф. о последнем обновлении канала
    db_users.update_channel_last_guid_date(channel['id'], pgd, last_date)

    flag_nosubs_for_digest(
        nosub_connections_to_pgd, pgd, last_date, channel['id'],
        db_users=db_users, cursor_dates=nosub_cursor_dates,
        latest_at=_when(newest_pub_date))

    # обновление данных о последнем выпуске для пользователей.
    # guids пуст, когда слать было некому (links.pop() выше); курсоры «тихого
    # старта» всё равно ставим на последний выпуск, иначе они навсегда "__":
    # каждый новый выпуск снова «тихий», и платные ничего не получают.
    if len(guids) > 0 or quiet_start:

        # для пользователей с подпиской
        if len(guids) > 0 or quiet_start:
            for user_tg_id in target_chats:

                # если канал, то обновить владельца, если его уже нет в общем списке
                if 'based_on_user_id' in target_chats[user_tg_id] \
                        and target_chats[user_tg_id]['based_on_user_id']:
                    user_tg_id = target_chats[user_tg_id]['based_on_user_id']
                    if user_tg_id in target_chats:
                        continue

                try:
                    db_users.update_sub_last_guid_and_date(
                        user_tg_id, channel['id'], pgd, last_date)
                except Exception as e:
                    logger.err("podacstUpdater/db_after_ops2: ", e)
                    return ChannelUpdateResult(new_recs_flag, 'fetched')

    db_users.close()

    return ChannelUpdateResult(new_recs_flag, 'fetched')


def _answered_feed_url(channel, pc_info):
    """The feed's address when only its form without "www." answered.

    podcast_info_query retries a refused www. address without it (Europe 1
    answers 403 there and redirects the other to its new host): stored, the
    next circle asks the address that answers instead of a refusal every
    hour. It is the same feed that was parsed, so no cursor changes. A stored
    address that answers keeps it (the feed's URL is never the catalog's).
    """
    try:
        stored = str(channel['rss_link'] or '')
    except (KeyError, IndexError, TypeError):
        return None
    answered = str((pc_info or {}).get('feedUrl') or '')
    if stored and answered and answered != stored and answered == stored.replace("www.", ""):
        return answered
    return None


def _persist_channel_http_validators(channel, pc_info):
    if not pc_info:
        return
    new_etag = pc_info.get('http_etag')
    new_lm = pc_info.get('http_last_modified')
    try:
        old_etag = channel['http_etag']
    except (KeyError, IndexError, TypeError):
        old_etag = None
    try:
        old_lm = channel['http_last_modified']
    except (KeyError, IndexError, TypeError):
        old_lm = None
    answered = _answered_feed_url(channel, pc_info)
    if new_etag == old_etag and new_lm == old_lm and answered is None:
        return
    db_users = SQLighter(db_path)
    try:
        db_users.update_channel_http_validators(
            channel['id'], new_etag, new_lm, expected_rss_link=channel['rss_link'],
            rss_link=answered)
        if answered is not None:
            logger.log("Feed answered without www for channel", channel['id'], "; stored:", answered)
    except Exception as e:
        logger.err("podcastsUpdater/persistHttpValidators: ", e)
    finally:
        db_users.close()


def _when(value):
    """A cursor/channel/pubDate string as an aware datetime, or None."""
    if value is None or str(value).strip() in ('', 'None'):
        return None
    try:
        when = lib.tools.time_tools.general.prepare_date_time_from_formatted(str(value))
    except Exception:
        return None
    # get_strped_datetime answers 1970-01-01 when it cannot parse: unknown, not old
    return None if when is None or when.year <= 1970 else when


def _channel_last_date(channel):
    try:
        return channel['last_date']
    except (KeyError, IndexError, TypeError):
        return None


def flag_nosubs_for_digest(
        nosub_last_guids, latest_pgd, latest_date, channel_id, db_users=None,
        cursor_dates=None, latest_at=None):
    # Канал без разобранного выпуска: сравнивать не с чем. Раньше чаты с
    # настоящим курсором получали «вышли новые выпуски», а курсор затирался "__".
    if is_empty_cursor(latest_pgd):
        return
    cursors = nosub_last_guids or {}
    # пустой курсор («тихий старт»): переставить без напоминания
    quiet = [u for u, guid in cursors.items() if is_empty_cursor(guid)]
    # «новое» — выпуск позже по дате, а не другой id (см. nosub_users_behind).
    # Даты разбираем только у тех, чей id отличается: у TED ~10k бесплатных.
    candidates = {
        u: guid for u, guid in cursors.items()
        if not is_empty_cursor(guid) and guid != latest_pgd}
    seen = None
    if latest_at is not None and cursor_dates:
        seen = {u: _when(cursor_dates.get(u)) for u in candidates}
    behind = nosub_users_behind(
        candidates, latest_pgd, seen_at=seen, latest_at=latest_at)
    if not behind and not quiet:
        return
    own_db = db_users is None
    if own_db:
        db_users = SQLighter(db_path)
    try:
        remind = set(behind)  # TED alone has ~10k free listeners: no list scans
        # Without its episode the digest falls back to the generic text;
        # the flags and cursors below must still be written.
        try:
            listening.flag_digest(behind, channel_id, latest_pgd, database=db_path)
        except Exception as e:
            logger.warn("podcastsUpdater/flagDigest:", channel_id, e)
        for user_tg_id in behind + quiet:
            if user_tg_id in remind:
                storage.set_new_podcast_available_flag(user_tg_id)
            try:
                db_users.update_sub_last_guid_and_date(
                    user_tg_id, channel_id, latest_pgd, latest_date)
            except Exception as e:
                logger.err("podcastsUpdater/nosub_last_guid: ", e)
    finally:
        if own_db:
            db_users.close()


def update_feed(data: ControllerParams):
    db_users = SQLighter(db_path)
    is_user_have_bot_subscription = db_users.is_user_have_bot_subscription(data['chat_id'])
    send_promo_message = not is_user_have_bot_subscription
    user_podcast_count = int(db_users.get_uccs_count_by_tg(data['chat_id']))
    db_users.close()

    if send_promo_message:
        promo_message = get_message('another_projects_text', data['language_code'])
        promo_message += "\n\n" + get_promo_messages(data['language_code'])
        outer_sender(data['chat_id'], [{'type': 'text', 'text': promo_message}])

    # сообщение "необходимо время" + ограничения
    need_time_to_load_message = get_message(
        "needTimeToLoad", data['language_code'])
    need_time_markup = go_back_inline_markup(data['language_code'])
    if (
            not is_user_have_bot_subscription
            and (user_podcast_count > max_subscriptions_without_tariff)
    ):
        need_time_to_load_message += "\n\n" + get_message(
            'withoutTariffUpdateLimited', data['language_code'])
        # any plan lifts the limit: every plan's invoice is one tap away
        need_time_markup = plans_offer(data['language_code'], free_bronze=True)[1] + need_time_markup

    notify_as_message = data.get('callback', None) is None or send_promo_message

    # Command or promo message is sent
    if notify_as_message:
        render_messages(
            data['chat_id'],
            [{
                'type': 'text', 'text': need_time_to_load_message, 'disable_web_page_preview': True,
                'reply_markup': need_time_markup}],
            resending=True)
        storage.del_user_state(data['chat_id'])
        storage.add_user_state(data['chat_id'], "menu")
    else:
        notify(
            data['callback'], data['message'],
            need_time_to_load_message)

    outbox.enqueue(
        {
            'action': 'update', 'user_id': data['chat_id'],
            'func_params': {
                'data': data,
                'is_user_have_bot_subscription': is_user_have_bot_subscription}
        })

    # Don't change state because notified and messages were not sent
    if not notify_as_message:
        return False


def update_feed_thread(input_data, thonbot):
    func_params = input_data['func_params']
    data = func_params.get('data')
    if data is None:
        data = {
            'chat_id': func_params.get('chat_id', input_data.get('user_id')),
            'language_code': func_params.get('language_code'),
            'callback': None,
            'message': None,
        }
    is_user_have_bot_subscription = func_params['is_user_have_bot_subscription']

    db_users = SQLighter(db_path)
    new_records_check = False
    connections = db_users.get_uccs_by_tg(
        data['chat_id'], is_user_have_bot_subscription=is_user_have_bot_subscription)
    db_users.close()

    for connection in connections:
        # Progress for the outbox: a refresh of 100+ feeds is long but alive,
        # it must not read as a stuck worker (outbox.release_stalled).
        try:
            outbox.touch(
                input_data.get('outbox_id'),
                attempts=input_data.get('outbox_attempts'))
        except Exception as e:
            logger.err("podcastsUpdater/update_feed_thread touch:", e)
        db_users = SQLighter(db_path)
        channel = db_users.get_channel(connection['channel_id'])
        db_users.close()
        if channel is not None:
            new_records_check = send_new_records_by_channel(
                channel, [connection], thonbot=thonbot,
                manual=True) or new_records_check

    if not new_records_check:
        render_messages(
            data['chat_id'], [{
                'type': 'text', 'text': get_message("noNewRecords", data['language_code']),
                'reply_markup': go_back_inline_markup(data['language_code'])}])
