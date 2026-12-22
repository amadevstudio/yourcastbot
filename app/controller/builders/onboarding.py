# -*- coding: utf-8 -*-
"""The welcome screen: a tap on a popular podcast subscribes to it.

Most new users used to end with the one podcast /start gives them (TED
Talks Daily): the old screen opened a podcast page per tap. Then the top
podcasts in the user's language became checkboxes with one button that
subscribed to the ticked ones, and people ticked and left (26 ticks, 2
subscribe taps in two days of October 2026): a tick looked like done. Now
the tick is the subscription, a second tap undoes it, "Done" only sums up.

The handler cannot read the keyboard back (Telethon callbacks carry only
the data), and the ticks are the chat's subscriptions, read on each tap.
The list must not move when one is ticked, so every button carries the
chat's newest subscription row when the screen was drawn (`u`): rows up to
it are what the user had and stay out of the list, later ones are this
screen's ticks. A checksum of the list rides along too: a list that changed
in between is redrawn, never subscribed to. Telethon gives the data as
bytes. A button drawn before (no `u`) carries a bitmask of ticks that were
never subscribed: its "subscribe" still subscribes them, a tick redraws.

"Popular in your language" is popular among users whose Telegram has that
language, and many listeners of Persian shows run Telegram in English. A
show whose name is written in a script the language does not use (Arabic
letters for English) is left out: the list stays readable. Podcasts the
user already has are left out too: /start again suggests new ones, and
ticking one they have would only re-fetch its feed and take a free slot.

"Popular" is listeners (subscriptions with new episodes on), not the "Top"
screen's average rating: by rating the list was shows a few people rated
high (2026-10-30: an obscure show with a coarse name first in Spanish, while
The Wild Project and Nadie Sabe Nada had 20 listeners each). Only shows in
Apple's catalog with an episode in the last FRESH_DAYS and at least
MIN_LISTENERS listeners: a dead or private feed is a bad first subscription.
"Done" shows once something is ticked: "Done (0)" read as a button to press.
"""
import json
import unicodedata

from app.i18n.messages import get_message
from app.service.podcast.subscription import add_sub
from config import db_path, max_subscriptions_without_tariff
from db.connection import connect_sqlite
from db.sqliteAdapter import SQLighter
from lib.markup import telegram_html
from lib.tools.logger import logger
from lib.telegram.general.message_master import MessageStructuresInterface

PICKS = 5  # a few: the screen leads with typing the chat's own show (the owner's call, 2026-12-13)
# the scripts a language's own listeners read; other languages are not filtered
SCRIPTS = {'en': {'LATIN'}, 'pt': {'LATIN'}, 'es': {'LATIN'}, 'de': {'LATIN'},
           'ru': {'CYRILLIC', 'LATIN'}, 'he': {'HEBREW', 'LATIN'}, 'fa': {'ARABIC', 'LATIN'}}
PICK_ACTION = 'wPick'
SUBSCRIBE_ACTION = 'wSub'
WELCOME_SOURCE = 'w'  # the `s` key of the first screen's buttons: a redraw keeps the intro over the list
NAME_LIMIT = 48
MIN_LISTENERS = 3
FRESH_DAYS = 60


def name_scripts(name) -> set:
    """The scripts the letters of `name` are written in ({'LATIN', 'ARABIC'}...)."""
    return {unicodedata.name(char, '').split(' ')[0] for char in str(name or '') if char.isalpha()}


def readable(name, language_code) -> bool:
    """Every letter in a script the language's readers read ('پادکست WonderLand' is not English)."""
    scripts = SCRIPTS.get(str(language_code or '').split('-')[0].lower())
    return scripts is None or name_scripts(name) <= scripts


