import os
import subprocess

import mutagen
import datetime

from lib.tools import media

from lib.tools.logger import logger


def audio_timing(path: str) -> tuple[int | None, int | None]:
	"""Player duration and a separate, conservative value for comparing against RSS."""
	try:
		info = mutagen.File(path, easy=True).info
		seconds = round(info.length)
		if getattr(info, 'sketchy', False) or not 0 < seconds < 2 ** 31:
			return None, None
	except Exception:  # unknown format, invalid length or unreadable tags never block delivery
		return None, None

	# Mutagen may estimate MP3 length from the first frame's bitrate and total bytes.
	# Keep that player behavior, but require a real frame count for an editorial notice.
	try:
		from mutagen.mp3 import MPEGFrame, MPEGInfo
		if isinstance(info, MPEGInfo):
			with open(path, 'rb') as audio:
				audio.seek(info.frame_offset)
				frame = MPEGFrame(audio)
				if frame.sketchy or round(frame.length) != seconds:
					return seconds, None
		elif type(info).__module__ not in ('mutagen.mp4', 'mutagen.flac', 'mutagen.oggopus', 'mutagen.oggvorbis'):
			return seconds, None
	except Exception:
		return seconds, None
	return seconds, seconds


def audio_duration_seconds(path: str) -> int | None:
	"""Best-effort duration of a local file, in whole seconds for Telegram."""
	return audio_timing(path)[0]


def compress_audio(fname, bitrate):
	"""The file at `bitrate` kbps as an MP3 beside it, tags kept; the original when it is already
	lighter or cannot be compressed. ffmpeg streams (pydub decoded the whole episode into memory)
	and reads files only (lib/tools/media). The caller removes the copy after the upload."""
	fname_compressed = None
	try:
		print(
			"compressing audio to: " + str(bitrate) + "; ",
			datetime.datetime.now(), flush=True)
		f = mutagen.File(fname, easy=True)
		file_bitrate = f.info.bitrate / 1000
		if file_bitrate < bitrate:
			return fname

		media.refuse_playlist(fname)
		fname_splitted = fname.split('.')
		fname_compressed = '.'.join(fname_splitted[0:-1]) \
			+ '_compressed.' + fname_splitted[-1]
		subprocess.run(
			['nice', '-n', '10', *media.ffmpeg(
				'-nostdin', '-loglevel', 'error', '-y', '-i', fname, '-vn', '-map_metadata', '0',
				'-codec:a', 'libmp3lame', '-b:a', '%dk' % int(bitrate), '-f', 'mp3', fname_compressed)],
			check=True, timeout=1800)
		return fname_compressed

	except Exception as e:
		logger.err(e)
		if fname_compressed is not None and os.path.exists(fname_compressed):
			os.remove(fname_compressed)
		return fname
