import datetime
import html
import json
import os
import threading
import time
from hashlib import sha256
from typing import Union, Any, TypedDict

from lib.telegram.telebot.types import Message, ApiException, InlineKeyboardButton, InlineKeyboardMarkup

from agent import bot_telethon
from agent.bot_telebot import bot
from app.controller.builders.adminModule import send_message_to_creator
from app.controller.builders.channelModule import bot_removed_from_channel_reaction, get_channel_title
from app.controller.types_helpers.recs import rec_callback_data_identifier
from app.core.sender import outbox
from app.i18n.messages import (
    get_message, get_message_rtd, emojiCodes, format_record_unavailable)
from app.repository.storage import storage, telegram_cache
from app.service.podcast import episode_subscribe
from app.service.record import share
from app.service.record.caption import (
    DescriptionModeOptions, notice_line, record_caption, record_description_message, record_rich_html)
from app.service.record.media import MediaEvidence
from app.service.record.helpers import transform_duration  # noqa: F401  (read from here by the updater)
from app.service.record.text_format import (
    BRIEF, CAPTION, DESCRIPTION_ACTION, EPISODE_FORMAT_HINT_ACTION, META, RICH, SEPARATE, user_format)
from app.service.record.delivery import Upload, fetch_by_url_first, may_download, telegram_duration, upload_order
from app.service.ai import hint as summary_hint, paid_models, summary as ai_summary
from db import ai, episodes, usage
from config import botName, creatorId, storageChatId, work_dir, maxPodcastDateCallDataHexLen, db_path, \
    trust_rss_podcasts
from lib.markup import telegram_html
from lib.requests import requesterModule
from lib.system import space
from lib.system.disk_budget import BudgetedDownload, DiskBudget, DiskBusy, DiskTooSmall
from lib.telegram import limits, rich_message
from lib.net.enclosure import enclosure_host_fault
from lib.telegram.general.errors import get_timeout_from_error_client, get_timeout_from_error_bot, bot_blocked_reaction, \
    user_unavailable_error, message_to_edit_not_found, audio_source_gone, request_entity_too_large, log_caught, \
    entities_parse_error, file_refused
from lib.telegram.general.message_master import outer_sender, message_editor, message_deleter, message_master, \
    render_messages
from lib.tools.logger import Logger
from tools.audio_processing import audio_timing, compress_audio

headers = requesterModule.STD_REQUEST_HEADERS

# No urllib3 retries: a hung CDN must fail this attempt and free the rec
# slot. Outbox fail_or_retry already backs off the row; newest clicks are
# claimed first. Default Retry(total=10) * download timeout occupied all
# four rec workers for tens of minutes (firstory HEAD/read).
requester = requesterModule.Requester(attempts=0, total_attempts=0)

logger = Logger(file="sender")

MB_NUMBER = 1048576  # 1024 * 1024
MAX_LISTED_CHANNELS = 10

# Telegram takes about 20 messages a minute in a group, edits of the status line too. A 47 MB episode
# made 36 of them ("Uploading: 35%"), the audio itself was then refused, and so was every retry.
GROUP_PROGRESS_SECONDS = 10
_group_progress_at: dict[int, float] = {}  # group -> its last percent, of any episode
_group_progress_lock = threading.Lock()


def progress_due(chat_id, now=None) -> bool:
    """May this chat's status line show a new percent? A group: once in GROUP_PROGRESS_SECONDS."""
    if chat_id > 0:
        return True
    now = time.monotonic() if now is None else now
    with _group_progress_lock:
        last = _group_progress_at.get(chat_id)
        if last is not None and now - last < GROUP_PROGRESS_SECONDS:
            return False
        _group_progress_at[chat_id] = now
        return True

# One per bot process: every rec and circle worker thread reserves from it.
disk_budget = DiskBudget(os.path.join(work_dir, "records"))


class AgentDeliveredNothing(RuntimeError):
    """A file only the agent can carry reached no chat. Retry, it is not too big."""

    def __init__(self):
        super().__init__("agent delivered the downloaded file to no chat")


class SizeUnknown(ValueError):
    """The host sent no Content-Length (HEAD and GET). Not a fault: the size comes from the file."""


def get_file_size_HTTP(link: str, media: MediaEvidence | None = None, *, inline=False) -> int:
    # Observe the existing size query only. No extra probes or shared URL cache.
    def headers(fetch):
        if not media or not media.episode:
            return fetch(link)
        try:
            return fetch(link, verify=True, on_resolved=media.observe)
        except requesterModule.requests.exceptions.SSLError:
            if inline:
                raise  # inline has no retry budget; the download button remains
            return fetch(link)  # legacy size path, never evidence

    meta = headers(requester.get_headers)
    content_type = meta.get('Content-Type') or ''
    content_length = meta.get('Content-Length')

    # HEAD often has no Content-Length (chunked / some CDNs). int(None) used to
    # blow up here and the caller silently kept the 51 MB default.
    if 'audio' not in content_type or not content_length:
        logger.log("Can't get file size via headers, trying via pre downloading...")
        meta = headers(requester.get_headers_with_pre_download)
        content_length = meta.get('Content-Length')

    if not content_length:
        raise SizeUnknown("Content-Length is missing")
    return int(content_length)


class OutcomeMessagePauseErrorType(TypedDict):
    timeout: int | None
    createdAt: datetime.datetime | None


class OutcomeMessageErrorType(TypedDict):
    pause: OutcomeMessagePauseErrorType


class OutcomeMessageType(TypedDict, total=False):
    message_id: int
    errors: OutcomeMessageErrorType


def read_episode_formats(chat_ids) -> dict:
    """chat id -> (stored format, hint shown) for the chats that are users."""
    from db.sqliteAdapter import SQLighter
    db_users = SQLighter(db_path)
    try:
        return db_users.get_episode_formats(chat_ids)
    finally:
        db_users.close()


def remember_rich_hint(chat_id) -> None:
    from db.sqliteAdapter import SQLighter
    db_users = SQLighter(db_path)
    try:
        db_users.mark_rich_hint_sent(chat_id)
    finally:
        db_users.close()


class ChatParamsType(TypedDict, total=False):
    silent: bool
    dont_set_resend: bool
    based_on_user_id: int
    bot_reference: bool
    show_updated_text: bool
    description_mode: DescriptionModeOptions


