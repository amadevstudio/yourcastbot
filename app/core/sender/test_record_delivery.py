# -*- coding: utf-8 -*-
"""Episode delivery: what Sender does with a file of a given size.

Real Sender, fake network: Telegram, the agent, HTTP and the disk are
stand-ins. telebot/telethon/pydub/mutagen are replaced before import so the
check runs without prod secrets or those packages.

Run from the repo root: python app/core/sender/test_record_delivery.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import types
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

MB = 1024 * 1024


class _InertModule(types.ModuleType):
    """Unknown attributes are inert classes: import-time names resolve, nothing runs."""

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        value = type(name, (), {
            '__init__': lambda self, *a, **k: None,
            '__getattr__': lambda self, attr: (lambda *a, **k: None),
        })
        setattr(self, name, value)
        return value


def _install_fake(name):
    parts = name.split('.')
    for i in range(1, len(parts) + 1):
        module_name = '.'.join(parts[:i])
        module = sys.modules.get(module_name)
        if not isinstance(module, _InertModule):
            module = _InertModule(module_name)
            sys.modules[module_name] = module
        if i > 1:
            setattr(sys.modules['.'.join(parts[:i - 1])], parts[i - 1], module)


class ApiException(Exception):
    pass


class ApiTelegramException(ApiException):
    pass


# Network and media clients are always fakes here; plain libraries only when absent.
for _name in ('telebot.apihelper', 'telebot.types', 'telethon.sessions', 'telethon.tl.types',
              'pydub', 'mutagen'):
    _install_fake(_name)
sys.modules['telebot.apihelper'].ApiException = ApiException
sys.modules['telebot.apihelper'].ApiTelegramException = ApiTelegramException
_OPTIONAL = ('requests.adapters', 'urllib3.exceptions', 'urllib3.util.retry')
_absent = {name.split('.')[0] for name in _OPTIONAL if importlib.util.find_spec(name.split('.')[0]) is None}
for _name in _OPTIONAL:
    if _name.split('.')[0] in _absent:
        _install_fake(_name)

from app.core.sender import outbox as real_outbox  # noqa: E402
from app.core.sender import send_record_helper as srh  # noqa: E402
from lib.net.enclosure import host_from_error  # noqa: E402
from lib.telegram.general.errors import channel_gone_error, user_unavailable_error  # noqa: E402
from lib.system.disk_budget import DiskBudget, DiskBusy  # noqa: E402
from db import usage as real_usage  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _ns(**kw):
    return types.SimpleNamespace(**kw)


class FakeLogger:
    def __init__(self):
        self.lines = []

    def _add(self, level, *args):
        self.lines.append((level, " ".join(str(a) for a in args)))

    def log(self, *args):
        self._add('log', *args)

    def warn(self, *args):
        self._add('warn', *args)

    def err(self, *args, **kwargs):
        self._add('err', *args)

    def debug(self, *args):
        pass


class FakeBot:
    """Bot API. Telegram refuses the URL when url_error is set."""

    def __init__(self, url_error=None, flood_chat=None, refuse_chat=None,
                 blocked_chat=None, flood_once_chat=None):
        self.url_error = url_error
        self.flood_chat = flood_chat
        self.refuse_chat = refuse_chat
        self.blocked_chat = blocked_chat
        self.flood_once_chat = flood_once_chat
        self.durations = []
        self.audio = []  # (chat_id, 'url' | 'upload' | 'file_id')
        self.captions = {}  # chat_id -> caption of its audio
        self.messages = []  # (chat_id, text, parse_mode) of send_message
        self.previews_off = []  # disable_web_page_preview of each send_message
        self.replies = []  # reply_to_message_id of each send_message

    def send_audio(self, chat_id, audio, **kwargs):
        self.durations.append(kwargs.get('duration'))
        self.captions[chat_id] = kwargs.get('caption')
        if chat_id == self.blocked_chat:
            self.audio.append((chat_id, 'blocked'))
            raise ApiTelegramException("Forbidden: bot was blocked by the user")
        if chat_id == self.flood_once_chat:
            self.flood_once_chat = None
            self.audio.append((chat_id, 'flood'))
            raise ApiTelegramException("Too Many Requests: retry after 1")
        if isinstance(audio, str) and audio.startswith('http'):
            self.audio.append((chat_id, 'url'))
            if self.url_error:
                raise ApiTelegramException(self.url_error)
            return _ns(audio=_ns(file_id='URL_FID'), message_id=100 + chat_id)
        kind = 'upload' if hasattr(audio, 'read') else 'file_id'
        self.audio.append((chat_id, kind))
        if chat_id == self.flood_chat:
            raise ApiTelegramException("Too Many Requests: retry after 5")
        if chat_id == self.refuse_chat:
            raise ApiTelegramException("Bad Request: not enough rights to send audio")
        return _ns(audio=_ns(file_id='BOT_FID'), message_id=200 + chat_id)

    def send_message(self, *args, **kwargs):
        self.messages.append((kwargs.get('chat_id'), kwargs.get('text'), kwargs.get('parse_mode')))
        self.previews_off.append(kwargs.get('disable_web_page_preview'))
        self.replies.append(kwargs.get('reply_to_message_id'))

    def forward_message(self, chat_id, from_chat_id, message_id):
        return _ns(audio=_ns(file_id='AGENT_FID'), document=None, message_id=99)

    def delete_message(self, *args, **kwargs):
        pass


class FakeRich:
    """lib.telegram.rich_message: records what was sent as a rich message."""
    DESCRIPTION_CHARS = 20000

    def __init__(self, error=None, error_chat=None):
        self.error = error
        self.error_chat = error_chat
        self.url_error = None
        self.durations = []
        self.sent = []  # (chat_id, 'url' | 'upload' | 'file_id', html)
        self.failures = 0
        self.successes = 0

    def available(self):
        return True

    def note_success(self):
        self.successes += 1

    def note_failure(self):
        self.failures += 1

    def send_audio(self, bot, chat_id, audio, html, **kwargs):
        kind = ('url' if isinstance(audio, str) and audio.startswith('http')
                else 'upload' if hasattr(audio, 'read') else 'file_id')
        self.durations.append(kwargs.get('duration'))
        self.sent.append((chat_id, kind, html))
        if kind == 'url' and self.url_error:
            raise ApiTelegramException(self.url_error)
        if self.error and self.error_chat in (None, chat_id):
            raise ApiTelegramException(self.error)
        return 'RICH_FID'


class FakeAgent:
    def __init__(self, unreachable_chat=None, send_error=None, blocked_chat=None, gone_channel=None):
        self.uploads = 0
        self.durations = []
        self.sent_to = []
        self.captions = {}
        self.unreachable_chat = unreachable_chat
        self.send_error = send_error  # every send fails: the agent itself is down
        self.blocked_chat = blocked_chat
        self.gone_channel = gone_channel

    def upload(self, thonbot, fname, callback=None):
        self.uploads += 1
        return 'INPUT_FILE'

    def send_uploaded(self, thonbot, data, file):
        if self.send_error:
            raise ConnectionError(self.send_error)
        if data['chat_id'] == self.unreachable_chat:
            raise ValueError("Could not find the input entity for PeerUser")
        if data['chat_id'] == self.blocked_chat:
            raise type("UserIsBlockedError", (Exception,), {})(
                "User is blocked (caused by SendMediaRequest)")
        if data['chat_id'] == self.gone_channel:
            raise type("ChannelPrivateError", (Exception,), {})(
                "The channel specified is private and you lack permission to access it")
        self.durations.append(data['duration_sec'])
        self.sent_to.append(data['chat_id'])
        self.captions[data['chat_id']] = data['message_text']
        return {'message_id': 1, 'chat_id': data['chat_id']}


class FakeRequester:
    def __init__(self, size_bytes, download_error=None, size_known=True, head_error=None):
        self.size = size_bytes
        self.download_error = download_error
        self.head_error = head_error
        self.size_known = size_known
        self.downloads = 0

    def get_headers(self, link, **kwargs):
        if kwargs.get('on_resolved') and hasattr(self, 'resolved'):
            kwargs['on_resolved'](self.resolved)
        if self.head_error:
            raise RuntimeError(self.head_error)
        if not self.size_known:
            return {'Content-Type': 'audio/mpeg'}
        return {'Content-Type': 'audio/mpeg', 'Content-Length': str(self.size)}

    get_headers_with_pre_download = get_headers

    def download_chunked(self, url, destination, callback=None, **kwargs):
        self.downloads += 1
        if self.download_error:
            raise RuntimeError(self.download_error)
        with open(destination, 'wb') as f:
            f.truncate(self.size)  # sparse: the size without the bytes
        if callback is not None:
            callback(self.size, self.size)
        return getattr(self, 'complete', False)


class FakeOutbox:
    OutboxRetryableError = real_outbox.OutboxRetryableError
    MAX_ATTEMPTS = real_outbox.MAX_ATTEMPTS
    TOUCH_MIN_INTERVAL_SECONDS = 30

    def __init__(self):
        self.done = False
        self.touches = 0

    def touch(self, *args, **kwargs):
        self.touches += 1

    def mark_done(self, *args, **kwargs):
        self.done = True

    def update_rec_recipients(self, *args, **kwargs):
        return 1


class World:
    """Everything Sender talks to, recorded."""

    def __init__(self, size_mb, url_error=None, download_error=None,
                 disk_free_mb=10_000, reserved_mb=0, with_outbox=False, flood_chat=None,
                 agent_unreachable_chat=None, bot_refuse_chat=None,
                 blocked_chat=None, flood_once_chat=None, size_known=True, trust_rss=False,
                 head_error=None, agent_send_error=None, formats=None, rich_error=None,
                 rich_error_chat=None, agent_blocked_chat=None, agent_gone_channel=None):
        self.tmp = tempfile.mkdtemp(prefix="yourcast_delivery_")
        os.makedirs(os.path.join(self.tmp, "records"))
        self.bot = FakeBot(url_error, flood_chat, bot_refuse_chat, blocked_chat, flood_once_chat)
        self.rich = FakeRich(rich_error, rich_error_chat)
        self.stored_formats = formats or {}  # chat id -> (stored format, hint shown)
        self.hints_remembered = []
        self.blocked_marked = []
        self.slept = []
        self.agent = FakeAgent(agent_unreachable_chat, agent_send_error, agent_blocked_chat, agent_gone_channel)
        self.channels_gone = []
        self.requester = FakeRequester(int(size_mb * MB), download_error, size_known, head_error)
        self.budget = DiskBudget(self.tmp, min_free_bytes=0, disk_free=lambda: disk_free_mb * MB)
        if reserved_mb:
            self.budget.reserve(reserved_mb * MB)
        self.logger = FakeLogger()
        self.outbox = FakeOutbox() if with_outbox else real_outbox
        self.notices = []  # (chat_id, text) for too big / unavailable
        self.host_faults = []  # (link, error) counted toward cooling a host
        self.usage = []  # (chat ids, kind, MB downloaded) written to the usage ledger
        self.structures = []  # (chat_id, structure) of every text message
        self.hint_pending = set()  # chats app/service/ai/hint.py would send the Summary note to
        self.hints_marked = []
        self.remembered = []  # (args, kwargs) of ai.remember_episode

        def notice(chat_id, structures, *args, **kwargs):
            self.notices.append((chat_id, structures[0]['text']))
            self.structures.append((chat_id, structures[0]))
            return []

        patches = {
            'bot': self.bot, 'bot_telethon': self.agent, 'rich_message': self.rich,
            'read_episode_formats': lambda ids: {i: self.stored_formats[i] for i in ids
                                                 if i in self.stored_formats},
            'remember_rich_hint': self.hints_remembered.append, 'requester': self.requester,
            'disk_budget': self.budget, 'logger': self.logger, 'work_dir': self.tmp,
            'outbox': self.outbox, 'storageChatId': 42,
            'storage': _ns(enclosure_host_is_cool=lambda link: False,
                           note_enclosure_host_fault=self._host_fault,
                           set_user_resend_flag=lambda chat_id: None),
            'telegram_cache': _ns(get_file_id=lambda link, kind: None,
                                  add_file_id=lambda *a, **k: None),
            'space': _ns(memory_stat=lambda: b'', top=lambda: b'', storage_stat=lambda: b''),
            'outer_sender': notice, 'render_messages': notice,
            'message_editor': lambda *a, **k: None, 'message_deleter': lambda *a, **k: None,
            'trust_rss_podcasts': trust_rss,
            'bot_blocked_reaction': self._blocked_reaction,
            'bot_removed_from_channel_reaction': self._channel_gone_reaction,
            'time': _ns(sleep=self.slept.append, time=time.time, time_ns=time.time_ns, monotonic=time.monotonic),
            # the episode is remembered for its buttons: never in a real database here
            'ai': _ns(remember_episode=lambda *a, **k: self.remembered.append((a, k))),
            'summary_hint': _ns(pending=lambda chats: self.hint_pending & set(chats),
                                mark=self.hints_marked.append),
            'usage': _ns(record_deliveries=lambda chats, kind, link, mb: self.usage.append(
                (sorted(chats), kind, round(mb))), episode_ref=real_usage.episode_ref),
        }
        for name, value in patches.items():
            setattr(srh, name, value)

    def _host_fault(self, link, error=None, **kwargs):
        self.host_faults.append((link, error))

    def _blocked_reaction(self, error, chat_id):
        if user_unavailable_error(error):  # the real classifier, without the database
            self.blocked_marked.append(chat_id)
            return True
        return False

    def _channel_gone_reaction(self, error, chat_id):
        if channel_gone_error(error):  # the real classifier, without the database
            self.channels_gone.append(chat_id)
            return True
        return False

    def sender(self, chats=(1, 2, 3), itunes_listed=True, attempts=1, descr='Mix.', chat_params=None,
               link='https://itunes.radiorecord.ru/tmp_audio/ep.mp3'):
        podcast_info = {
            'id': 28, 'title': 'Record Club #1', 'descr': descr, 'itunesLink': '',
            'channelLink': 'https://radiorecord.ru', 'chName': 'Radio Record',
            'pubDate': '2026-09-13T00:00:00', 'duration_sec': 3600,
            'service_name': 'rss', 'service_id': 'https://radiorecord.ru/rss',
            'with_next_ep_button': False, 'recNum': 0, 'recordUniqId': 'rr-1',
        }
        if itunes_listed is not None:
            podcast_info['itunes_listed'] = itunes_listed
        return srh.Sender(
            None, link,
            {chat_id: dict((chat_params or {}).get(chat_id, {})) for chat_id in chats},
            {chat_id: 'en' for chat_id in chats},
            {chat_id: None for chat_id in chats},
            podcast_info, with_status_message=False, consume_notify=False,
            outbox_id=7 if isinstance(self.outbox, FakeOutbox) else None, outbox_attempts=attempts)

    def records_left(self):
        return [name for name in os.listdir(os.path.join(self.tmp, "records"))]


def _check_media_notice():
    link = 'https://www.ivoox.com/story_mf_123_feed_1.mp3'
    cdn = 'https://audio.ivoox.com/audio/1/preview-1234567890_story-ivoox123.mp3?secret=1'
    world = World(size_mb=2, formats={2: ('rich', True)})
    world.requester.resolved = cdn
    sent = world.sender(link=link, chats=(1, 2)).send_record()
    _assert(sorted(sent) == [1, 2] and 'Preview' in world.bot.captions[1]
            and 'Preview' in world.rich.sent[0][2] and 'secret' not in world.bot.captions[1]
            and world.requester.downloads == 0 and not world.bot.messages, 'preview in the same caption and rich header')
    acks = [text for _, text in world.logger.lines if 'media_notice_ack' in text]
    _assert(acks == ['media_notice_ack kind=sample included=1 source=0 seconds=unknown'] * 2,
            'only redacted diagnostics for ordinary and rich confirmations')

    with patch.object(srh, 'get_file_size_HTTP', return_value=2 * MB):
        world = World(size_mb=2)
        sender = world.sender(link=link, chats=(1,))
        sender._media.page, sender._media.sample = 'https://www.ivoox.com/story_rf_123_1.html', True
        ack = _ns(audio=_ns(file_id='FID', duration=145), message_id=1,
                  caption='Preview · Open episode', caption_entities=[_ns(url=sender._media.page)])
        with patch.object(world.bot, 'send_audio', return_value=ack):
            sender.send_record()
        _assert(('log', 'media_notice_ack kind=sample included=1 source=1 seconds=145') in world.logger.lines,
                'confirmed episode source and Telegram duration, no chat or source URL')
        world = World(size_mb=2)
        sender = world.sender(link=link, chats=(1,))
        sender._media.sample = True
        with patch.object(world.bot, 'send_audio', side_effect=[ApiTelegramException("bad caption"), ack]):
            sender.send_record()
        _assert(not any('media_notice_ack' in text for _, text in world.logger.lines),
                'a rejected caption followed by bare audio is not a notice ACK')

    for size in (2, 34):
        world = World(size_mb=size, formats={2: ('rich', True)},
                      url_error='Bad Request: failed to get HTTP URL content')
        world.rich.url_error = world.bot.url_error
        world.requester.resolved = cdn
        srh.telegram_cache.get_file_id = lambda *a: 'KNOWN_FID'
        world.sender(link=link, chats=(1, 2)).send_record()
        _assert('Preview' not in world.bot.captions[1] and world.rich.sent[-1][1] == 'file_id'
                and 'Preview' not in world.rich.sent[-1][2] and world.requester.downloads == 0,
                'an old file_id is not the inspected CDN file, even after a URL refusal')

    world = World(size_mb=2)
    ssl_error = srh.requesterModule.requests.exceptions.SSLError('no trust')
    headers = {'Content-Type': 'audio/mpeg', 'Content-Length': str(2 * MB)}
    with patch.object(world.requester, 'get_headers', side_effect=[ssl_error, headers]) as head:
        world.sender(link=link, chats=(1,)).send_record()
        _assert(head.call_args_list[0].kwargs['verify'] and not head.call_args_list[1].kwargs
                and world.bot.audio == [(1, 'url')] and 'Preview' not in world.bot.captions[1],
                'SSL error: preserve the old size route without assigning a preview label')

    for complete in (False, True):
        world = World(size_mb=34)
        world.requester.complete = complete
        sender = world.sender(chats=(1,))
        sender.podcast_info['media'] = {'sample': False}
        with patch.object(srh, 'audio_timing', return_value=(124, 124)):
            sender.send_record()
        _assert(('02:04' in world.bot.captions[1]) == complete and 'Preview' not in world.bot.captions[1]
                and world.bot.durations == [3600], 'only a complete local audio can show a neutral length mismatch')


def _check_ivoox_duration():
    # The feed can say 60 minutes while the public enclosure plays for only two.
    link = 'https://www.ivoox.com/story_mf_123456_feed_1.mp3'
    formats = {2: ('rich', True)}
    with patch('tools.audio_processing.mutagen.File') as probe:
        world = World(size_mb=2, formats=formats)
        sent = world.sender(link=link, chats=(1, 2), itunes_listed=False).send_record()
        _assert(sorted(sent) == [1, 2] and world.bot.durations == [None] and world.rich.durations == [None]
                and world.requester.downloads == 0, "iVoox by URL: neither player forces the feed duration")

        world = World(size_mb=34, formats=formats)
        srh.telegram_cache.get_file_id = lambda *a: 'KNOWN_FID'
        sent = world.sender(link=link, chats=(1, 2)).send_record()
        _assert(sorted(sent) == [1, 2] and world.bot.durations == [None] and world.rich.durations == [None]
                and world.requester.downloads == 0, "an older iVoox file_id needs no download or duration override")

        world = World(size_mb=34, formats=formats)
        world.sender(link='https://notivoox.com/ivoox.com/story.mp3', chats=(1, 2)).send_record()
        _assert(world.bot.durations == [3600] and world.rich.durations == [3600] and not probe.called,
                "other hosts still use the feed duration; no probing a URL, file_id or unrelated host")

    measured = _ns(info=_ns(length=126.8, sketchy=False))
    with patch('tools.audio_processing.mutagen.File', return_value=measured) as probe:
        world = World(size_mb=2, url_error="Bad Request: failed to get HTTP URL content", formats=formats)
        sent = world.sender(link=link).send_record()
        _assert(sorted(sent) == [1, 2, 3] and world.bot.durations == [None, 127, 127]
                and world.rich.durations == [127] and world.requester.downloads == 1 and probe.call_count == 1,
                "URL refusal: measure the downloaded file once for upload and reuse across chats")
    with patch('tools.audio_processing.mutagen.File', return_value=measured) as probe:
        world = World(size_mb=72)
        sent = world.sender(link=link).send_record()
        _assert(sorted(sent) == [1, 2, 3] and world.agent.durations == [127] and world.bot.durations == [127, 127]
                and probe.call_count == 1, "agent and file_id reuse the same measured iVoox duration")

    with patch('tools.audio_processing.mutagen.File', side_effect=ValueError('bad tag')):
        world = World(size_mb=72)
        sent = world.sender(link=link, chats=(1,)).send_record()
        _assert(sent == [1] and world.agent.durations == [0], "invalid metadata: the agent still gets an integer")
    for length, sketchy in ((-1, False), (float('nan'), False), (3600, True)):
        with patch('tools.audio_processing.mutagen.File', return_value=_ns(info=_ns(length=length, sketchy=sketchy))):
            world = World(size_mb=34)
            sent = world.sender(link=link, chats=(1,)).send_record()
            _assert(sent == [1] and world.bot.durations == [None], "unreliable duration omitted; delivery unaffected")


def _check_episode_text_formats():
    """Brief by default, one rich message or a separate quote on request, the caption for channels."""
    long_text = "Opening sentence. " + ("Body of the show notes. " * 150) + "THE END."
    assert len(long_text) > 3000
    hint = 'switch the format'

    # Brief (the default, a stored NULL): the header only, Summary and Show notes under the audio
    world = World(size_mb=12, formats={1: (None, False), 2: ('brief', True)})
    sender = world.sender(chats=(1, 2), descr=long_text)
    sender._summary_ref = 'ref1'  # AI on
    sent = sender.send_record()
    _assert(sorted(sent) == [1, 2] and world.rich.sent == [] and world.bot.messages == [],
            "brief: a plain audio, no rich message, no description after it")
    _assert('Record Club #1' in world.bot.captions[1] and 'Opening sentence' not in world.bot.captions[1],
            "brief: the caption is the header only")
    _assert([(a[0], k.get('descr')) for a, k in world.remembered] == [(sender._episode_ref, long_text)]
            and sender._episode_ref, "brief: the episode is remembered with its description, for the button")
    keyboard = sender.episode_buttons('en', chat_id=1)
    _assert(_actions(keyboard) == [['sum', 'trn'], ['desc', 'share']]
            and json.loads(keyboard[1][0][1])['r'] == sender._episode_ref,
            "brief: Summary and Transcript side by side, then Show notes naming the episode and Share beside it")
    _assert([t for _, t in world.notices if hint in t] == [] and world.hints_remembered == [],
            "brief: no rich note")
    _assert(sender.episode_buttons('en', chat_id=-1001) == [],
            "a channel gets neither button")
    world = World(size_mb=12, formats={1: (None, False)})
    quiet = world.sender(chats=(1,), descr='   ')
    quiet.send_record()
    _assert(_actions(quiet.episode_buttons('en', chat_id=1)) == [['share']],
            "brief: no Show notes for an episode without text (and no Summary with AI off)")
    world = World(size_mb=12, formats={1: ('rich', True)})
    rich = world.sender(chats=(1,), descr=long_text)
    rich.send_record()
    _assert('desc' not in sum(_actions(rich.episode_buttons('en', chat_id=1)), []),
            "rich (chosen): the text is in the message, no Show notes button")
    for fmt, notes in (('meta', True), ('separate', False), ('caption', False)):
        world = World(size_mb=12, formats={1: (fmt, True)})
        other = world.sender(chats=(1,), descr=long_text)
        other.send_record()
        _assert(('desc' in sum(_actions(other.episode_buttons('en', chat_id=1)), [])) == notes,
                "%s: Show notes %s" % (fmt, 'under the title-only audio' if notes else 'not: the text is sent'))
    clicked = World(size_mb=12, formats={1: (None, False)}).sender(chats=(1,), descr=long_text)
    clicked.podcast_info['with_next_ep_button'] = True
    clicked.send_record()
    clicked._summary_ref = 'ref1'
    _assert(_actions(clicked.episode_buttons('en', chat_id=1)) == [['nrec'], ['sum', 'trn'], ['desc', 'share']],
            "a click: Next episode on a row of its own, above them")
    # a show nobody follows is named by Apple's id: with spaces the 10th episode took 65 bytes, and Telegram
    # refused the caption with every button (2026-12-24)
    clicked.podcast_info.update({'id': None, 'service_id': '1234567890', 'service_name': 'itunes', 'recNum': 12345})
    data = clicked.episode_buttons('en', chat_id=1)[0][0][1]
    _assert(len(data.encode()) <= 64 and json.loads(data)['iid'] == '1234567890' and json.loads(data)['dh_n'].endswith('_12345'),
            "Next fits Telegram's 64 bytes for any show and episode")

    # Chat 1: default (rich), first time. Chat 2: rich, hint shown before. Chat 3: not a
    # user row (a channel), the caption as before.
    world = World(size_mb=12, formats={1: ('rich', False), 2: ('rich', True)})
    sent = world.sender(descr=long_text, chat_params={3: {'description_mode': 'none'}}).send_record()
    _assert(sorted(sent) == [1, 2, 3], "rich: everyone is delivered")
    _assert([(c, k) for c, k, _ in world.rich.sent] == [(1, 'url'), (2, 'url')],
            "rich: users get a rich message, Telegram fetches the URL")
    _assert([c for c, _ in world.bot.audio] == [3], "rich: a chat without a user row keeps the audio caption")
    _assert(all('THE END.' in html and 'Opening sentence.' in html for _, _, html in world.rich.sent),
            "rich: the whole description, not cut")
    _assert('Record Club #1' in world.rich.sent[0][2] and 'href="https://radiorecord.ru"' in world.rich.sent[0][2],
            "rich: header with the show link and the title")
    _assert([c for c, t in world.notices if hint in t] == [1] and world.hints_remembered == [1],
            "rich: the how-to-switch note goes once, to the user who never saw it")
    _assert(world.bot.messages == [], "rich: no separate description message")

    # Same user again: remembered, no second note
    world = World(size_mb=12, formats={1: ('rich', True)})
    world.sender(chats=(1,)).send_record()
    _assert([t for _, t in world.notices if hint in t] == [] and world.hints_remembered == [],
            "rich: no note once it was shown")

    # Separate: the audio with the header, the whole description in a collapsible quote
    world = World(size_mb=12, formats={1: ('separate', True)})
    sent = world.sender(chats=(1,), descr=long_text).send_record()
    _assert(sent == [1] and world.rich.sent == [], "separate: no rich message")
    _assert('Record Club #1' in world.bot.captions[1] and 'Opening sentence' not in world.bot.captions[1],
            "separate: caption is the header only")
    chat_id, text, parse_mode = world.bot.messages[0]
    _assert(chat_id == 1 and parse_mode == 'HTML' and text.startswith('<blockquote expandable>')
            and text.endswith('</blockquote>') and 'Opening sentence.' in text and len(text) < 4096,
            "separate: collapsible quote that fits one message")
    _assert(world.bot.previews_off == [True], "separate: a link in the description makes no preview card")
    _assert(world.bot.replies == [101], "separate: the quote replies to the audio")
    _assert(world.hints_remembered == [], "separate: no rich note")

    # Caption: the old way, cut. Meta: the header only. Neither is a rich message or a quote.
    world = World(size_mb=12, formats={1: ('caption', True), 2: ('meta', True)})
    sent = world.sender(chats=(1, 2), descr=long_text).send_record()
    _assert(sorted(sent) == [1, 2] and world.rich.sent == [] and world.bot.messages == [],
            "caption and meta: plain audio, no rich message, no quote")
    _assert('Opening sentence.' in world.bot.captions[1] and 'THE END.' not in world.bot.captions[1],
            "caption: the old cut description")
    _assert('Record Club #1' in world.bot.captions[2] and 'Opening sentence' not in world.bot.captions[2],
            "meta: the header only")
    _assert([t for _, t in world.notices if hint in t] == [] and world.hints_remembered == [],
            "caption and meta: no rich note")

    # Over 50 MB the agent's caption follows the same choice: meta gets no description after it
    world = World(size_mb=389, formats={1: ('meta', True), 2: ('caption', True)})
    world.sender(chats=(1, 2), descr=long_text).send_record()
    _assert('Opening sentence' not in world.agent.captions[1] and world.bot.messages == [],
            "agent, meta: header only, nothing after")

    # A rich message that fails for a reason of its own: audio and quote, the text is not lost
    world = World(size_mb=12, formats={1: ('rich', False)}, rich_error="Bad Request: rich messages are not supported")
    sent = world.sender(chats=(1,), descr=long_text).send_record()
    _assert(sent == [1] and [c for c, _ in world.bot.audio] == [1], "rich refused: the audio is delivered anyway")
    _assert(len(world.bot.messages) == 1 and 'Opening sentence.' in world.bot.messages[0][1],
            "rich refused: the description follows as a quote")
    _assert(world.rich.failures == 1 and world.rich.successes == 0, "rich refused: counted for the pause")
    _assert([t for _, t in world.notices if hint in t] == [], "rich refused: no 'how to switch' note")

    # A blocked user is not a failure of rich messages
    world = World(size_mb=12, formats={1: ('rich', True), 2: ('rich', True)},
                  rich_error="Forbidden: bot was blocked by the user", rich_error_chat=1)
    sent = world.sender(chats=(1, 2)).send_record()
    _assert(sent == [2], "blocked on rich: the other chat is delivered")
    _assert(world.rich.failures == 0 and world.blocked_marked == [1] and world.bot.audio == [],
            "blocked on rich: marked, no fallback send, not counted against rich messages")

    # Over 50 MB the agent uploads a plain audio: header, then the description apart;
    # the chats that reuse the file_id get the rich message
    world = World(size_mb=389, formats={1: ('rich', True), 2: ('rich', True)})
    sent = world.sender(chats=(1, 2), descr=long_text).send_record()
    _assert(sorted(sent) == [1, 2] and world.agent.sent_to == [1], "agent: first chat by the agent")
    _assert('Opening sentence' not in world.agent.captions[1], "agent: caption is the header only")
    _assert([m[0] for m in world.bot.messages] == [1] and 'THE END.' in world.bot.messages[0][1],
            "agent: the whole description follows as a quote")
    _assert(world.bot.replies == [1], "agent: the quote replies to the uploaded audio")
    _assert([(c, k) for c, k, _ in world.rich.sent] == [(2, 'file_id')],
            "agent: the next chat reuses the file_id in a rich message")

    # Rich upload from disk (Telegram refused the URL)
    world = World(size_mb=12, formats={1: ('rich', True), 2: ('rich', True)})
    world.rich.url_error = "Bad Request: failed to get HTTP URL content"
    sent = world.sender(chats=(1, 2)).send_record()
    _assert(sorted(sent) == [1, 2] and world.requester.downloads == 1,
            "rich, URL refused by Telegram: downloaded once")
    _assert([(c, k) for c, k, _ in world.rich.sent] == [(1, 'url'), (1, 'upload'), (2, 'file_id')]
            and world.bot.audio == [],
            "rich: a refused URL is a refused file (upload, then file_id), never the old caption")


def _actions(rows):
    """The action of each button, row by row."""
    return [['share' if data.startswith('https://t.me/share/url?') else json.loads(data)['tp'] for _, data in row]
            for row in rows]


def _check_summary_button():
    """With AI summaries on: the episode is remembered, user chats get Summary and Transcript,
    channels do not."""
    class Keyboard:
        def __init__(self):
            self.rows = []

        def row(self, *buttons):
            self.rows.append(list(buttons))

    remembered = []
    saved = (srh.InlineKeyboardMarkup, srh.InlineKeyboardButton, srh.ai_summary, srh.ai)
    srh.InlineKeyboardMarkup = Keyboard
    srh.InlineKeyboardButton = lambda text, callback_data=None, url=None: (
        text, json.loads(callback_data) if url is None else 'share')
    srh.ai_summary = _ns(enabled=lambda: True, button_data=saved[2].button_data,
                         transcript_button_data=saved[2].transcript_button_data)
    try:
        sender = World(size_mb=12).sender()
        srh.ai = _ns(remember_episode=lambda *a, **k: remembered.append(a))  # after World(), which sets its own
        _assert(_actions(sender.episode_buttons('en', chat_id=1)) == [['share']], "AI off until the episode is remembered")
        sender._remember_for_summary()
        _assert(len(remembered) == 1 and remembered[0][1] == sender.link, "the episode is remembered by its link")
        _assert(remembered[0][5] == 3600, "with its length from the feed: the summary quota is hours of audio")
        ref = remembered[0][0]
        keyboard = sender.get_next_ep_button('en', chat_id=1)
        _assert([[data for _, data in row] for row in keyboard.rows]
                == [[{'tp': 'sum', 'r': ref}, {'tp': 'trn', 'r': ref}], ['share']],
                "a user chat gets Summary and Transcript in one row, with the episode's ref, and Share as a link")
        _assert(sender.get_next_ep_button('en', chat_id=-1001) is None, "a channel gets no Summary button")
        agent_buttons = sender._agent_message(1, 'caption')['buttons']
        _assert(_actions(agent_buttons) == [['sum', 'trn'], ['share']]
                and [json.loads(data)['r'] for _, data in agent_buttons[0]] == [ref, ref],
                "an agent upload (over 50 MB) gets the same row")
        import agent.bot_telethon as agent_module  # the module itself: World fakes srh.bot_telethon
        real_button, agent_module.Button = agent_module.Button, _ns(
            inline=lambda text, data: data, url=lambda text, data: ('url', data))
        try:
            agent_keyboard = agent_module.episode_keyboard({'buttons': agent_buttons})
        finally:
            agent_module.Button = real_button
        _assert(agent_keyboard == [[data for _, data in agent_buttons[0]], [('url', agent_buttons[1][0][1])]],
                "the agent keeps the rows: two buttons side by side, Share as a link")
        srh.ai_summary = _ns(enabled=lambda: False, button_data=saved[2].button_data)
        off_world = World(size_mb=12)
        off = off_world.sender()
        off._remember_for_summary()
        _assert(_actions(off.episode_buttons('en', chat_id=1)) == [['share']] and off._summary_ref is None,
                "AI off: no Summary button")
        _assert(len(off_world.remembered) == 1 and off._episode_ref,
                "but the episode is still remembered (Show notes needs its text)")
    finally:
        srh.InlineKeyboardMarkup, srh.InlineKeyboardButton, srh.ai_summary, srh.ai = saved
    _check_auto_summaries()
    _check_summary_hints()


def _check_auto_summaries():
    """A new episode from the circle queues summaries for the chats that asked, answering their audio."""
    from app.service.ai import auto
    queued = []
    saved = auto.queue
    auto.queue = lambda chats, ref, seconds, langs, messages: queued.append((sorted(chats), ref, seconds, dict(messages)))
    try:
        world = World(size_mb=12, formats={1: ('caption', True), 2: ('caption', True)})
        sender = world.sender(chats=(1, 2))
        sender.usage_kind, sender._summary_ref = 'circle', 'ref1'
        _assert(sorted(sender.send_record()) == [1, 2], "the circle delivers as before")
        _assert(queued == [([1, 2], 'ref1', 3600, {1: 101, 2: 102})],
                "then the summaries: the delivered chats, the episode, its length, each chat's audio message")
        del queued[:]
        click = World(size_mb=12).sender(chats=(1,))
        click._summary_ref = 'ref1'
        click.send_record()
        _assert(queued == [], "a click is not a new episode: nothing queued")

        def broken(*args):
            raise RuntimeError('database is locked')
        auto.queue = broken
        world = World(size_mb=12, formats={1: ('caption', True)})
        sender = world.sender(chats=(1,))
        sender.usage_kind, sender._summary_ref = 'circle', 'ref1'
        _assert(sender.send_record() == [1], "a failing summary queue never fails the delivery")
    finally:
        auto.queue = saved


def _check_summary_hints():
    """Once per user, after an episode with the Summary button: a note, a reply to the audio;
    never with the rich message note, never failing the delivery."""
    summary_hint = srh.get_message("summaryHint", 'en')
    world = World(size_mb=12, formats={1: ('caption', True), 2: ('caption', True)})
    world.hint_pending = {1}
    sender = world.sender(chats=(1, 2))
    sender._summary_ref = 'ref1'
    _assert(sorted(sender.send_record()) == [1, 2], "delivered as before")
    _assert(world.structures == [(1, {'type': 'text', 'text': summary_hint, 'reply_to': 101})],
            "the note goes to the chat that never asked, as a reply to its audio")
    _assert(world.hints_marked == [1], "and is remembered: once per user")

    world = World(size_mb=12, formats={1: ('caption', True)})
    world.hint_pending = {1}
    world.sender(chats=(1,)).send_record()
    _assert(world.structures == [], "no Summary button on the episode (AI off): no note")

    world = World(size_mb=12, formats={1: ('rich', False), 2: ('caption', True)})
    world.hint_pending = {1, 2}
    sender = world.sender(chats=(1, 2))
    sender._summary_ref = 'ref1'
    sender.send_record()
    _assert([chat_id for chat_id, s in world.structures if s.get('text') == summary_hint] == [2],
            "the chat that got the rich message note waits for the next episode")

    world = World(size_mb=12, formats={1: ('caption', True)})
    world.hint_pending = {1}

    def broken(chats):
        raise RuntimeError('database is locked')
    srh.summary_hint = _ns(pending=broken, mark=world.hints_marked.append)
    sender = world.sender(chats=(1,))
    sender._summary_ref = 'ref1'
    _assert(sender.send_record() == [1] and world.structures == [], "a failing note never fails the delivery")


def main():
    # Huberman, 14.09: iTunes-listed, fetched by rss_link (service_name 'rss'
    # since 9e97b92). 389 MB from circle used to be "too big" without a try.
    world = World(size_mb=389)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [1, 2, 3], "389 MB iTunes-listed episode reaches every recipient")
    _assert(('url' not in {kind for _, kind in world.bot.audio}), "over 20 MB: no URL attempt")
    _assert(world.requester.downloads == 1 and world.agent.uploads == 1, "downloaded once, uploaded once")
    _assert(world.agent.sent_to == [1], "agent sends to the first chat only")
    _assert([kind for _, kind in world.bot.audio] == ['file_id', 'file_id'], "the rest reuse the file_id")
    _assert(world.notices == [], "no too-big or unavailable notice")
    _assert(world.records_left() == [] and world.budget._live == [], "file deleted, disk released")
    _assert(world.usage == [([1, 2, 3], 'rec', 389)], "usage ledger: every chat, the download shared")

    # Circle fan-out: the agent cannot reach the first chat; its file_id still can.
    world = World(size_mb=389, agent_unreachable_chat=1)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [1, 2, 3], "chat the agent missed gets the file_id via Bot API")
    _assert(world.agent.uploads == 1 and world.notices == [], "still one upload, no notice")

    # One recipient cannot take it at all: only that chat hears about it.
    world = World(size_mb=389, agent_unreachable_chat=1, bot_refuse_chat=1)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [2, 3], "the others are delivered")
    _assert([chat_id for chat_id, _ in world.notices] == [1], "notice goes only to the undelivered chat")
    _assert(world.usage == [([2, 3], 'rec', 389)], "usage ledger: only the chats that got it")

    # Radio Record, 11.09: 12 MB, Telegram cannot fetch the host, our server can.
    world = World(size_mb=12, url_error="Bad Request: failed to get HTTP URL content")
    sent = world.sender().send_record()
    _assert(sorted(sent) == [1, 2, 3], "URL refused by Telegram: delivered via download")
    kinds = [kind for _, kind in world.bot.audio]
    _assert(kinds.count('url') == 1, "one URL refusal stops URL attempts for everyone")
    _assert(kinds[1:] == ['upload', 'file_id', 'file_id'], "Bot API upload once, then file_id")
    _assert(world.agent.uploads == 0, "under 50 MB stays on the Bot API")
    _assert(world.notices == [], "no unavailable notice after a successful download")

    # Same, but chat 3 hits a 429 after the download: that is a retry, not a dead file.
    world = World(size_mb=12, url_error="Bad Request: failed to get HTTP URL content",
                  with_outbox=True, flood_chat=3)
    try:
        world.sender().send_record()
        raise AssertionError("429 after a URL refusal must go back to the outbox")
    except real_outbox.OutboxRetryableError:
        _assert(True, "429 after a URL refusal: job goes back to the outbox")
    _assert(not world.outbox.done and world.notices == [],
            "429 after a URL refusal: not done, nobody told 'unavailable'")

    # Same per-chat rules on every transport: blocked is marked once, a 429 retries once.
    world = World(size_mb=12, blocked_chat=2, flood_once_chat=3)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [1, 3], "blocked chat skipped, flooded chat retried and delivered")
    _assert(world.blocked_marked == [2] and [k for c, k in world.bot.audio if c == 2] == ['blocked'],
            "blocked chat marked, not retried, no download for it")
    _assert(world.slept == [2] and world.requester.downloads == 0, "429 slept retry-after, then URL again")
    _assert(world.notices == [], "no notice to a blocked chat")

    world = World(size_mb=12)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [1, 2, 3] and world.requester.downloads == 0,
            "small file Telegram can fetch: URL only, nothing downloaded")
    _assert(world.usage == [([1, 2, 3], 'rec', 0)], "usage ledger: fetched by URL, 0 MB of ours")

    world = World(size_mb=2100)
    sent = world.sender().send_record()
    _assert(sent == [] and world.requester.downloads == 0, "over 2 GB: not downloaded")
    _assert(len(world.notices) == 3 and all('too big' in text for _, text in world.notices),
            "over 2 GB: too-big notice with links")

    # Huberman, 05.10: 389 MB, the agent cannot reach Telegram for anyone. The
    # size fits the agent: this is a failed try, not "too big". It used to be a
    # terminal too-big notice, and a circle cursor had already moved past it.
    agent_down = "Connection to Telegram failed 5 time(s); connection refused"
    world = World(size_mb=389, with_outbox=True, agent_send_error=agent_down)
    try:
        world.sender().send_record()
        raise AssertionError("agent down must hand the job back to the outbox")
    except real_outbox.OutboxRetryableError as e:
        _assert(isinstance(e.cause, srh.AgentDeliveredNothing), "agent down: job goes back to the outbox")
        _assert(not real_outbox._is_terminal_rec_error(e),
                "agent down: retried, not failed as a dead enclosure")
    _assert(world.notices == [] and not world.outbox.done, "agent down: no notice, not done")
    _assert(world.host_faults == [], "agent down: Telegram's error does not cool the CDN")
    _assert(world.records_left() == [] and world.budget._live == [], "agent down: file and disk released")

    world = World(size_mb=389, with_outbox=True, agent_send_error=agent_down)
    sent = world.sender(attempts=real_outbox.MAX_ATTEMPTS).send_record()
    _assert(sent == [] and world.outbox.done, "agent down, last attempt: done")
    _assert(len(world.notices) == 3 and all('too big' not in t and 'unava' in t.lower()
                                            for _, t in world.notices),
            "agent down, last attempt: unavailable, never too big")

    # 28.10: a 93 MB click, its only chat blocked the bot. The agent's Telethon
    # error went unrecognized: "delivered to no chat", 8 downloads and uploads.
    world = World(size_mb=93, with_outbox=True, agent_blocked_chat=1)
    sent = world.sender(chats=(1,)).send_record()
    _assert(sent == [] and world.blocked_marked == [1], "agent, blocked chat: marked, no retry")
    _assert(world.agent.uploads == 1 and world.requester.downloads == 1 and world.notices == [],
            "agent, blocked chat: one download, one upload, no notice")
    _assert(not any(level == 'err' and 'blocked' in text.lower() for level, text in world.logger.lines),
            "agent, blocked chat: WARN, not ERR")

    world = World(size_mb=93, with_outbox=True, agent_gone_channel=-1001)
    sent = world.sender(chats=(-1001,)).send_record()
    _assert(sent == [] and world.channels_gone == [-1001] and world.agent.uploads == 1,
            "agent, channel the bot left: marked, one upload, no retry")

    world = World(size_mb=389, agent_blocked_chat=1)
    sent = world.sender().send_record()
    _assert(sorted(sent) == [2, 3] and world.blocked_marked == [1] and world.agent.uploads == 1,
            "agent, first chat blocked: the others get the file, one upload")

    world = World(size_mb=389, agent_send_error="Error code: 413. Description: Request Entity Too Large")
    sent = world.sender().send_record()
    _assert(sent == [] and len(world.notices) == 3 and all('too big' in t for _, t in world.notices),
            "Telegram refused the upload as too large: too-big notice")

    world = World(size_mb=389, disk_free_mb=300)
    sent = world.sender().send_record()
    _assert(sent == [] and world.requester.downloads == 0, "cannot fit even alone: nothing written")
    _assert(len(world.notices) == 3 and all('too big' in text for _, text in world.notices),
            "cannot fit even alone: too-big notice")

    world = World(size_mb=389, disk_free_mb=1000, reserved_mb=900, with_outbox=True)
    try:
        world.sender().send_record()
        raise AssertionError("disk busy must hand the job back to the outbox")
    except real_outbox.OutboxRetryableError as e:
        _assert(isinstance(e.cause, DiskBusy), "disk busy: job goes back to the outbox")
        _assert(real_outbox.flood_wait_seconds(e) == e.cause.retry_after_seconds,
                "disk busy: outbox waits retry_after_seconds")
    _assert(world.requester.downloads == 0 and world.notices == [], "disk busy: no download, no notice")
    _assert(not world.outbox.done, "disk busy: job is not marked done")
    _assert(len(world.budget._live) == 1, "disk busy: only the other download's reservation remains")

    world = World(size_mb=389, download_error="404 Client Error: Not Found for url", with_outbox=True)
    sent = world.sender().send_record()
    _assert(sent == [] and world.outbox.done, "dead file: terminal, no retry")
    _assert(len(world.notices) == 3 and all('unavailable' in text.lower() or 'unavaliable' in text.lower()
                                            for _, text in world.notices),
            "dead file: unavailable notice")
    warned = [text for level, text in world.logger.lines if level == 'warn' and 'Unavailable' in text]
    _assert(len(warned) == 1 and '3 chats' in warned[0],
            "dead file: one warning for the episode, not one per chat")
    _assert(world.records_left() == [] and world.budget._live == [], "dead file: partial file and reservation cleaned")

    # A hung download cools a host for 30 minutes, so it must be the host that
    # hung: the link itself is often a redirector (podtrac, pdst.fm) carrying
    # unrelated podcasts. urllib3 names the real one in the message.
    hung_cdn = ("HTTPSConnectionPool(host='nbcnews.simplecastaudio.com', port=443): "
                "Max retries exceeded with url: /audio/ep.mp3 "
                "(Caused by ReadTimeoutError(Read timed out. (read timeout=15)))")
    world = World(size_mb=389, download_error=hung_cdn)
    world.sender().send_record()
    _assert([host_from_error(error) for _, error in world.host_faults]
            == ['nbcnews.simplecastaudio.com'],
            "hung CDN: the cooldown is told the error, not just the link")
    _assert(len(world.notices) == 3 and all('unavailable' in t.lower() or 'unavaliable' in t.lower()
                                            for _, t in world.notices),
            "hung CDN: one fault still ends the job with unavailable")

    # HEAD and GET dying in the same job are one bad try, not two: counting
    # both would cool the CDN on the very hiccup the threshold is there for.
    world = World(size_mb=389, head_error=hung_cdn, download_error=hung_cdn)
    world.sender().send_record()
    _assert(len(world.host_faults) == 1, "HEAD + GET timeout in one job: one fault")

    # Podcasts added by a bare RSS link: never downloaded unless trusted.
    world = World(size_mb=389)
    sent = world.sender(itunes_listed=False).send_record()
    _assert(sent == [] and world.requester.downloads == 0 and world.agent.uploads == 0,
            "RSS-only 389 MB: nothing downloaded or uploaded")
    _assert('url' not in {kind for _, kind in world.bot.audio}, "RSS-only over 20 MB: no URL attempt")
    _assert(len(world.notices) == 3 and all('added by RSS link' in text and 'ep.mp3' in text
                                            for _, text in world.notices),
            "RSS-only over 20 MB: too-big-for-RSS notice with the file link")

    world = World(size_mb=12)
    sent = world.sender(itunes_listed=False).send_record()
    _assert(sorted(sent) == [1, 2, 3] and world.requester.downloads == 0, "RSS-only 12 MB: by URL as media")

    world = World(size_mb=12, url_error="Bad Request: failed to get HTTP URL content")
    sent = world.sender(itunes_listed=False).send_record()
    _assert(sent == [] and world.requester.downloads == 0, "RSS-only, URL refused: still not downloaded")
    _assert(len(world.notices) == 3 and all('unavaliable' in t.lower() or 'unavailable' in t.lower()
                                            for _, t in world.notices),
            "RSS-only, URL refused: unavailable notice with links")

    world = World(size_mb=12, size_known=False)
    sent = world.sender(itunes_listed=False).send_record()
    _assert(sorted(sent) == [1, 2, 3] and world.requester.downloads == 0,
            "RSS-only, unknown size: URL is tried, not a blind too-big")
    _assert(not [t for level, t in world.logger.lines if level == 'err'],
            "unknown size is a WARN, not an ERR (17 Oct: a delivered 80 MB file left an ERR line)")
    _assert([t for level, t in world.logger.lines if level == 'warn' and 'Content-Length' in t],
            "unknown size is still said in the log")

    world = World(size_mb=389, trust_rss=True)
    sent = world.sender(itunes_listed=False).send_record()
    _assert(sorted(sent) == [1, 2, 3] and world.agent.uploads == 1, "trustRssPodcasts on: RSS-only is downloaded")

    world = World(size_mb=389)
    sent = world.sender(itunes_listed=None).send_record()
    _assert(sent == [] and world.requester.downloads == 0,
            "job queued without itunes_listed (before deploy): treated as RSS-only")

    # A fanout by URL (Telegram fetches the file for each chat) has no
    # download progress: each chat is the progress, or a long circle job
    # reads as a stuck worker and is released (outbox.release_stalled).
    world = World(size_mb=5, with_outbox=True)
    world.outbox.TOUCH_MIN_INTERVAL_SECONDS = 0
    chats = (1, 2, 3, 4, 5)
    sent = world.sender(chats=chats).send_record()
    _assert(sorted(sent) == list(chats) and world.outbox.touches >= len(chats) + 1,
            "fanout by URL touches the outbox for every chat")

    _check_media_notice()
    _check_ivoox_duration()
    _check_episode_text_formats()
    _check_summary_button()
    _check_group_progress()
    _wait_for_analytics()
    print("all record delivery checks passed")


def _check_group_progress():
    """29.12.2026: the percents of a 47 MB episode spent a group's 20 messages a minute, and the audio
    was refused eight times in a row. A group sees a percent once in 10 s, a private chat as before."""
    for chat_id, most, least in ((-100500, 1, 1), (100500, 100, 10)):
        world = World(size_mb=47)
        sender = world.sender(chats=(chat_id,))
        sender.withStatusMessage = True
        sender.percent_step = 5
        shown = []
        srh._group_progress_at.clear()
        with patch.object(sender, '_Sender__make_update_status_message_excepted',
                          lambda chat, text: shown.append(text)), \
                patch.object(srh, 'threading', _ns(Thread=lambda target, args: _ns(start=lambda: target(*args)))):
            for mode in ('down', 'up'):
                for percent in range(0, 101):
                    sender._Sender__file_progress(mode, percent, 100)
        _assert(least <= len(shown) <= most, "percents shown in chat %d: %d" % (chat_id, len(shown)))

    srh._group_progress_at.clear()
    due = [srh.progress_due(-5, now) for now in range(0, 60)]
    _assert(sum(due) == 6, "a group: six percents a minute, whatever the file")
    _assert(srh.progress_due(-6, 1) and not srh.progress_due(-5, 59), "each group has its own count")
    _assert(all(srh.progress_due(5, 0) for _ in range(9)), "a private chat has no such limit")


def _wait_for_analytics():
    """The sender queues episode_delivered for the analytics thread; let it finish before Python exits."""
    from lib.analytics.analytics import Analytics
    from lib.python.singletonBase import Singleton
    tracker = Singleton._instances.get(Analytics)
    if tracker is not None:
        tracker.wait_idle()


if __name__ == "__main__":
    main()