def popular_podcasts(language_code, lang_top, limit, database=None, chat_id=None) -> list[dict]:
    """[{id, name}]: the shows with the most listeners (new episodes on), among users with
    this Telegram language (lang_top) or anyone; in Apple's catalog, alive, MIN_LISTENERS+.
    chat_id's own subscriptions do not count: its tick must not move the list it ticked in."""
    connection = connect_sqlite(db_path if database is None else database)
    try:
        rows = connection.execute(
            "SELECT ch.id, ch.name, COUNT(DISTINCT s.user_telegram_id) listeners "
            "FROM user_channel_cs s JOIN users u ON u.telegramId = s.user_telegram_id "
            "JOIN channels ch ON ch.id = s.channel_id "
            "WHERE s.notify = 1 AND u.deleted_at IS NULL AND ch.itunes_id IS NOT NULL AND s.user_telegram_id != ? "
            "AND substr(ch.last_date, 1, 10) >= date('now', ?) %s "
            "GROUP BY ch.id HAVING listeners >= ? ORDER BY listeners DESC, ch.id LIMIT ?"
            % ("AND u.lang = ?" if lang_top else ""),
            ((int(chat_id or 0), '-%d days' % FRESH_DAYS) + ((str(language_code),) if lang_top else ())
             + (MIN_LISTENERS, int(limit)))).fetchall()
    finally:
        connection.close()
    return [{'id': row[0], 'name': row[1]} for row in rows]


def picker(language_code, chat_id=None, mark=None, count=PICKS, database=None) -> tuple[list[dict], int, set]:
    """(the list, its mark, the ids ticked in it): popular podcasts in the user's language first,
    then worldwide ones, readable names only, without the ones this chat had when the screen was
    drawn (subscription rows up to `mark`; None: draw it now). Ticked: subscribed since."""
    db_users = SQLighter(db_path if database is None else database)
    try:
        subs = {} if chat_id is None else {
            row['channel_id']: row['id'] for row in db_users.get_uccs_by_tg(chat_id, notifications_enabled=False)}
        if mark is None:
            mark = max(subs.values(), default=0)
        seen = {channel_id for channel_id, row_id in subs.items() if row_id <= int(mark)}
        top_list, spare = [], count * 2 + len(seen)  # rows left out as unreadable or already subscribed
        for lang_top in (True, False):
            for row in popular_podcasts(language_code, lang_top, count + spare, database, chat_id):
                if len(top_list) >= count:
                    break
                if row['id'] not in seen and readable(row['name'], language_code):
                    top_list.append(dict(row))
                    seen.add(row['id'])
    finally:
        db_users.close()
    return top_list, int(mark), {row['id'] for row in top_list if row['id'] in subs}


def top_podcasts(language_code, chat_id=None, count=PICKS, database=None) -> list[dict]:
    """The list as drawn now: without any podcast this chat is subscribed to."""
    return picker(language_code, chat_id, None, count, database)[0]


def list_checksum(top_list) -> int:
    return sum((index + 1) * int(row['id']) for index, row in enumerate(top_list)) % 997


def picked(top_list, mask) -> list[dict]:
    return [row for index, row in enumerate(top_list) if int(mask) >> index & 1]


def welcome_message(language_code, top_list, ticked=(), mark=0, note=None,
                    intro=False) -> list[MessageStructuresInterface]:
    """The screen: search first, a button per podcast (ticked: subscribed), "Done" and skip.
    Text typed on it is a search, as on any screen: the text says so.
    `note` (plain text already escaped) goes under the hint: what a tap could not do.
    `intro`: the first screen (/start), what the bot does over the list; its buttons say so."""
    checksum = list_checksum(top_list)
    source = {'s': WELCOME_SOURCE} if intro else {}
    rows = [[{'text': get_message('goToSearch', language_code), 'callback_data': {'tp': 'search'}}]]
    for index, row in enumerate(top_list):
        name = telegram_html.plain_text(row['name'])[:NAME_LIMIT]
        rows.append([{
            'text': ('✅ ' if row['id'] in ticked else '▫️ ') + name,
            'callback_data': {'tp': PICK_ACTION, 'i': index, 'u': int(mark), 'h': checksum, **source},
        }])
    picked_count = sum(1 for row in top_list if row['id'] in ticked)
    if picked_count:
        rows.append([{
            'text': get_message('welcomeSubscribePicked', language_code).format(count=picked_count),
            'callback_data': {'tp': SUBSCRIBE_ACTION, 'u': int(mark), 'h': checksum, **source},
        }])
    rows.append([{'text': get_message('skipWelcome', language_code), 'callback_data': {'tp': 'menu'}}])
    text = get_message('welcomePickSearch', language_code)
    if intro:
        text = get_message('welcomeIntro', language_code) + '\n\n' + text
    if top_list:
        text += '\n\n' + get_message('welcomePickHint', language_code)
    if note:
        text += '\n\n' + note
    return [{'type': 'text', 'text': text, 'reply_markup': rows}]


