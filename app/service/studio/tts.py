"""The voices of a podcast script: OpenRouter's text to speech, a part at a time, one MP3.

The script is cut into parts of whole turns (CHUNK_CHARS: a text-to-speech request has a limit on
its input and its audio). A part where both hosts talk goes as a dialogue in one request (`input` a
list of turns, each with its voice: Gemini TTS, Fish Audio); a model that refuses it (400) gets the
part a turn at a time. Gemini answers WAV (its PCM has no header; it refuses MP3), other models MP3:
both say their own format. Every part becomes 16-bit mono PCM at SAMPLE_RATE (ffmpeg when it is in
another), the parts follow one another with PAUSE_SECONDS between them, ffmpeg makes the MP3. The
work file goes through DiskBudget and is deleted.
Lock: python app/service/studio/test_studio_pipeline.py
"""
import io
import os
import struct
import subprocess
import tempfile
from typing import NamedTuple

from app.service.ai import openrouter
from lib.tools import media

CHUNK_CHARS = 1800
SAMPLE_RATE = 24000
PAUSE_SECONDS = 0.35
MP3_BITRATE = '64k'
FFMPEG_TIMEOUT = 300
REQUEST_TIMEOUT = (10, 240)
INSTRUCTIONS = ('Two podcast hosts in a relaxed, lively conversation: natural pacing, warm and curious, '
                'never reading in a monotone.')


class Recording(NamedTuple):
    path: str  # the MP3
    seconds: float
    parts: int


class SpeechFailed(Exception):
    pass


def chunks(turns, limit=CHUNK_CHARS) -> list:
    """Whole turns in parts of at most `limit` characters (a longer turn is a part of its own, cut at
    sentences)."""
    parts, current, size = [], [], 0
    for speaker, text in turns:
        pieces = [text]
        if len(text) > limit:  # a monologue: its sentences in parts
            pieces, piece = [], ''
            for sentence in text.replace('. ', '.\n').split('\n'):
                if piece and len(piece) + len(sentence) > limit:
                    pieces.append(piece)
                    piece = ''
                piece = (piece + ' ' + sentence).strip()
            pieces.append(piece)
        for piece in pieces:
            if current and size + len(piece) > limit:
                parts.append(current)
                current, size = [], 0
            current.append((speaker, piece))
            size += len(piece)
    if current:
        parts.append(current)
    return parts


def response_format(model) -> str:
    return 'wav' if str(model).startswith('google/') else 'mp3'


def _wav(data) -> tuple[bytes, int, int, int]:
    """(frames, rate, channels, bytes per sample) of a WAV; its chunks read by hand: a streamed WAV's
    sizes may say 0xFFFFFFFF, which the wave module refuses."""
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise SpeechFailed('not a WAV')
    position, rate, channels, width = 12, None, None, None
    while position + 8 <= len(data):
        name, size = data[position:position + 4], struct.unpack('<I', data[position + 4:position + 8])[0]
        body = position + 8
        if name == b'fmt ':
            _, channels, rate = struct.unpack('<HHI', data[body:body + 8])
            width = struct.unpack('<H', data[body + 14:body + 16])[0] // 8
        elif name == b'data':
            end = len(data) if size in (0, 0xFFFFFFFF) or body + size > len(data) else body + size
            if rate is None:
                raise SpeechFailed('WAV without fmt')
            return data[body:end], rate, channels, width
        position = body + size + (size & 1)
    raise SpeechFailed('WAV without data')


def _ffmpeg_pcm(data, input_args=()) -> bytes:
    """Any audio ffmpeg reads, as 16-bit mono PCM at SAMPLE_RATE."""
    done = subprocess.run([*media.ffmpeg(), '-hide_banner', '-loglevel', 'error', *input_args, '-i', 'pipe:0',
                           '-f', 's16le', '-acodec', 'pcm_s16le', '-ac', '1', '-ar', str(SAMPLE_RATE), 'pipe:1'],
                          input=data, capture_output=True, timeout=FFMPEG_TIMEOUT)
    if done.returncode != 0 or not done.stdout:
        raise SpeechFailed('ffmpeg could not read the audio: %s' % done.stderr[-200:])
    return done.stdout


def to_pcm(audio, content_type) -> bytes:
    """16-bit mono PCM at SAMPLE_RATE from what the model answered."""
    if audio[:4] == b'RIFF':
        frames, rate, channels, width = _wav(audio)
        if (rate, channels, width) == (SAMPLE_RATE, 1, 2):
            return frames
        fmt = {1: 'u8', 2: 's16le', 4: 's32le'}.get(width)
        if fmt is None:
            raise SpeechFailed('WAV of %d bytes a sample' % width)
        return _ffmpeg_pcm(frames, ('-f', fmt, '-ar', str(rate), '-ac', str(channels)))
    if content_type in ('audio/pcm', 'audio/l16'):  # no header: Gemini's own, 24 kHz mono
        return audio
    return _ffmpeg_pcm(audio)


