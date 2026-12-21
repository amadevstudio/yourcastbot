# -*- coding: utf-8 -*-
# import telebot
# from telebot import apihelper
import json
import re
import typing
from hashlib import sha256
from typing import TypedDict

from telebot import types

import app.i18n.messages
import app.service.podcast.card
import app.service.podcast.podcast
import app.service.record.helpers
import app.service.user.language
from lib.markup import telegram_html
from agent.bot_telebot import bot
from app.controller.builders.podcastModule import (
    filter_genre, channel_query)
from app.controller.builders.recsModule import load_records_data, send_apple_episode_later, send_ivoox_episode_later
from app.controller.general.notify import notify
from app.core.message.navigationBuilder import get_full_message_navigation, FullMessageNavigation, \
    determine_search_query_and_page
from app.core.sender.send_record_helper import transform_duration, get_file_size_HTTP
from app.i18n.messages import get_message, emojiCodes, get_message_rtd
from app.repository.storage import storage, telegram_cache
from app.routes.message_tools import go_back_inline_markup
from app.routes.ptypes import ControllerParams, InlineControllerParams
from app.routes.routes_list import AvailableRoutes
from app.service import analytics_events
from app.service.podcast import apple_episode, catalog, episode_search, ivoox, opml, spotify
from app.service.record.caption import record_caption
from app.service.record.media import MediaEvidence
from app.service.record.delivery import fetch_by_url_first, telegram_duration
from config import db_path, botName, server, maxPodcastDateCallDataHexLen
from db.connection import connect_sqlite
from db.sqliteAdapter import SQLighter
from lib.telegram.general.message_master import render_messages, MessageStructuresInterface, \
    InlineButtonData
from lib.tools.logger import logger

PER_PAGE = 5


APPLE_PODCAST_LINK = re.compile(r'https?://(?:podcasts|itunes)\.apple\.com/\S*?/id(\d+)')
FEED_LINK = re.compile(r'https?://\S+', re.I)
NOT_A_FEED = 'notFeed'  # feed_page: the link opened no feed (popped before the page is drawn)


def apple_podcast_id(text) -> int | None:
    """The iTunes id in a link from Apple Podcasts, or None."""
    found = APPLE_PODCAST_LINK.search(str(text or ''))
    return int(found.group(1)) if found else None


def feed_page(url: str, ivoox_show: str = None) -> dict:
    """The podcast page an RSS link opens: the show we poll at that address, or the catalog's
    show with that feed (matched as an OPML import matches it: iTunes-listed delivery), else
    the feed itself. An iVoox show (`ivoox_show`) is the channel we poll from it, whatever the
    slug of its address."""
    connection = connect_sqlite(db_path)
    try:
        known = opml.known_channels(connection)
    finally:
        connection.close()
    if ivoox_show is not None:
        url = ivoox.stored_feed(ivoox_show, known.keys()) or url
    root, _ = app.service.podcast.podcast.podcast_info_query({'rss_link': url}, 'rss', cached=True)
    title = '' if root is False else next(
        (str(child.text or '').strip() for child in root if child.tag == 'title'), '')
    channel_id, service_id, service_name = opml.resolve(opml.Feed(title or url, url), known)
    page = {'id': channel_id} if channel_id is not None else {'sId': service_id, 'sName': service_name}
    if channel_id is None and service_name == 'rss' and not title:
        page[NOT_A_FEED] = True  # no feed answered and we poll nothing there: maybe a page to read
    return page


