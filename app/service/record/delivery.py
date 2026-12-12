"""How an episode reaches Telegram, by size and source. No I/O.

Sender executes these decisions; this module only names them, so the
limits and their order live in one place and can be tested directly.
"""
import enum

from lib.net.enclosure import host_from_url
from lib.telegram import limits


class Upload(enum.Enum):
    BOT_API = 'bot_api'  # multipart upload, or a file_id we already have
    AGENT = 'agent'  # Telethon upload


def may_download(itunes_listed: bool, trust_rss_podcasts: bool) -> bool:
    """Whether our server may fetch the episode file and re-upload it.

    A podcast added by a bare RSS link points our downloader and our agent at
    whatever URL its feed names. Unless trust_rss_podcasts is on, such files
    only go by URL (Telegram fetches them) and are never downloaded here.
    """
    return itunes_listed or trust_rss_podcasts


def telegram_duration(link: str, feed_seconds: int) -> int | None:
    """iVoox can advertise a whole episode but serve shorter audio at the enclosure.
    Don't override Telegram's player metadata with that duration, even for a 'full' item.
    """
    host = (host_from_url(link) or '').rstrip('.')
    if host == 'ivoox.com' or host.endswith('.ivoox.com'):
        return None
    return feed_seconds


def fetch_by_url_first(size_mb: float) -> bool:
    """Small enough for Telegram to download the enclosure URL itself."""
    return size_mb <= limits.URL_FETCH_MB


def upload_order(size_mb: float) -> tuple[Upload, ...]:
    """What to try after downloading, by the size on disk. Empty: too big.

    The second entry serves chats the first one missed: a Bot API refusal
    goes to the agent; chats the agent missed get its file_id via the Bot API.
    """
    if size_mb > limits.MTPROTO_UPLOAD_MB:
        return ()
    if size_mb <= limits.BOT_UPLOAD_MB:
        return Upload.BOT_API, Upload.AGENT
    return Upload.AGENT, Upload.BOT_API