def _request(model, voices, text_or_turns, voice, session):
    payload = {'model': model, 'input': text_or_turns, 'response_format': response_format(model),
               'instructions': INSTRUCTIONS}
    if voice:
        payload['voice'] = voice
    return to_pcm(*openrouter.speech(payload, session, timeout=REQUEST_TIMEOUT))


def say(part, model, voices, session=None) -> bytes:
    """One part's PCM: a dialogue in one request, else a turn at a time."""
    speakers = {speaker for speaker, _ in part}
    if len(speakers) == 1:
        speaker = next(iter(speakers))
        return _request(model, voices, ' '.join(text for _, text in part), voices[speaker], session)
    try:
        return _request(model, voices, [{'text': text, 'voice': voices[speaker]} for speaker, text in part],
                        voices[0], session)
    except openrouter.OpenRouterError as e:
        if ' 400' not in str(e) and ' 422' not in str(e):
            raise
    silence = b'\0\0' * int(SAMPLE_RATE * 0.15)
    return silence.join(_request(model, voices, text, voices[speaker], session) for speaker, text in part)


def record(turns, model, voices, work_dir, budget=None, session=None, progress=None) -> Recording:
    """The MP3 of the script's `turns` in `work_dir` (the caller deletes it); `progress(done, total)`
    after each part."""
    if len(voices) < 2:
        raise SpeechFailed('two voices are needed')
    parts = chunks(turns)
    os.makedirs(work_dir, exist_ok=True)
    words = sum(len(text.split()) for _, text in turns)
    # 16-bit mono: ~0.5 s a word, twice for slow speech, and the MP3
    reservation = budget.reserve(int(words * SAMPLE_RATE * 2 * 0.5 * 2) + 20 * 1024 * 1024) if budget else None
    pcm_file = tempfile.NamedTemporaryFile(dir=work_dir, suffix='.pcm', delete=False)
    mp3_path = pcm_file.name[:-4] + '.mp3'
    written = 0
    try:
        pause = b'\0\0' * int(SAMPLE_RATE * PAUSE_SECONDS)
        with pcm_file:
            for number, part in enumerate(parts, 1):
                pcm = say(part, model, voices, session)
                if number > 1:
                    pcm_file.write(pause)
                    written += len(pause)
                pcm_file.write(pcm)
                written += len(pcm)
                if reservation is not None:
                    reservation.wrote(written)
                if progress is not None:
                    progress(number, len(parts))
        done = subprocess.run([*media.ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-f', 's16le', '-ar',
                               str(SAMPLE_RATE), '-ac', '1', '-i', pcm_file.name, '-codec:a', 'libmp3lame',
                               '-b:a', MP3_BITRATE, mp3_path], capture_output=True, timeout=FFMPEG_TIMEOUT)
        if done.returncode != 0 or not os.path.exists(mp3_path):
            raise SpeechFailed('ffmpeg could not make the MP3: %s' % done.stderr[-200:])
        return Recording(mp3_path, written / 2.0 / SAMPLE_RATE, len(parts))
    except Exception:
        try:
            os.unlink(mp3_path)
        except FileNotFoundError:
            pass
        raise
    finally:
        os.unlink(pcm_file.name)
        if reservation is not None:
            reservation.release()


def _silence_wav(seconds, rate=SAMPLE_RATE) -> bytes:
    """A WAV of silence (tests and the probe)."""
    frames = b'\0\0' * int(rate * seconds)
    out = io.BytesIO()
    out.write(b'RIFF' + struct.pack('<I', 36 + len(frames)) + b'WAVE')
    out.write(b'fmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16))
    out.write(b'data' + struct.pack('<I', len(frames)) + frames)
    return out.getvalue()


def probe(out_path, model=None, voices=None) -> Recording:
    """Two turns with the configured model and voices into `out_path`: checks the provider answers as this
    module expects before the studio is turned on (a cent or less). On the server:
    python -m app.service.studio.tts /tmp/probe.mp3 [model] [voice,voice]"""
    import shutil
    import config
    model = model or config.studio_tts_model
    voices = voices or config.studio_voices
    turns = [(0, 'Hi! Today we test the voices of a podcast made from a text.'),
             (1, 'Great. If you can hear two different voices, it works.')]
    recording = record(turns, model, voices, os.path.dirname(os.path.abspath(out_path)))
    shutil.move(recording.path, out_path)
    return recording._replace(path=out_path)


if __name__ == '__main__':
    import sys
    found = probe(sys.argv[1], *(sys.argv[2:3] or [None]),
                  voices=tuple(sys.argv[3].split(',')) if len(sys.argv) > 3 else None)
    print('ok: %s, %.1f s, %d part(s)' % (found.path, found.seconds, found.parts))
