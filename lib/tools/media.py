# -*- coding: utf-8 -*-
"""ffmpeg and ffprobe on files someone else made: feeds' episodes, voice messages, uploads.

ffmpeg picks a demuxer by the content, not by the name: a "voice message" or an "episode" that is a
text playlist (`#EXTM3U`, `ffconcat`) made ffmpeg open the addresses in it itself, so local services
and a cloud's metadata endpoint were reachable around lib/net/public_only (audit 2026-12-18). Every
call reads its inputs through files and pipes only (`-protocol_whitelist`, which nested opens inherit),
and a file that starts as a playlist is refused before ffmpeg sees it.
"""
import os

# an input option: it goes before the `-i` of the input it guards (here: before every input)
INPUT_GUARD = ('-protocol_whitelist', 'file,pipe')
PLAYLIST_MARKS = (b'#EXTM3U', b'#EXTINF', b'FFCONCAT', b'[PLAYLIST]', b'<?XML', b'<SMIL', b'<ASX')


class NotMedia(ValueError):
    """A file that is a playlist or a list of other files, not audio."""


def ffmpeg(*args) -> list:
    return ['ffmpeg', *INPUT_GUARD, *args]


def ffprobe(*args) -> list:
    return ['ffprobe', *INPUT_GUARD, *args]


def refuse_playlist(path) -> None:
    """Raise NotMedia for a file whose first bytes are a playlist's (any case, after a BOM or blanks)."""
    try:
        with open(path, 'rb') as head:
            start = head.read(256)
    except FileNotFoundError:
        return  # nothing to read: ffmpeg says so itself
    start = start.lstrip(b'\xef\xbb\xbf').lstrip().upper()
    if start.startswith(PLAYLIST_MARKS):
        raise NotMedia('%s is a playlist, not audio' % os.path.basename(str(path)))
