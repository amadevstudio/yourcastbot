# -*- coding: utf-8 -*-
"""ffmpeg reads someone else's file through files and pipes only, and a playlist is no audio.

A voice message or an episode that is an HLS playlist made ffmpeg fetch the addresses in it itself,
around lib/net/public_only (audit 2026-12-18). The second part runs ffprobe on such a playlist naming
a local HTTP server: with the guard nothing reaches it (without it, ffmpeg asks it).

Run: python lib/tools/test_media.py
"""
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.tools import media  # noqa: E402


def _file(folder, name, data):
    path = os.path.join(folder, name)
    with open(path, 'wb') as out:
        out.write(data)
    return path


def test_playlists_are_refused(folder):
    for name, data in (('a.ogg', b'#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:8765/x\n'),
                       ('b.mp3', b'\xef\xbb\xbf  #extm3u\n'), ('c.oga', b'ffconcat version 1.0\nfile /etc/passwd\n'),
                       ('d.mp3', b'[playlist]\nFile1=http://169.254.169.254/\n')):
        try:
            media.refuse_playlist(_file(folder, name, data))
        except media.NotMedia:
            continue
        raise AssertionError('%s was taken for audio' % name)
    media.refuse_playlist(_file(folder, 'e.mp3', b'ID3\x04\x00\x00' + b'\x00' * 100))
    media.refuse_playlist(_file(folder, 'f.ogg', b'OggS\x00\x02' + b'\x00' * 100))
    print('ok  a file that starts as a playlist is refused, audio is not')


def test_every_call_is_guarded():
    assert media.ffmpeg('-i', 'x')[:3] == ['ffmpeg', '-protocol_whitelist', 'file,pipe']
    assert media.ffprobe('x')[:3] == ['ffprobe', '-protocol_whitelist', 'file,pipe']
    for path in ('app/service/ai/transcript.py', 'app/service/studio/tts.py', 'tools/audio_processing.py'):
        with open(os.path.join(_ROOT, path), encoding='utf-8') as source:
            text = source.read()
        for bare in ("['ffmpeg'", "['ffprobe'", "'ffmpeg', '-", "AudioSegment"):
            assert bare not in text, '%s calls %s without the guard' % (path, bare)
    print('ok  every ffmpeg and ffprobe call starts with the input guard')


def test_playlist_reaches_no_address(folder):
    if shutil.which('ffprobe') is None:
        print('skip  ffprobe is not installed')
        return
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = 'http://127.0.0.1:%d/segment.ts' % server.server_port
        playlist = _file(folder, 'voice.m3u8', ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n%s\n'
                                                '#EXT-X-ENDLIST\n' % url).encode())
        subprocess.run(media.ffprobe('-v', 'error', playlist), capture_output=True, timeout=30)
        guarded = list(asked)
        subprocess.run(['ffprobe', '-v', 'error', playlist], capture_output=True, timeout=30)
        unguarded = list(asked[len(guarded):])
    finally:
        server.shutdown()
    assert guarded == [], 'the guarded ffprobe asked %r' % guarded
    print('ok  a playlist read with the guard reaches no address (without it ffmpeg asked: %s)'
          % ('yes' if unguarded else 'no, this ffmpeg refuses on its own'))


def main():
    folder = tempfile.mkdtemp(prefix='yourcast_media_')
    try:
        test_playlists_are_refused(folder)
        test_every_call_is_guarded()
        test_playlist_reaches_no_address(folder)
    finally:
        shutil.rmtree(folder)


if __name__ == '__main__':
    main()