def _open_unclear_spotify(data: ControllerParams, named) -> bool:
    """A Spotify link the catalog has no one show for: a search by its name, else why it did not open."""
    if named is None:
        render_messages(data['chat_id'], [{
            'type': 'text', 'text': get_message('spotifyNotFound', data['language_code']),
            'reply_markup': go_back_inline_markup(data['language_code'])}], resending=True)
        return True
    data['message'].text = named.show[:catalog.MAX_SEARCH_CHARS // 2]
    data['route_name'] = 'search'
    data['united_data'] = {}
    if storage.get_user_curr_state(data['chat_id']) == 'addBRss':
        storage.del_user_curr_state(data['chat_id'])
    storage.add_user_state(data['chat_id'], 'search')
    search(data)
    return True


def open_link(data: ControllerParams, text) -> bool:
    """A link sent to the bot opens its podcast: a show or an episode in Apple Podcasts, iVoox or Spotify
    (an episode is also sent, as a click on it would send it), or an RSS feed. False: not a link."""
    text = str(text or '').strip()
    analytics_events.link_sent(data['chat_id'], text)
    itunes_id = apple_podcast_id(text)
    spotify_link = spotify.parse(text) if itunes_id is None else None
    spotify_episode = None
    if spotify_link is not None:
        named = spotify.describe(spotify_link)
        found = spotify.find(spotify_link, named) if named is not None else None
        if found is None:
            return _open_unclear_spotify(data, named)
        itunes_id, spotify_episode = found.show_id, found.guid
    ivoox_link = ivoox.parse(text) if itunes_id is None else None
    if ivoox_link is not None and ivoox_link.show is None:  # an episode: its page names the show
        ivoox_link = ivoox_link._replace(show=ivoox.show_of_episode(ivoox_link.episode))
    if itunes_id is not None:
        page = {'sId': itunes_id, 'sName': 'itunes'}
    elif ivoox_link is not None and ivoox_link.show is not None:
        page = feed_page(ivoox.feed_url(ivoox_link.show), ivoox_show=ivoox_link.show)
    elif ivoox_link is not None:  # an iVoox episode whose page did not say its show
        return False
    elif FEED_LINK.fullmatch(text):
        from app.service.studio import screens as studio_screens
        # while Studio is on, a line at once: finding the feed and reading the page take seconds
        status = None
        if studio_screens.enabled():
            status = studio_screens.reading_status(data['chat_id'], data['language_code'], text,
                                                   getattr(data['message'], 'message_id', None))
        page = feed_page(text)
        # no podcast there: a page to make a podcast of (app/service/studio), else the page as before
        if page.pop(NOT_A_FEED, False):
            opened = studio_screens.open_page(data, text, status)
            if opened is not None:
                if opened and storage.get_user_curr_state(data['chat_id']) == 'addBRss':
                    storage.del_user_curr_state(data['chat_id'])
                return True
        studio_screens.drop_status(data['chat_id'], status)
    else:
        return False

    data['route_name'] = 'podcast'
    data['message'].text = json.dumps(page)
    channel_query(data)
    # Back from the podcast goes past the link page, not into its "wrong link"
    if storage.get_user_curr_state(data['chat_id']) == 'addBRss':
        storage.del_user_curr_state(data['chat_id'])
    storage.add_user_state(data['chat_id'], 'podcast')

    episode_link = apple_episode.parse(text) if itunes_id is not None else None
    if episode_link is not None:
        send_apple_episode_later(episode_link, data['chat_id'], data['language_code'])
    if spotify_link is not None and spotify_link.kind == 'episode':
        if spotify_episode is not None:
            send_apple_episode_later(apple_episode.Link(itunes_id, 0, 'us'), data['chat_id'], data['language_code'],
                                     guid=spotify_episode)
        else:  # the show's page is open anyway
            render_messages(data['chat_id'], [{
                'type': 'text', 'text': get_message('notFoundOrFuture', data['language_code'])}])
    if ivoox_link is not None and ivoox_link.show is not None and ivoox_link.episode is not None:
        send_ivoox_episode_later(page, ivoox_link.episode, data['chat_id'], data['language_code'])
    return True


def search(data: ControllerParams):
    current_state_data = determine_search_query_and_page(
        data['callback'], data['message'], data['united_data'], numbers_are_pages=False)
    search_query = current_state_data.get('search', None)
    only_episodes = current_state_data.pop('e', None)  # the button "more episodes"; never kept in the state

    # a link opens its podcast, as on the link page: subscriptions move over one link at a time
    if data['message'] is not None and open_link(data, search_query):
        return False

    if search_query is None:
        render_messages(data['chat_id'], [{
            'type': 'text',
            'text': get_message("searchAdv", data['language_code']),
            'reply_markup': go_back_inline_markup(data['language_code'])
        }])
        return

    if catalog.search_term_too_long(search_query):
        from app.service.studio import screens as studio_screens
        text = get_message('searchTooLong', data['language_code'])
        # Old search pages can still be tapped; a callback toast is limited to 200 characters.
        if data['callback'] is None and studio_screens.enabled():
            text += "\n\n" + get_message('studioHint', data['language_code'])
        notify(data['callback'], data['message'], text=text, resending=True, save_state=True)
        return False

    if only_episodes and search_query is not None:
        episodes = episode_search.look(search_query).result(catalog.TIMEOUT[1])
        if episodes:
            render_messages(data['chat_id'], construct_episodes_message(episodes, data['language_code']))
            storage.set_user_state_data(data['chat_id'], data['route_name'], {**current_state_data, 'p': 1})
            return

    # beside the shows, on their first page
    looking = episode_search.look(search_query) if str(current_state_data.get('p', 1)) == '1' else None

    try:
        message_navigation = get_full_message_navigation(
            current_state_data['p'], search_query,
            make_search, [search_query], None, None, PER_PAGE,
            [{'have_new_episodes': 'DESC'}, 'channels.name'],
            data['language_code'], typing.cast(AvailableRoutes, data['route_name']),
            back_button_text='goBackMenu', order_builder=None, with_pro_tip=False, with_exit_search_button=False)
    except Exception as e:
        logger.err(e)
        notify(data['callback'], data['message'], text=get_message('parsingError', data['language_code']))
        return False

    episodes = looking.result() if looking is not None else []
    shows = message_navigation['page_data'].get('count', 0)
    if data['message'] is not None and data['callback'] is None:
        analytics_events.search_results(data['chat_id'], shows, len(episodes))

    if 'error' in message_navigation['page_data']:
        if message_navigation['page_data']['error'] == 'empty' and episodes:
            render_messages(data['chat_id'], construct_episodes_message(episodes, data['language_code'], shows=False),
                            resending=data['is_command'])
            storage.set_user_state_data(data['chat_id'], data['route_name'], {**current_state_data, 'p': 1})
            return
        if message_navigation['page_data']['error'] == 'empty':
            error_message = get_message('searchResultsNotFound', data['language_code'])
        else:
            error_message = get_message_rtd(['errors', 'unknown'], data['language_code'])
        notify(data['callback'], data['message'], text=error_message, resending=True)
        return False

    search_msg = construct_search_message(message_navigation, data['language_code'], episodes)

    render_messages(data['chat_id'], search_msg, resending=data['is_command'])

    storage.set_user_state_data(data['chat_id'], data['route_name'],
                                {**current_state_data, 'p': message_navigation['page_data']['current_page']})


class SearchResult(TypedDict):
    title: str
    collectionId: str
    trackCount: int
    lastDate: str


def make_search(message_text: str, _, per_page: int = PER_PAGE, offset: int = 0) \
        -> TypedDict('MakeSearch', {'results': list[SearchResult], 'count': int}):
    cache_key = f'itunes/search/{message_text}'
    cached_result = telegram_cache.get_cached(cache_key)

    if cached_result is None:
        # Apple and the Podcast Index together: either answering is enough
        result = catalog.search(message_text)
        telegram_cache.add_cache(cache_key, result)
    else:
        result = cached_result

    podcast_results = []

    item_counter = 0
    per_page_limit = 0
    for item in result["results"]:
        item_counter += 1

        # if "feedUrl" in result:
        if item_counter <= offset:
            continue

        podcast_results.append({
            'title': item['collectionName'],
            'collectionId': item['collectionId'],
            'trackCount': item.get('trackCount', 0),
            'lastDate': app.service.record.helpers.prepare_podcast_update_time(item.get('releaseDate'))
        })

        per_page_limit += 1
        if per_page_limit == per_page:
            break

    return {'results': podcast_results, 'count': result['resultCount']}


def _episode_rows(episodes) -> list[list[InlineButtonData]]:
    def cut(text, limit):
        text = telegram_html.plain_text(text)
        return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'
    return [[{'text': f"🎧 {cut(episode['title'], 60)} – {cut(episode['show'], 30)}",
              'callback_data': episode_search.button_data(episode)}] for episode in episodes]


def construct_episodes_message(episodes, language_code: str, shows: bool = True) -> list[MessageStructuresInterface]:
    """The episodes found, a tap sends one; back to the shows of the same query while there are any."""
    rows = _episode_rows(episodes)
    if shows:
        rows.append([{'text': get_message('searchBackToShows', language_code), 'callback_data': {'tp': 'search', 'p': 1}}])
    return [{
        'type': 'text',
        'text': get_message('searchEpisodesFound', language_code) + "\n\n" + get_message(
            'searchEpisodesHint', language_code),
        'reply_markup': rows + go_back_inline_markup(language_code)
    }]


def send_found_episode(data: ControllerParams):
    """A tap on an episode found by search: that episode, as a click in its podcast's list sends it."""
    tapped = json.loads(data['callback'].data)
    notify(data['callback'], data['message'], get_message('needTimeToLoad', data['language_code']), False)
    link = apple_episode.Link(int(tapped['s']), int(tapped['e']), 'us')
    send_apple_episode_later(link, data['chat_id'], data['language_code'], guid=episode_search.guid(link.episode_id))


def construct_search_message(message_navigation: FullMessageNavigation, language_code: str, episodes=()) \
        -> list[MessageStructuresInterface]:
    res_keyboard: list[list[InlineButtonData]] = []
    disk_emoji = emojiCodes.get('disk')

    res: SearchResult
    for res in message_navigation['page_data']['data']:
        res_keyboard.append([
            {'text': f"{res['title']} – {res['trackCount']} {disk_emoji} {res['lastDate']}",
             'callback_data': {'tp': 'podcast', 'sId': res['collectionId']}}
        ])

    res_keyboard += _episode_rows(episodes[:episode_search.UNDER_SHOWS])
    if len(episodes) > episode_search.UNDER_SHOWS:
        res_keyboard.append([{
            'text': get_message('searchMoreEpisodes', language_code), 'callback_data': {'tp': 'search', 'e': 1}}])

    if message_navigation['page_data']['page_count'] is not None and message_navigation['page_data']['page_count'] > 1:
        res_keyboard += [[{
            'text': get_message('page', language_code) + ' 1',
            'callback_data': {'tp': 'search', 'p': 1}
        }, {
            'text': f"{get_message('page', language_code)} {message_navigation['page_data']['page_count']}",
            'callback_data': {'tp': 'search', 'p': message_navigation['page_data']['page_count']}
        }]]

    if message_navigation['nav_layout_parts'] is not None:
        if message_navigation['nav_layout_parts'].get('exit_search_mode_row', None) is not None:
            res_keyboard += [message_navigation['nav_layout_parts']['exit_search_mode_row']]
        res_keyboard += [message_navigation['nav_layout_parts']['navigation_row']]

    return [{
        'type': 'text',
        'text': get_message("searchResults", language_code) + "\n"
                + message_navigation['routing_helper_message']
                + ("\n\n" + get_message('searchEpisodesHint', language_code) if episodes else ''),
        'reply_markup': res_keyboard
    }]


# !!!!!!!!!!!!!!!!!!!!!!!!!!
# добавление подкаста по rss
def open_adding_by_rss_page(data: ControllerParams):
    rrs_page_message = construct_adding_by_rss_page(data['language_code'])

    render_messages(data['chat_id'], [{
        'type': 'text', 'text': rrs_page_message['message'], 'reply_markup': rrs_page_message['markup']}])


def construct_adding_by_rss_page(language_code):
    # subscriptions from another app: an OPML file sent to the bot (opmlModule); a page or a file to make
    # a podcast of (app/service/studio), while it is on
    from app.service.studio import screens as studio_screens
    message = get_message("addingByRssMessage", language_code) + "\n\n" + get_message("opmlHint", language_code)
    if studio_screens.enabled():
        message += "\n\n" + get_message("studioHint", language_code)
    return {
        "message": message,
        "markup": go_back_inline_markup(language_code)
    }


def show_adding_rss_result(data: ControllerParams):
    if data['message'] is None:
        notify(data['callback'], data['message'], get_message_rtd(['errors', 'unknown'], data['language_code']))
        return False

    if not open_link(data, data['message'].text):
        render_messages(data['chat_id'], [{
            'type': 'text', 'text': get_message("wrongUrl", data['language_code']),
            'reply_markup': go_back_inline_markup(data['language_code'])
        }])
        return
    return False


def inline_podcast_searcher(data: InlineControllerParams):
    inline_query = data['inline']
    splitter = " / "
    max_results = 50

    query = inline_query.query
    record_query = None

    if splitter in query:
        query, record_query = query.split(splitter, 1)

    try:
        if catalog.search_term_too_long(query):
            bot.answer_inline_query(inline_query.id, [], cache_time=0, is_personal=True)
            return
        result = catalog.search(query)
    except Exception:
        # TODO
        # print error
        # answer inline
        return

    founded_count = int(result['resultCount'])
    founded_count = max_results if founded_count > max_results else founded_count

    inline_buttons = []

    if founded_count == 0:
        return

    db = SQLighter(db_path)
    user = db.get_user_by_tg(inline_query.user_id)
    if user is not None:
        language_code = app.service.user.language.user_language(user['lang'])
    else:
        language_code = "en"
    db.close()

    # def get_rss_data(collection_id, rss_datas, index):
    # 	podcastExists, podcastRssData = podcastModule.getPodcastData(None, collection_id)
    # 	if podcastExists:
    # 		rss_datas[index] = podcastRssData

    # ответ с подкастами
    if record_query is None or record_query == "":
        db = SQLighter(db_path)
        podcasts = []
        # rss_datas = [None] * founded_count
        # threads = [None] * founded_count
        for i in range(founded_count):
            podcast_data = result['results'][i]
            podcast = db.get_channel_by_service(podcast_data['collectionId'], 'itunes')
            podcasts.append({'podcast': podcast, 'podcastData': podcast_data})
        db.close()

        # # Too long to load all rss data
        # 	threads[i] = Thread(target=get_rss_data, args=(podcastData['collectionId'], rss_datas, i))
        # 	threads[i].start()
        # for i in range(founded_count):
        # 	threads[i].join()

        for i in range(founded_count):
            button = construct_inline_podcast_searcher_channel(
                # podcasts[i]['podcast'], podcasts[i]['podcastData'], rss_datas[i], language_code)
                podcasts[i]['podcast'], podcasts[i]['podcastData'], None, language_code)
            inline_buttons.append(button)

    # ответ с аудиовыпусками
    else:
        podcast_data = result['results'][0]

        try:
            page = int(record_query)
        except Exception:
            page = None

        payload = {'entity': 'podcast', 'id': podcast_data['collectionId']}
        root, pc_info = app.service.podcast.podcast.podcast_info_query(payload, cached=True)

        if root is False:
            return

        # Getting records info
        if page is None:
            rd = load_records_data(root, search_query=record_query, take_file_links=True)
        else:
            rd = load_records_data(root, curr_page=page, take_file_links=True)

        founded_count = len(rd['title'])
        founded_count = max_results if founded_count > max_results else founded_count
        inline_buttons = construct_inline_podcast_searcher_records(podcast_data, rd, founded_count, language_code)

    try:
        bot.answer_inline_query(
            inline_query.id, inline_buttons,
            cache_time=(300 if server else 1))
    except Exception as e:
        logger.err(e)


def construct_inline_podcast_searcher_channel(podcast, podcast_data, rss_podcast_data, language_code):
    inline_id = f"itunes_{podcast_data['collectionId']}"

    last_update = app.service.record.helpers.prepare_podcast_update_time(podcast_data.get('releaseDate'))

    # получение картинок
    thumb_url = None
    itunes_artwork_size_keys = [
        # 'artworkUrl30', 'artworkUrl60',
        'artworkUrl100', 'artworkUrl600']
    for sizeKey in itunes_artwork_size_keys:
        if sizeKey in podcast_data:
            if thumb_url is None:
                thumb_url = podcast_data[sizeKey]
            photo_url = podcast_data[sizeKey]

    # получение ссылки на подкаст
    if podcast is not None:
        open_mode, open_id = "podcast", podcast['id']
    else:
        open_mode, open_id = "podcastItunes", podcast_data['collectionId']
    url = f"t.me/{botName}?start={open_mode}_{open_id}"

    description = f"{podcast_data['trackCount']} {emojiCodes.get('disk')}" \
                  + " " + last_update

    # получение жанров
    primary_genre_name = podcast_data.get('primaryGenreName', '')
    genres = [
        (genre, genre == primary_genre_name)
        for genre in map(filter_genre, podcast_data.get('genres') or [])
        if genre is not None]

    # сообщение, которое отправляется при нажатии: feed text goes in through
    # lib.markup.telegram_html (app/service/podcast/card.py)
    site_link = rss_podcast_data['channelLink'] if rss_podcast_data is not None else None
    message_text_content = app.service.podcast.card.search_card_text(
        podcast_data['collectionName'], site_link, podcast_data['collectionViewUrl'],
        podcast_data.get('releaseDate'), open_mode, open_id, genres, language_code, botName)

    # заголовок и body inline результатов: plain text fields
    title = telegram_html.plain_text(podcast_data['collectionName'])
    description = telegram_html.plain_text(description)

    # создание кнопок
    inline_channel_actions = types.InlineKeyboardMarkup()
    inline_channel_actions.row(types.InlineKeyboardButton(
        text=get_message("openThePodcast", language_code),
        url=url))

    button = types.InlineQueryResultArticle(
        id=inline_id, title=title,
        url=url, description=description,
        thumbnail_url=thumb_url, reply_markup=inline_channel_actions,
        input_message_content=types.InputTextMessageContent(
            message_text=message_text_content, parse_mode="HTML"))

    return button


def construct_inline_podcast_searcher_records(podcast_data, rd, founded_count, language_code):
    inline_buttons = []

    db = SQLighter(db_path)
    channel = db.get_channel_by_service(podcast_data['collectionId'], 'itunes')
    db.close()

    for i in range(founded_count):
        pgd = app.service.record.helpers.get_record_uniq_id(rd['guids'][i], rd['pubDates'][i], rd['title'][i])
        inline_id = sha256(
            f"itunes_{podcast_data['collectionId']}_{pgd}".encode('utf-8')
        ).hexdigest()[:64]

        # lastUpdate = app.service.podcast.podcast.prepare_podcast_update_time(podcastData['releaseDate'])

        duration_sec = transform_duration(rd['durations'][i])
        media = MediaEvidence(rd['links'][i], rd['media'][i] if rd.get('media') else None, duration_sec)

        # создание кнопок
        inline_channel_actions = types.InlineKeyboardMarkup()

        try:
            record_size = get_file_size_HTTP(rd['links'][i], media, inline=True) / 1048576  # 1024 * 1024
        except Exception:
            record_size = 51

        # можно отправить через bot api
        if fetch_by_url_first(record_size):

            # для записи прикрепляем кнопку открыть подкаст в боте
            if channel is not None:
                open_podcast_url = f"t.me/{botName}?start=podcast_{channel['id']}"
            else:
                open_podcast_url = f"t.me/{botName}?start=podcastItunes_{podcast_data['collectionId']}"
            inline_channel_actions.row(types.InlineKeyboardButton(
                text=get_message("openThePodcast", language_code),
                url=open_podcast_url))

            # генерация текста выпуска — полный текст
            record_message_text = record_caption(
                language_code, 'default', rd['channelLink'], rd['chName'],
                rd['title'][i], channel['id'] if channel is not None else None,
                rd['pubDatesFormatted'][i], rd['descrs'][i],
                'itunes', podcast_data['collectionId'], bot_reference_botname=False, notice=media.notice())

            button = types.InlineQueryResultAudio(
                id=inline_id, audio_url=rd['links'][i],
                title=telegram_html.plain_text(rd['title'][i]),
                caption=record_message_text,
                parse_mode="HTML", performer=telegram_html.plain_text(rd['chName']),
                audio_duration=telegram_duration(rd['links'][i], duration_sec),
                reply_markup=inline_channel_actions)

        else:
            # генерация ссылки на скачивание подкаста
            dh = sha256(
                pgd.encode('utf-8')).hexdigest()[0:maxPodcastDateCallDataHexLen]
            download_episode_url = f"t.me/{botName}?start="
            if channel is not None:
                download_episode_url += f"episode_{channel['id']}_{dh}_{rd['rssNumbers'][i]}"
            else:
                download_episode_url += f"episodeItunes_{podcast_data['collectionId']}_{dh}_{rd['rssNumbers'][i]}"

            # генерация текста выпуска — короткий текст
            record_message_text = record_caption(
                language_code, 'short', rd['channelLink'], rd['chName'],
                rd['title'][i], channel['id'] if channel is not None else None,
                rd['pubDatesFormatted'][i], rd['descrs'][i],
                'itunes', podcast_data['collectionId'], bot_reference_botname=False, notice=media.notice())

            # получение картинки
            thumb_url = None
            itunes_artwork_size_keys = [
                # 'artworkUrl30', 'artworkUrl60',
                'artworkUrl100', 'artworkUrl600']
            for sizeKey in itunes_artwork_size_keys:
                if sizeKey in podcast_data:
                    if thumb_url is None:
                        thumb_url = podcast_data[sizeKey]

            description = telegram_html.plain_text(rd['chName'])

            inline_channel_actions.row(types.InlineKeyboardButton(
                text=get_message("downloadEpisode", language_code),
                url=download_episode_url))

            button = types.InlineQueryResultArticle(
                id=inline_id, title=telegram_html.plain_text(rd['title'][i]),
                description=description,
                thumbnail_url=thumb_url, reply_markup=inline_channel_actions,
                input_message_content=types.InputTextMessageContent(
                    message_text=record_message_text, parse_mode="HTML"))

        inline_buttons.append(button)
    return inline_buttons