def read_tap(callback_data) -> tuple[int | None, int, int | None, int | None]:
    """(index or None, mask, checksum or None, mark or None) from a welcome button (str, bytes
    or dict). No mark: a button drawn before the tick subscribed, its mask the ticks."""
    try:
        data = json.loads(callback_data) if isinstance(callback_data, (str, bytes)) else dict(callback_data)
    except (TypeError, ValueError):
        return None, 0, None, None
    index, mark = data.get('i'), data.get('u')
    return ((int(index) if index is not None else None), int(data.get('m') or 0), data.get('h'),
            (int(mark) if mark is not None else None))


def from_intro(callback_data) -> bool:
    """The button was on the first screen (/start), not under the nudge or an older picker."""
    try:
        data = json.loads(callback_data) if isinstance(callback_data, (str, bytes)) else dict(callback_data)
    except (TypeError, ValueError):
        return False
    return data.get('s') == WELCOME_SOURCE


def subscribe_room(chat_id, database=None):
    """How many more podcasts this chat may add: None when unlimited (a running plan)."""
    db_users = SQLighter(db_path if database is None else database)
    try:
        subscription = db_users.getUserSubscriptionByTg(chat_id)
        if subscription is not None and subscription['tariff_id'] > 0 and subscription['time_left'] > 0:
            return None
        return max(0, max_subscriptions_without_tariff - db_users.get_uccs_count_by_tg(chat_id))
    finally:
        db_users.close()


def subscribe(chat_id, rows, database=None, subscriber=add_sub) -> tuple[list[str], list[str], list[str]]:
    """Subscribe to rows in order: (subscribed names, failed names, names over the free limit)."""
    room = subscribe_room(chat_id, database)
    done, failed, over = [], [], []
    db_users = SQLighter(db_path if database is None else database)
    try:
        channels = {row['id']: db_users.get_channel(row['id']) for row in rows}
    finally:
        db_users.close()
    for row in rows:
        name = telegram_html.plain_text(row['name'])
        if room is not None and len(done) >= room:
            over.append(name)
            continue
        channel = channels.get(row['id'])
        if channel is None:
            failed.append(name)
            continue
        try:
            if channel['itunes_id']:
                result, _ = subscriber(chat_id, channel['id'], channel['itunes_id'], 'itunes')
            else:
                result, _ = subscriber(chat_id, channel['id'], channel['rss_link'], 'rss')
        except Exception as e:  # iTunes or the feed did not answer: name it, go on with the rest
            logger.warn("welcome subscribe:", channel['id'], e)
            result = None
        (done if result is not None else failed).append(name)
    return done, failed, over


def unsubscribe(chat_id, row, database=None):
    """A second tap on a ticked podcast: the subscription this screen made goes."""
    db_users = SQLighter(db_path if database is None else database)
    try:
        db_users.remove_sub(chat_id, row['id'], None, 'itunes')
    finally:
        db_users.close()


def result_message(language_code, done, failed, over) -> list[MessageStructuresInterface]:
    def names(items):
        return ', '.join(telegram_html.escape(item) for item in items)

    parts = []
    if done:
        parts.append(get_message('welcomeSubscribed', language_code).format(names=names(done)))
    if failed:
        parts.append(get_message('welcomeSubscribeFailed', language_code).format(names=names(failed)))
    if over:
        parts.append(get_message('freeLimitReached', language_code).format(
            limit=max_subscriptions_without_tariff) + ': ' + names(over))
    rows = [[{'text': get_message('goToSearch', language_code), 'callback_data': {'tp': 'search'}}],
            [{'text': get_message('goBackMenu', language_code), 'callback_data': {'tp': 'menu'}}]]
    return [{'type': 'text', 'text': '\n\n'.join(parts), 'reply_markup': rows}]