class Sender:

    def __init__(self, thonbot, link, chats: dict[int, ChatParamsType], lang_codes_by_utg, bitrates_tg, podcast_info,
                 with_status_message=True, consume_notify=False,
                 outbox_id=None, outbox_attempts=None, usage_kind='rec'):
        # link — link to file
        # chats — users with params
        # lang_codes_by_utg — tg id to language: {123: 'en'}
        # bitrates_tg — tg id to bitrate
        # podcast_info = {
        # 	'id': id,
        # 	'title': title,
        # 	'descr': descr,
        # 	'itunesLink': itunesLink,
        # 	'channelLink': channelLink,
        # 	'chName': chName,
        # 	'pubDate': pubDate,
        # 	'duration_sec': duration_sec,
        # 	'service_name': serice_name,
        #   'service_id': service_id,
        # 	'send_next_ep_button': boolean,
        # 	'recNum': int  # on publication,
        # 	'recordUniqId': string
        # }

        self.work_dir = work_dir
        self.logger = logger

        self.thonbot = thonbot
        self.bot = bot
        self.link = link
        self.chats = chats
        self.blocked_chats: list[int] = []
        self.lang_codes_by_utg = lang_codes_by_utg
        self.bitrates_tg = bitrates_tg
        self.podcast_info = podcast_info
        # The player's duration is separate from the feed data used for summaries.
        self._audio_duration = telegram_duration(link, podcast_info.get('duration_sec') or 0)
        self._media = MediaEvidence(link, podcast_info.get('media'), podcast_info.get('duration_sec'))
        self._measured_seconds = None
        self.withStatusMessage = with_status_message
        self.consume_notify = bool(consume_notify)
        # the outbox action: 'rec' (a click, counts toward the free limit) or 'circle'
        self.usage_kind = usage_kind
        # the episode's ref when AI summaries are on: the Summary button under the file
        self._summary_ref: str | None = None
        # the episode's ref once remembered (db/ai.py): the Show notes button of a brief episode
        self._episode_ref: str | None = None
        # its row in db/episodes.py: Telegram's file of the audio belongs to it
        self._episode_id: int | None = None
        self.outbox_id = outbox_id
        self.outbox_attempts = outbox_attempts
        self._last_outbox_touch = None
        self._quota_charged = set()
        self._host_fault_noted = False
        self._quota_notified = set()
        # chat id -> how its episode text arrives (users only; the rest keep the caption)
        self.text_formats: dict[int, str] = {}
        self._rich_hint_pending: set[int] = set()
        # chats that got a note in this delivery: one note at a time
        self._hinted: set[int] = set()
        self._delivery_buttons = {}

        self.successfully_sent_to = []
        # chat id -> the delivered audio's message: an automatic summary answers it
        self._audio_messages: dict = {}
        self.outcome_messages: dict[int, OutcomeMessageType] = {}
        self.bitrates = {}
        self.send_attempts = {}
        self._file: BudgetedDownload | None = None
        self.cached_file_id: str | None = None
        self.recordSize: int | None = None
        self.recordSizeMb: float = 51  # will be downloaded and sent via agent by default
        self.compressed_file_size_mb = None
        self.percent_step = 9
        self.last_download_percent = [0]  # using pointers
        self.last_upload_percent = [0]  # using pointers
        self.statusTemplate = ""

        # Message key of the too-big notice, or None: the verdict carries its copy.
        self.__too_big_notice: str | None = None
        self.__record_gone = False

        self.prepare()

        self.sendProgressLast: None | datetime.datetime = None
        self.sendProgressLastMutex = threading.Lock()

    def prepare(self):
        self.logger.log("Start sending: ", datetime.datetime.now())
        self._load_text_formats()

        for chat_id in self.chats:
            self.outcome_messages.setdefault(chat_id, {})
            if not self.__chat_is_silent(chat_id) and self.withStatusMessage:
                send_result = outer_sender(chat_id, [{
                    'type': 'text', 'text': get_message("needTimeToLoad", self.lang_codes_by_utg[chat_id])}])
                if len(send_result) > 0:
                    self.outcome_messages[chat_id]['message_id'] = send_result[-1]['id']
                self.outcome_messages[chat_id]['errors'] = {
                    'pause': {
                        'timeout': None,
                        'createdAt': None
                    }
                }

            self.send_attempts[chat_id] = 0

            bitrate = self.bitrates_tg[chat_id]
            if bitrate not in self.bitrates:
                self.bitrates[bitrate] = []
            self.bitrates[bitrate].append(chat_id)
        self.bitrates = {k: v for k, v in reversed(sorted(self.bitrates.items()))}

        self.__update_status_message("getting_file_size")

        try:
            if storage.enclosure_host_is_cool(self.link):
                self.logger.warn("enclosure host cooling, skip size check")
            else:
                self.recordSize = get_file_size_HTTP(self.link, self._media)
                self.recordSizeMb = self.recordSize / MB_NUMBER
                self.__set_percent_step_dynamic()
        except SizeUnknown as e:
            # Chunked CDNs answer without a size; the upload order is taken from the file on disk.
            self.logger.warn(e, "- size is taken from the file")
        except Exception as e:
            log_caught(self.logger, error=e)
            self._note_host_fault(e)

        self.__prepare_status_template()

        # Статистика по размеру диска, размеру файла и оперативке + то процессов
        try:
            self.logger.log("Memory stat:\n", space.memory_stat())
            self.logger.log("Top processes:\n", space.top())
            self.logger.log("File size (mb): ", self.recordSizeMb)
            self.logger.log("Disk stat:\n", space.storage_stat())
        except Exception as e:
            self.logger.warn(e)

    def _touch_outbox(self):
        if self.outbox_id is None:
            return
        now = datetime.datetime.now()
        if self._last_outbox_touch is not None:
            elapsed = (now - self._last_outbox_touch).total_seconds()
            if elapsed < outbox.TOUCH_MIN_INTERVAL_SECONDS:
                return
        self._last_outbox_touch = now
        try:
            outbox.touch(self.outbox_id, attempts=self.outbox_attempts)
        except Exception as e:
            self.logger.err("outbox touch:", e)

    def _sleep_or_release_flood(self, error):
        """Without an outbox id, sleep. A queued rec job releases the lease."""
        pause = get_timeout_from_error_bot(error)
        if not pause:
            pause = get_timeout_from_error_client(error)
        if not pause:
            return False
        if self.outbox_id is not None:
            raise outbox.OutboxRetryableError(error)
        time.sleep(pause)
        return True

    def _remaining_chats(self):
        remaining = {}
        for chat_id, params in self.chats.items():
            if chat_id in self.successfully_sent_to:
                continue
            if chat_id in self.blocked_chats:
                continue
            remaining[chat_id] = params
        return remaining

    def _sync_outbox_recipients(self):
        """Drop delivered chats from the payload, then charge notify_count."""
        remaining = self._remaining_chats()
        persisted = self.outbox_id is None
        if self.outbox_id is not None:
            remaining_langs = {
                chat_id: self.lang_codes_by_utg[chat_id]
                for chat_id in remaining
                if chat_id in self.lang_codes_by_utg
            }
            remaining_bitrates = {
                chat_id: self.bitrates_tg[chat_id]
                for chat_id in remaining
                if chat_id in self.bitrates_tg
            }
            try:
                persisted = outbox.update_rec_recipients(
                    self.outbox_id, remaining,
                    utglangs=remaining_langs, bitratestg=remaining_bitrates,
                    attempts=self.outbox_attempts) == 1
            except Exception as e:
                self.logger.err("outbox update_rec_recipients:", e)
                persisted = False
        if not self.consume_notify or not persisted:
            return
        for chat_id in list(self.successfully_sent_to):
            self._charge_circle_notify(chat_id)

    def _charge_circle_notify(self, chat_id):
        if chat_id in self._quota_charged:
            return
        if chat_id in self.blocked_chats:
            return
        self._quota_charged.add(chat_id)
        # A channel has no tariff of its own: its deliveries count against the
        # owner, whose notify_count gated the send in the first place.
        billed_id = (self.chats.get(chat_id) or {}).get('based_on_user_id') or chat_id
        from db.sqliteAdapter import SQLighter
        charged, left = False, None
        owner_lang = None
        db_users = SQLighter(db_path)
        try:
            owner = db_users.get_user_by_tg(billed_id)
            if owner is not None:
                owner_lang = owner['lang']
            charged, left = db_users.charge_notify_count(billed_id, 1)
        except Exception as e:
            self.logger.err("circle notify_count:", chat_id, e)
            return
        finally:
            db_users.close()
        if billed_id != chat_id:
            self.logger.log("Channel delivery charged to owner:", chat_id, "owner:", billed_id,
                            "charged:", charged, "left:", left)
        # Tell the billed user once, on the charge that took the last one.
        if not charged or left != 0:
            return
        if billed_id in self._quota_notified:
            return
        self._quota_notified.add(billed_id)
        lang = owner_lang or self.lang_codes_by_utg.get(billed_id) \
            or self.lang_codes_by_utg.get(chat_id) or 'en'
        if billed_id != chat_id:
            text = self._channels_limit_text(billed_id, chat_id, lang)
        else:
            text = get_message("notificationsEnded", lang)
        try:
            # To the owner's bot chat, never to the channel itself: channel
            # buttons are ignored by the bot, and the owner is who can upgrade.
            outer_sender(billed_id, [{
                'type': 'text',
                'text': text,
                'reply_markup': [[{
                    'text': get_message("tariffs", lang),
                    'callback_data': {'tp': 'bs_trfs'},
                }]],
            }])
            self.logger.log("Limit notice sent to:", billed_id, "for:", chat_id)
        except Exception as e:
            self.logger.err("notificationsEnded:", billed_id, e)

    def _channels_limit_text(self, owner_id, exhausted_channel_id, lang):
        """Limit notice for a channel delivery: which channel, and all connected ones."""
        from db.sqliteAdapter import SQLighter
        channel_tg_ids = []
        db_users = SQLighter(db_path)
        try:
            rows = db_users.get_user_tg_channels(
                owner_id, 'ORDER BY ch.tg_id DESC', MAX_LISTED_CHANNELS + 1, 0)
            channel_tg_ids = [row['tg_id'] for row in rows]
        except Exception as e:
            self.logger.err("limit notice channels:", owner_id, e)
        finally:
            db_users.close()
        if exhausted_channel_id not in channel_tg_ids:
            channel_tg_ids.insert(0, exhausted_channel_id)

        def title_of(tg_id):
            return html.escape(str(get_channel_title(tg_id) or tg_id))

        lines = ["\u2022 " + title_of(tg_id) for tg_id in channel_tg_ids[:MAX_LISTED_CHANNELS]]
        if len(channel_tg_ids) > MAX_LISTED_CHANNELS:
            lines.append("\u2026")
        return get_message("notificationsEndedChannels", lang) % (
            title_of(exhausted_channel_id), "\n".join(lines))

    def _outbox_job_complete(self):
        if self.outbox_id is None:
            return True
        # User was told (too big / file gone): this row is finished work,
        # not a flood retry.
        if self.__too_big_notice or self.__record_gone:
            return True
        if (self.outbox_attempts or 0) >= outbox.MAX_ATTEMPTS:
            return True
        for chat_id in self.chats:
            if (
                    chat_id not in self.successfully_sent_to
                    and chat_id not in self.blocked_chats
            ):
                return False
        return True

    def __chat_is_silent(self, chat_id):
        if 'silent' not in self.chats[chat_id] \
                or self.chats[chat_id]['silent'] is False:
            return False
        else:
            return True

    # Переслать следующую команду бота, если это не канал (там отключены команды, ставится флаг dont_set_resend)
    def __set_resend_status(self, chat_id: int):
        if 'dont_set_resend' not in self.chats[chat_id] \
                or self.chats[chat_id]['dont_set_resend'] is False:
            try:
                storage.set_user_resend_flag(chat_id)
            except Exception as e:
                self.logger.err(e)

    def _load_text_formats(self):
        """Users choose how the text arrives (rich message or a separate quote); channels,
        silent chats and chats without a description keep the caption."""
        ids = [chat_id for chat_id in self.chats
               if not self.__chat_is_silent(chat_id) and self.__description_mode(chat_id) != 'none']
        if not ids:
            return
        try:
            stored = read_episode_formats(ids)
        except Exception as e:
            self.logger.warn("Episode formats unavailable, captions are used:", e)
            return
        for chat_id, (value, hint_sent) in stored.items():
            if chat_id not in self.chats:
                continue
            self.text_formats[chat_id] = user_format(value)
            if self.text_formats[chat_id] == RICH and not hint_sent:
                self._rich_hint_pending.add(chat_id)

    def _chat_format(self, chat_id) -> str:
        fmt = self.text_formats.get(chat_id, CAPTION)
        if fmt == RICH and not rich_message.available():
            return SEPARATE  # rich messages keep failing: still no cut text
        return fmt

    def _caption_mode(self, chat_id, via_agent=False) -> DescriptionModeOptions:
        """Header only when the description travels apart (a separate quote, or the agent's
        upload, which is a plain audio message), comes on a tap (brief) or is not wanted (meta)."""
        fmt = self._chat_format(chat_id)
        if fmt in (BRIEF, SEPARATE, META) or (fmt == RICH and via_agent):
            return 'none'
        return self.__description_mode(chat_id)

    def __description_mode(self, chat_id) -> DescriptionModeOptions:
        available_modes: list[DescriptionModeOptions] = ['default', 'short', 'none']
        if self.chats[chat_id].get('description_mode', None) in available_modes:
            return self.chats[chat_id]['description_mode']
        else:
            return 'default'

    def __make_update_status_message(self, chat_id, status):
        if self.outcome_messages[chat_id].get('message_id') is not None:
            # Limits
            if hasattr(self, 'sendProgressLast') and self.sendProgressLast is not None:
                self.sendProgressLastMutex.acquire()
                while datetime.timedelta(seconds=1) + self.sendProgressLast > datetime.datetime.now():
                    time.sleep(1)
                self.sendProgressLastMutex.release()
            self.sendProgressLast = datetime.datetime.now()

            message_editor(
                chat_id, {'type': 'text', 'text': status},
                self.outcome_messages[chat_id]['message_id'])

    def __make_update_status_message_excepted(self, chat_id, status):
        if status is None or status == '':
            return

        try:
            if self.__message_not_paused(chat_id):
                self.__make_update_status_message(chat_id, status)
        except Exception as e:
            timeout = get_timeout_from_error_bot(e)
            if timeout:
                self.__set_status_message_pause(chat_id, timeout)
                return

            # Progress edits a throwaway status message. If the user (or Telegram)
            # already dropped it, keep sending the audio and stop poking the ghost.
            if message_to_edit_not_found(e):
                self.outcome_messages[chat_id]['message_id'] = None
                return

            log_caught(self.logger, status, error=e)

    def __set_status_message_pause(self, chat_id, timeout):
        self.outcome_messages[chat_id]['errors']['pause']['timeout'] = timeout
        self.outcome_messages[chat_id]['errors']['pause']['createdAt'] = datetime.datetime.now()

    def __message_not_paused(self, chat_id):
        if self.outcome_messages[chat_id]['errors']['pause']['timeout'] is None \
                or self.outcome_messages[chat_id]['errors']['pause']['createdAt'] is None:
            return True

        can_be_sent_after = datetime.timedelta(
            seconds=self.outcome_messages[chat_id]['errors']['pause']['timeout']
        ) + self.outcome_messages[chat_id]['errors']['pause']['createdAt']

        if can_be_sent_after > datetime.datetime.now():
            return False

        self.outcome_messages[chat_id]['errors']['pause']['timeout'] = None
        self.outcome_messages[chat_id]['errors']['pause']['createdAt'] = None
        return True

    def __update_status_message(self, status, additional=None):
        if not self.withStatusMessage:
            return

        status_key = status
        once_statuses = ["compressing"]
        once_condition = status_key in once_statuses or (
            status_key == "uploading_to_telegram_servers" and additional is None)

        for chat_id in self.chats:
            if self.__chat_is_silent(chat_id):
                continue
            if additional is not None and not progress_due(chat_id):
                continue  # skipped, never queued: a queue would eat the minute the audio needs

            # status_key stays the lookup key: overwriting `status` in this loop
            # used to feed the first user's translated text into get_message_rtd
            # for everyone after them.
            text = self.statusTemplate + get_message_rtd(
                ["file_processing", status_key], self.lang_codes_by_utg[chat_id])
            if additional is not None:
                if 'percent' in additional:
                    text += f": {additional['percent']}%"

            try:
                if once_condition:
                    self.__make_update_status_message(chat_id, text)

                else:
                    write_thread = threading.Thread(
                        target=self.__make_update_status_message_excepted,
                        args=(chat_id, text,))
                    write_thread.start()
            except Exception as e:
                self.logger.warn(f"Can't set status {text} with error:")
                log_caught(self.logger, error=e)

    def __delete_status_messages(self):
        if not self.withStatusMessage:
            return

        for chat_id in self.chats:
            if self.__chat_is_silent(chat_id):
                continue

            try:
                if self.outcome_messages[chat_id].get('message_id', None) is not None:
                    message_deleter(chat_id, self.outcome_messages[chat_id]['message_id'])
            except Exception as e:
                log_caught(self.logger, error=e)

    def send_record(self):
        self.logger.log(f"Begin sending {self.link} to {','.join(map(str, self.chats.keys()))}")

        retryable = None
        self._touch_outbox()
        self._remember_for_summary()
        try:
            if storage.enclosure_host_is_cool(self.link):
                self.__record_gone = True
                self.logger.warn("enclosure host cooling, skip download")
            else:
                self._deliver()

        except outbox.OutboxRetryableError as e:
            retryable = e
        # All services error
        except Exception as e:
            self._note_send_exception(e)
            if self.outbox_id is not None and not self.__record_gone and not self.__too_big_notice:
                retryable = e

        self._sync_outbox_recipients()
        self._record_usage()
        self._track_deliveries()
        for chat_id in set(self.successfully_sent_to):
            if self._delivery_buttons.get(chat_id):
                from app.service.payment import delivery_offer
                delivery_offer.record(chat_id, 'offer')
        self._queue_auto_summaries()
        self._send_summary_hints()
        complete = self._outbox_job_complete()
        # Receipt only after Telegram ACK (or a terminal outcome: too big /
        # blocked chat). A 429 must not be done — leftover mp3 is ok.
        if complete:
            self._mark_outbox_done_after_send()

        # Удаляем файл и освобождаем место
        if self._file is not None:
            try:
                self._file.close()
            except Exception as e:
                self.logger.err(e, f"Can't delete file #{self._file.path}")

        self.__delete_status_messages()

        # Don't tell the user "unavailable" if the outbox will retry (429).
        will_retry = self.outbox_id is not None and not complete
        # Only chats that did not get the audio hear why. A circle job can
        # turn too big after part of its recipients already got the file.
        undelivered = list(self._remaining_chats())
        try:
            if self.__too_big_notice:
                self.__send_too_big_record(targets=undelivered)

            elif not will_retry:
                self.__send_record_unavailable(targets=undelivered)
        except Exception as e:
            self.logger.warn(e)

        # One line per job with the link: sender lines of parallel workers
        # interleave, this one says how this episode ended (/api/diag/errors?q=).
        self.logger.log("Exit sending %s: delivered %d/%d, %.1f MB, %s" % (
            self.link, len(set(self.successfully_sent_to)), len(self.chats), self.recordSizeMb,
            "retry: %s" % (retryable or "not delivered") if will_retry
            else self.__too_big_notice or ("unavailable" if undelivered else "done")), "\n\n\n")

        if will_retry:
            if retryable is not None:
                raise retryable
            raise RuntimeError("rec send failed")

        return self.successfully_sent_to

    def _record_usage(self):
        """The usage ledger (db/usage.py): who got the episode, what we downloaded.

        A retried job carries only the chats still waiting, so a chat is
        counted once. Never fails the send.
        """
        delivered = set(self.successfully_sent_to)
        if not delivered:
            return
        downloaded_mb = self.recordSizeMb if self._file is not None else 0.0
        try:
            usage.record_deliveries(delivered, self.usage_kind, self.link, downloaded_mb)
        except Exception as e:
            self.logger.warn("usage ledger:", e)

    def _track_deliveries(self):
        """episode_delivered in Amplitude for each user chat that got the audio
        (analytics_events). Never fails the send."""
        if not self.successfully_sent_to:
            return
        try:
            from app.service import analytics_events
            analytics_events.episode_delivered(set(self.successfully_sent_to), self.usage_kind, self.text_formats)
        except Exception as e:
            self.logger.warn("analytics deliveries:", e)

    def _note_audio_message(self, chat_id, sent):
        """The delivered audio's message id (a Bot API Message or the agent's dict), for an
        automatic summary to answer. Bookkeeping only: it never fails a delivery."""
        try:
            message_id = sent.get('message_id') if isinstance(sent, dict) else getattr(sent, 'message_id', None)
            if isinstance(message_id, int) and message_id > 0:
                self._audio_messages[chat_id] = message_id
        except Exception:
            pass

    def _queue_auto_summaries(self):
        """A new episode the circle delivered: its summary for the chats that turned
        them on (app/service/ai/auto.py). Never fails the send."""
        if self.usage_kind != 'circle' or self._summary_ref is None or not self.successfully_sent_to:
            return
        try:
            from app.service.ai import auto
            auto.queue(set(self.successfully_sent_to), self._summary_ref, self.podcast_info.get('duration_sec'),
                       self.lang_codes_by_utg, self._audio_messages)
        except Exception as e:
            self.logger.warn("auto summaries:", e)

    def _send_summary_hints(self):
        """Once per user, after an episode with the Summary button: what it does
        (app/service/ai/hint.py), a reply to the audio. Never fails the send."""
        if self._summary_ref is None or not self.successfully_sent_to:
            return
        try:
            chats = summary_hint.pending(set(self.successfully_sent_to) - self._hinted)
        except Exception as e:
            self.logger.warn("summary hint:", e)
            return
        for chat_id in chats:
            lang = self.lang_codes_by_utg.get(chat_id)
            text = get_message("summaryHint", lang)
            # a trial reads what paying adds (better models); '' when none is configured
            pitch = paid_models.pitch(chat_id, lang)
            structure = {'type': 'text', 'text': text + ('\n\n' + pitch if pitch else '')}
            if self._audio_messages.get(chat_id):
                structure['reply_to'] = self._audio_messages[chat_id]
            try:
                outer_sender(chat_id, [structure])
                summary_hint.mark(chat_id)
            except Exception as e:
                self.logger.warn(e, "Fail to send the summary hint")

    def _mark_outbox_done_after_send(self):
        if self.outbox_id is None:
            return
        try:
            outbox.mark_done(self.outbox_id, attempts=self.outbox_attempts)
        except Exception as e:
            self.logger.err("outbox mark_done after send:", e)

    def __get_annex(self):
        if self.recordSizeMb > limits.BOT_UPLOAD_MB:
            return "l"
        elif self.recordSizeMb > limits.URL_FETCH_MB:
            return "m"
        else:
            return "s"

    def __set_percent_step_dynamic(self):
        if self.recordSizeMb < 20:
            self.percent_step = 19
        elif self.recordSizeMb < 30:
            self.percent_step = 12
        elif self.recordSizeMb < 40:
            self.percent_step = 8
        elif self.recordSizeMb < 100:
            self.percent_step = 5
        else:
            self.percent_step = 2

    def __file_progress(self, mode, done, size: int | None):
        self._touch_outbox()
        if mode not in ["up", "down"]:
            return

        last_percent: list[int] = [0]
        text = ""

        if mode == "up":
            # Если запись маленькая, прогресс не нужен
            if self.compressed_file_size_mb is not None and self.compressed_file_size_mb < limits.URL_FETCH_MB \
                    or (self.compressed_file_size_mb is None and self.recordSizeMb < limits.URL_FETCH_MB):
                return

            text = "uploading_to_telegram_servers"
            last_percent = self.last_upload_percent
        elif mode == "down":
            text = "downloading"
            last_percent = self.last_download_percent

        if size is not None:
            current_progress = round(done / size * 100)
            if (current_progress > last_percent[0] + self.percent_step) \
                    and current_progress <= (100 - self.percent_step):
                last_percent[0] += self.percent_step  # using pointer
                self.__update_status_message(text, {'percent': current_progress})

            elif current_progress > (100 - self.percent_step):
                last_percent[0] = 100  # using pointer

    def __download_file_callback(self, downloaded, size):
        self.__file_progress("down", downloaded, size)

    def __upload_file_callback(self, uploaded, size):
        self.__file_progress("up", uploaded, size)

    def _deliver(self):
        """Same path for user clicks and circle.

        Small files: Telegram fetches the URL. Otherwise, and for chats it
        could not serve, we get the file once and upload it (delivery.upload_order).
        Podcasts added by an RSS link are never downloaded unless trusted
        (delivery.may_download): by URL, or a link and a too-big-for-RSS notice.
        """
        downloadable = may_download(bool(self.podcast_info.get('itunes_listed')), trust_rss_podcasts)
        # Unknown size (no Content-Length): a file we may not download still gets the URL try.
        by_url = fetch_by_url_first(self.recordSizeMb) or (self.recordSize is None and not downloadable)
        if by_url:
            delivered, _ = self.send_via_link()
            self.successfully_sent_to.extend(delivered)
            if not self._remaining_chats():
                return
        if not downloadable:
            if by_url:
                self.__record_gone = True
            else:
                self.__too_big_notice = "tooBigRecordRss"
            return
        if not upload_order(self.recordSizeMb):
            self.__too_big_notice = "tooBigRecord"
            return
        try:
            self._obtain_file()
        except DiskBusy as e:
            # Other downloads hold the space: give the lease back, come back later.
            self.logger.warn(e)
            raise outbox.OutboxRetryableError(e)
        except DiskTooSmall as e:
            self.logger.warn(e, self.link)
            self.__too_big_notice = "tooBigRecord"
            return
        self._upload_to_remaining()

    def _obtain_file(self):
        """A file_id Telegram already has for this URL, or the episode on our disk."""
        cached_file_id = telegram_cache.get_file_id(self.link, 'audio')
        if cached_file_id is not None:
            self._media.preview = False  # today's redirect says nothing about an old Telegram file
            self.cached_file_id = cached_file_id
            return
        name = "r%d_%d_%s.mp3" % (len(self.chats), time.time_ns() // 100, self.__get_annex())
        self._file = BudgetedDownload(
            disk_budget, os.path.join(self.work_dir, "records", name), expected_bytes=self.recordSize)
        self.__update_status_message("downloading")
        expected = self.recordSize
        complete = self._file.fetch(requester, self.link, progress=self.__download_file_callback)
        self._refresh_size_from_disk()
        if not complete or self.recordSize != expected:
            self._media.preview = False
        check_length = complete and 'media' in self.podcast_info and self.podcast_info.get('duration_sec')
        if self._audio_duration is None or check_length:
            seconds, measured = audio_timing(self._file.path)
            if self._audio_duration is None:
                self._audio_duration = seconds
            if complete:
                self._measured_seconds = measured

    def _refresh_size_from_disk(self):
        size = self._file.size_bytes() if self._file is not None else 0
        if size <= 0:
            return
        self.recordSize = size
        self.recordSizeMb = size / MB_NUMBER
        self.logger.log("File size on disk (mb): ", self.recordSizeMb)

    def _note_send_exception(self, error):
        log_caught(self.logger, error=error)
        if audio_source_gone(error):
            self.__record_gone = True
        self._note_host_fault(error)

    def _note_host_fault(self, error):
        """Count a timeout/DNS fault toward cooling its host, once per job.

        The error names the CDN that hung; self.link is often just a redirector
        shared with unrelated podcasts. A HEAD and a GET failing in the same
        job are one bad try: cooling waits for the host to fail another job.
        """
        if self._host_fault_noted or not enclosure_host_fault(error):
            return
        self._host_fault_noted = True
        storage.note_enclosure_host_fault(self.link, error=error)

    def _upload_to_remaining(self):
        """Upload the file (or reuse a file_id) to every chat not reached yet.

        HEAD Content-Length is often a lie: the order comes from the size on disk.
        """
        self._refresh_size_from_disk()
        order = upload_order(self.recordSizeMb)
        if not order:
            self.__too_big_notice = "tooBigRecord"
            return
        refused_as_too_large = False
        agent_delivered = False
        for upload in order:
            remaining = list(self._remaining_chats())
            if not remaining:
                return
            if upload is Upload.AGENT:
                delivered, refusal = self.send_via_agent(remaining)
                agent_delivered = bool(delivered)
            elif self.cached_file_id is not None or self.recordSizeMb <= limits.BOT_UPLOAD_MB:
                delivered, refusal = self.send(remaining)
            else:
                continue  # over the Bot API upload limit, and no file_id to reuse
            self.successfully_sent_to.extend(delivered)
            refused_as_too_large |= refusal is not None and request_entity_too_large(refusal)
        if not self._remaining_chats():
            return
        if refused_as_too_large:
            self.__too_big_notice = "tooBigRecord"
        elif self.recordSizeMb > limits.BOT_UPLOAD_MB and not agent_delivered \
                and self.cached_file_id is None:
            # Only the agent carries this file and Telegram never got it: the
            # agent failed (connection, event loop), the size fits. "Too big"
            # here was terminal, and a circle cursor has already moved: the
            # listener lost the episode for good. The outbox retries; after
            # MAX_ATTEMPTS the chats hear "unavailable". Our text, not the
            # agent's: a Telegram "connection refused" must not cool the CDN.
            raise outbox.OutboxRetryableError(AgentDeliveredNothing())
        else:
            self.__record_gone = True

    def send_via_link(self):
        """Telegram fetches self.link for each chat."""
        def send_one(chat_id, caption):
            self.send_audio(chat_id, self.link, caption)

        return self._send_each(list(self._remaining_chats()), send_one, "success_s ")

    def send(self, chat_ids):
        """Bot API: the first chat gets the upload, the rest its file_id."""
        self.__update_status_message("uploading_to_telegram_servers")

        def send_one(chat_id, caption):
            if self.cached_file_id is not None:
                self.send_audio(chat_id, self.cached_file_id, caption)
                return
            with open(self._file.path, 'rb') as audio:
                file_id = self.send_audio(chat_id, audio, caption)
            if file_id is not None:
                self._remember_file_id(file_id)

        return self._send_each(chat_ids, send_one, "success_m ")

    def send_via_agent(self, chat_ids):
        """Telethon upload per bitrate group; the first delivery yields a file_id for the rest."""
        delivered, refusal = [], None
        for bitrate, group in self.bitrates.items():
            targets = [chat_id for chat_id in group if chat_id in chat_ids]
            if not targets:
                continue
            uploaded = self._agent_upload(bitrate)

            def send_one(chat_id, caption, uploaded=uploaded):
                caption = caption.replace('*', '**')
                if self.cached_file_id is not None:
                    self.send_audio(chat_id, self.cached_file_id, caption)
                    return
                sent = bot_telethon.send_uploaded(self.thonbot, self._agent_message(chat_id, caption), uploaded)
                self._note_audio_message(chat_id, sent)
                self._log_media_ack(chat_id, caption)
                self._remember_agent_file_id(sent)
                if self._chat_format(chat_id) in (RICH, SEPARATE):
                    self._send_description_message(chat_id)

            group_delivered, refusal = self._send_each(targets, send_one, "success_l ", via_agent=True)
            delivered.extend(group_delivered)
            if refusal is not None:
                break
        return delivered, refusal

    def _agent_upload(self, bitrate):
        if bitrate is None and self.cached_file_id is not None:
            return self.cached_file_id
        path = self._file.path
        if bitrate is not None:
            # TODO: Compressing feature (need more servers)
            self.__update_status_message("compressing")
            path = compress_audio(path, bitrate)
            self.compressed_file_size_mb = os.path.getsize(path) / MB_NUMBER
            self.__prepare_status_template()
        self.__update_status_message("uploading_to_telegram_servers")
        try:
            return bot_telethon.upload(self.thonbot, path, callback=self.__upload_file_callback)
        finally:
            if path != self._file.path and os.path.exists(path):
                os.remove(path)  # the compressed copy, outside DiskBudget: it stayed on disk for good

    def _agent_message(self, chat_id, caption):
        message = {
            'title': telegram_html.plain_text(self.podcast_info['title']),
            'chat_id': chat_id,
            'file_id': 'fileid',
            'bot_name': botName,
            'duration_sec': self._audio_duration or 0,  # MTProto requires an integer
            'channel_name': telegram_html.plain_text(self.podcast_info['chName']),
            'message_text': caption,
            # the same buttons as a Bot API upload: Summary too
            'buttons': self.episode_buttons(self.lang_codes_by_utg[chat_id], chat_id),
        }
        return message

    def _remember_agent_file_id(self, sent):
        """MTProto document ids are not Bot API file_ids: forward the agent's
        message to the storage chat and take the file_id from the copy."""
        try:
            forwarded = self.bot.forward_message(
                chat_id=storageChatId, from_chat_id=sent['chat_id'], message_id=sent['message_id'])
        except Exception as e:
            self.logger.log("Could not obtain Bot API file_id for cache:", e)
            return
        if not forwarded:
            return
        try:
            self.bot.delete_message(storageChatId, forwarded.message_id)
        except Exception:
            pass
        media = forwarded.audio or forwarded.document
        if media is None:
            self.logger.log("forward returned unexpected media type, skipping cache")
            return
        self._remember_file_id(media.file_id)

    def _remember_file_id(self, file_id):
        self.cached_file_id = file_id
        telegram_cache.add_file_id(self.link, file_id, 'audio', episode_id=self._episode_id)

    def _send_each(self, chat_ids, send_one, success_tag, via_agent=False):
        """Per-chat loop shared by the URL, Bot API and agent sends.

        send_one(chat_id, caption) delivers or raises. A blocked chat is marked
        and skipped; a flood gets one retry (or gives the outbox lease back); a
        refusal of the file itself ends the loop, since every next chat would
        get the same answer. Returns (delivered chat ids, that refusal or None).
        """
        delivered = []
        for chat_id in chat_ids:
            # Each chat is progress: a long fanout (Telegram fetching the URL
            # per chat) must not read as a stuck worker (outbox.release_stalled).
            self._touch_outbox()
            caption = self.prepare_record_text(chat_id, mode=self._caption_mode(chat_id, via_agent))
            try:
                send_one(chat_id, caption)
            except outbox.OutboxRetryableError:
                raise
            except Exception as e:
                log_caught(self.logger, error=e)
                self.print_failure_message_stack(chat_id)
                if self.error_reactions(e, chat_id):
                    continue
                if file_refused(e):
                    return delivered, e
                if not self._retry_after_flood(e, send_one, chat_id, caption):
                    continue
            delivered.append(chat_id)
            self.logger.log(chat_id, success_tag, str(self.podcast_info['id']))
            self.__set_resend_status(chat_id)
        return delivered, None

    def _retry_after_flood(self, error, send_one, chat_id, caption):
        """One more try after a flood pause. With an outbox the lease goes back instead (raises)."""
        if not self._sleep_or_release_flood(error):
            return False
        try:
            send_one(chat_id, caption)
            return True
        except Exception as retry_error:
            log_caught(self.logger, error=retry_error)
            return False

    def send_audio(self, chat_id: int, audio: Union[Any, str], record_message_text: str) -> str | None:
        """
        Sends audio by id, file or link
        :raises Exception

        :param chat_id:
        :param audio:
        :param record_message_text:
        :return: File id or None
        """
        fmt = self._chat_format(chat_id)
        if fmt == RICH:
            try:
                file_id = self._send_rich_audio(chat_id, audio)
            except Exception as e:
                if user_unavailable_error(e) or file_refused(e) or get_timeout_from_error_bot(e):
                    raise
                rich_message.note_failure()
                self.logger.warn(e, "Fail to send rich message, sending the audio and the text apart")
                self._rewind(audio)
                fmt = SEPARATE
                record_message_text = self.prepare_record_text(chat_id, mode='none')
            else:
                rich_message.note_success()
                self._send_rich_hint(chat_id)
                return file_id

        # audio with caption
        message: Message
        try:
            message = self.bot.send_audio(
                chat_id=chat_id, audio=audio,
                duration=self._audio_duration,
                performer=telegram_html.plain_text(self.podcast_info['chName']),
                title=telegram_html.plain_text(self.podcast_info['title']),
                caption=record_message_text,
                parse_mode="HTML",
                reply_markup=self.get_next_ep_button(lang_code=self.lang_codes_by_utg[chat_id], chat_id=chat_id))

        # audio + message
        except Exception as e:  # telebot.apihelper.ApiTelegramException, ?
            # Not a caption problem: the caller skips, stops or waits out the flood.
            if user_unavailable_error(e) or file_refused(e) or get_timeout_from_error_bot(e):
                raise

            self.logger.warn(e, "Fail to send with caption")
            self._rewind(audio)
            message = self.bot.send_audio(
                chat_id=chat_id, audio=audio,
                duration=self._audio_duration,
                performer=telegram_html.plain_text(self.podcast_info['chName']),
                title=telegram_html.plain_text(self.podcast_info['title']))
            # Same markup would fail the same way: say it as plain text.
            as_plain_text = entities_parse_error(e)
            try:
                self.bot.send_message(
                    chat_id=chat_id,
                    text=(telegram_html.plain_text(record_message_text) if as_plain_text
                          else record_message_text),
                    parse_mode=None if as_plain_text else "HTML",
                    reply_markup=self.get_next_ep_button(
                        lang_code=self.lang_codes_by_utg[chat_id], chat_id=chat_id))
            except Exception as e:
                self.logger.err(e, "Fail to send caption, but success record")
                self.logger.log(record_message_text)
        else:
            self._log_media_ack(chat_id, record_message_text, message)

        self._note_audio_message(chat_id, message)
        if fmt == SEPARATE:
            self._send_description_message(chat_id)

        if message.audio is None:
            return None

        return message.audio.file_id

    @staticmethod
    def _rewind(audio):
        if hasattr(audio, 'seek'):
            try:
                audio.seek(0)
            except Exception:
                pass

    def _send_rich_audio(self, chat_id, audio) -> str | None:
        """The episode and its whole text as one rich message. Raises like send_audio."""
        chat = self.chats[chat_id]
        html_text = record_rich_html(
            self.lang_codes_by_utg[chat_id], self.podcast_info['channelLink'], self.podcast_info['chName'],
            self.podcast_info['title'], self.podcast_info['id'], self.podcast_info['pubDate'],
            self.podcast_info['descr'], self.podcast_info['service_name'], self.podcast_info['service_id'],
            show_updated_text=('show_updated_text' not in chat or chat['show_updated_text'] is True),
            bot_reference=('bot_reference' not in chat or chat['bot_reference'] is True),
            description_chars=rich_message.DESCRIPTION_CHARS, notice=self._media.notice(self._measured_seconds))
        file_id = rich_message.send_audio(
            self.bot, chat_id, audio, html_text,
            duration=self._audio_duration,
            performer=telegram_html.plain_text(self.podcast_info['chName']),
            title=telegram_html.plain_text(self.podcast_info['title']),
            reply_markup=self.get_next_ep_button(lang_code=self.lang_codes_by_utg[chat_id], chat_id=chat_id),
            on_message=lambda message_id: self._note_audio_message(chat_id, {'message_id': message_id}))
        self._log_media_ack(chat_id, html_text)
        return file_id

    def _log_media_ack(self, chat_id, markup, message=None):
        """Only after an ACK for the annotated send. Never log text, links or recipient identifiers."""
        try:
            notice = self._media.notice(self._measured_seconds)
            if not notice:
                return
            line = notice_line(notice, self.lang_codes_by_utg[chat_id])
            included = line in markup
            source = included and bool(notice.page)
            if message is not None:
                if getattr(message, 'caption', None) is not None:
                    included = included and telegram_html.plain_text(line) in message.caption
                if getattr(message, 'caption_entities', None) is not None:
                    source = source and any(getattr(e, 'url', None) == notice.page for e in message.caption_entities)
            seconds = getattr(getattr(message, 'audio', None), 'duration', None)
            self.logger.log("media_notice_ack kind=%s included=%d source=%d seconds=%s" % (
                notice.kind, included, source and included, seconds if isinstance(seconds, int) else 'unknown'))
        except Exception:
            pass  # Diagnostics must never turn a Telegram success into a retry.

    def _send_description_message(self, chat_id):
        """The description after the audio, as a collapsible quote replying to it (sent
        anyway if the audio's id is unknown or gone). The audio is already delivered: a
        failure here is only logged."""
        text = record_description_message(self.podcast_info['descr'])
        if not text:
            return
        reply_to = self._audio_messages.get(chat_id)
        try:
            # a link in the description must not turn into a preview card under the episode
            self.bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True,
                                  reply_to_message_id=reply_to, allow_sending_without_reply=True if reply_to else None)
        except Exception as e:
            bot_blocked_reaction(e, chat_id)
            self.logger.warn(e, "Fail to send the description after the audio")

    def _send_rich_hint(self, chat_id):
        """Once per user, after the first rich message: how to switch if it does not show."""
        if chat_id not in self._rich_hint_pending:
            return
        self._rich_hint_pending.discard(chat_id)
        self._hinted.add(chat_id)
        lang = self.lang_codes_by_utg[chat_id]
        try:
            outer_sender(chat_id, [{
                'type': 'text',
                'text': get_message("richHint", lang),
                'reply_markup': [[{
                    'text': get_message("richHintButton", lang),
                    'callback_data': {'tp': EPISODE_FORMAT_HINT_ACTION},
                }]],
            }])
        except Exception as e:
            self.logger.warn(e, "Fail to send the rich message hint")
            return
        try:
            remember_rich_hint(chat_id)
        except Exception as e:
            self.logger.warn(e, "Fail to remember the rich message hint")

    def __send_too_big_record(self, targets=None):
        if targets is None:
            targets = self.chats

        for chat_id in targets:
            if not self.__chat_is_silent(chat_id):
                try:
                    self.__too_big_record_sender(chat_id)
                except ApiException as e:
                    self.error_reactions(e, chat_id)

    def __too_big_record_sender(self, chat_id):
        lang_code = self.lang_codes_by_utg[chat_id]
        outcome_message_id = self.outcome_messages.get(chat_id, {}).get('message_id')

        message_text = self.prepare_record_text(
            chat_id, mode='short', on_error=True) + "\n\n" + get_message(
            self.__too_big_notice, lang_code) % telegram_html.href(self.link)

        # One link per line, like format_record_unavailable. The site line used
        # to check itunesLink, so RSS episodes never showed it.
        if self.podcast_info['itunesLink']:
            message_text += "\n" + get_message(
                "tooBigRecord2", lang_code) % telegram_html.href(self.podcast_info['itunesLink'])

        if self.podcast_info['channelLink']:
            message_text += "\n" + get_message(
                "tooBigRecord3", lang_code) % telegram_html.href(self.podcast_info['channelLink'])

        if outcome_message_id is not None:
            try:
                message_editor(
                    chat_id, {'type': 'text', 'text': message_text}, old_message_id=outcome_message_id)
            except Exception as e:
                render_messages(chat_id, [{'type': 'text', 'text': message_text}])
                logger.err(e)
            return

        else:
            logger.warn("outcome_message_id is None")
            render_messages(chat_id, [{'type': 'text', 'text': message_text}])

    def __send_record_unavailable(self, targets=None):
        if targets is None:
            targets = self.chats

        for chat_id in targets:
            if not self.__chat_is_silent(chat_id):
                try:
                    self.__record_unavailable(chat_id)
                except ApiException as e:
                    self.error_reactions(e, chat_id)

    def __record_unavailable(self, chat_id):
        lang_code = self.lang_codes_by_utg[chat_id]

        if str(type(self.link)) == "# <class 'str'>" or not isinstance(self.link, str):
            send_message_to_creator("lxml.etree._Element ERROR!!!!!!!!!\n\n" +
                str(chat_id) + str(self.podcast_info['title'])
                + str(lang_code) + str(self.podcast_info['channelLink']) + "\n\n" + str(self.link),
                level='error')

        error_text = (
                self.prepare_record_text(chat_id, mode='short', on_error=True) + "\n\n"
                + format_record_unavailable(
                    lang_code,
                    self.podcast_info.get('channelLink'),
                    self.link if isinstance(self.link, str) else None))

        try:
            if self.outcome_messages.get(chat_id, {}).get('message_id') is not None:
                self.__make_update_status_message(chat_id, error_text)
            else:
                outer_sender(chat_id, [{'type': 'text', 'text': error_text}])
        except Exception:
            outer_sender(chat_id, [{'type': 'text', 'text': error_text}])

        # One line per episode, not per chat: a dead link in a circle of 60
        # chats wrote the same warning 60 times.
        if not getattr(self, "_unavailable_logged", False):
            self._unavailable_logged = True
            self.logger.warn(
                "Unavailable for", len(self.chats), "chats:", str(self.link))

    def print_failure_message_stack(self, chat_id, attempt=1):

        self.logger.warn(f"Failure_{attempt}, chat_id: {chat_id}, reason_{self.__get_annex()}")
        self.logger.warn(
            "Podcast id: ", str(self.podcast_info['id']),
            "Link to record: ", str(self.link).encode('utf-8'),
            # "Record title: ", str(self.podcast_info['title']).encode('utf-8'),
        )
        # print(prepare_record_text(self.podcast_info, 'ru').encode('utf-8'), flush=True)

    def __prepare_status_template(self):
        self.statusTemplate = telegram_html.text(self.podcast_info['chName']) + "\n" + \
                              "<b>" + telegram_html.text(self.podcast_info['title']) + "</b>\n\n" + \
                              emojiCodes.get('floppyDisk') + " " + str(round(self.recordSizeMb, 2)) + " MiB" + \
                              ("\n" if self.compressed_file_size_mb is None
                               else f" -> {round(self.compressed_file_size_mb, 2)} MiB\n")

    def prepare_record_text(self, chat_id, mode: DescriptionModeOptions = 'default', on_error=False):

        lang_code = self.lang_codes_by_utg[chat_id]
        chat = self.chats[chat_id]

        return record_caption(
            lang_code, mode, self.podcast_info['channelLink'], self.podcast_info['chName'],
            self.podcast_info['title'], self.podcast_info['id'],
            self.podcast_info['pubDate'], self.podcast_info['descr'],
            self.podcast_info['service_name'], self.podcast_info['service_id'],
            on_error=on_error, notice=self._media.notice(self._measured_seconds),
            show_updated_text=('show_updated_text' not in chat or chat['show_updated_text'] is True),
            bot_reference=('bot_reference' not in chat or chat['bot_reference'] is True))

    def episode_buttons(self, lang_code='en', chat_id=None) -> list[list[tuple[str, str]]]:
        """Rows of (text, callback data) under the episode, for the Bot API and the agent alike:
        Next episode (clicks) with Subscribe beside it for a show the chat does not follow
        (app/service/podcast/episode_subscribe.py); Summary and Transcript side by side (user chats, AI on); Show notes
        (user chats in the brief or title-only format: the description is not in the message) with
        Share, an https link in place of the callback data (app/service/record/share.py), beside it."""
        rows = []
        if self.podcast_info['with_next_ep_button']:
            rows.append([(get_message("loadNextRecord", lang_code), self.get_button_data())])
        # channels have no one to answer: their readers are not the bot's users
        user_chat = str(chat_id).isdigit()
        if user_chat and self.usage_kind == 'rec' and self.podcast_info.get('requested'):
            follow = episode_subscribe.button(chat_id, self.podcast_info, lang_code)
            if follow:
                if not rows:
                    rows.append([])
                rows[0].append(follow)
        if self._summary_ref is not None and user_chat:
            rows.append([(get_message("summaryButton", lang_code), json.dumps(ai_summary.button_data(self._summary_ref))),
                         (get_message("transcriptButton", lang_code),
                          json.dumps(ai_summary.transcript_button_data(self._summary_ref)))])
        # the feed's text on a tap, under the summary, and the episode for a friend
        last = []
        if (self._episode_ref is not None and user_chat and self._chat_format(chat_id) in (BRIEF, META)
                and str(self.podcast_info.get('descr') or '').strip()):
            last.append((get_message("descriptionButton", lang_code),
                         json.dumps({'tp': DESCRIPTION_ACTION, 'r': self._episode_ref})))
        shared = share.share_url(self.podcast_info, lang_code) if user_chat else None
        if shared:
            last.append((get_message("shareEpisodeButton", lang_code), shared))
        if last:
            rows.append(last)
        if user_chat and self.usage_kind == 'rec' and self.podcast_info.get('requested'):
            if chat_id not in self._delivery_buttons:
                try:
                    from app.service.payment import delivery_offer
                    self._delivery_buttons[chat_id] = delivery_offer.button(chat_id, self.podcast_info, lang_code)
                except Exception as exc:
                    self.logger.warn('delivery offer', type(exc).__name__)
                    self._delivery_buttons[chat_id] = None
            if self._delivery_buttons[chat_id]:
                rows.append([self._delivery_buttons[chat_id]])
        return rows

    def get_next_ep_button(self, lang_code='en', chat_id=None):
        """The episode buttons as a Bot API keyboard, None without buttons."""
        rows = self.episode_buttons(lang_code, chat_id)
        if not rows:
            return None
        keyboard = InlineKeyboardMarkup()
        for row in rows:
            keyboard.row(*(InlineKeyboardButton(text=text, url=data) if data.startswith('https://')
                           else InlineKeyboardButton(text=text, callback_data=data) for text, data in row))
        return keyboard

    def _remember_for_summary(self):
        """The episode the buttons under the file name: Show notes (its description is kept)
        and, with AI summaries on, Summary. Never fails a send."""
        try:
            ref = usage.episode_ref(self.link)
            ai.remember_episode(ref, self.link, self.podcast_info.get('id'),
                                self.podcast_info.get('title'), self.podcast_info.get('chName'),
                                self.podcast_info.get('duration_sec') or 0, descr=self.podcast_info.get('descr'))
            self._episode_ref = ref
            if ai_summary.enabled():
                self._summary_ref = ref
        except Exception as e:
            self.logger.warn("ai episode:", e)
        try:
            info = self.podcast_info
            self._episode_id = episodes.remember(
                info.get('title'), info.get('chName'), self._button(next_record=False), channel_id=info.get('id'),
                seconds=info.get('duration_sec'), audio=self.link)
        except Exception as e:
            self.logger.warn("episode row:", e)

    def _button(self, next_record):
        """The callback that names this episode: sent again by it, or the next one after it."""
        dh = sha256(
            self.podcast_info['recordUniqId'].encode('utf-8')).hexdigest()[0:maxPodcastDateCallDataHexLen]
        return rec_callback_data_identifier(
            self.podcast_info['id'], self.podcast_info['service_id'], self.podcast_info['service_name'],
            dh, self.podcast_info['recNum'], next_record)

    def get_button_data(self):
        # no spaces: Telegram takes 64 bytes, and with them the 10th episode of a show opened by its Apple id took 65:
        # the file came without its caption and without a button (2026-12-24)
        return json.dumps(self._button(next_record=True), separators=(',', ':'))

    def error_reactions(self, error, error_chat_id):
        user_blocked = bot_blocked_reaction(error, error_chat_id)
        channel_blocked = bot_removed_from_channel_reaction(error, error_chat_id)

        if user_blocked or channel_blocked:
            self.blocked_chats.append(error_chat_id)

        return user_blocked or channel_blocked
