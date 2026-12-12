# pip install pydub
from pydub import AudioSegment
import mutagen
import datetime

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
	try:
		print(
			"compressing audio to: " + str(bitrate) + "; ",
			datetime.datetime.now(), flush=True)
		# без easy: f.tags.getall('TIT2') для названия
		f = mutagen.File(fname, easy=True)
		file_bitrate = f.info.bitrate / 1000
		if file_bitrate < bitrate:
			return fname

		ainfo = {}
		tags_saving = ['title', 'album', 'artist', 'genre', 'year']
		for t in tags_saving:
			try:
				ainfo[t] = f[t][0]
			except Exception:
				ainfo[t] = ''
		sound = AudioSegment.from_file(fname)

		fname_splitted = fname.split('.')
		fname_compressed = '.'.join(fname_splitted[0:-1]) \
			+ '_compressed.' + fname_splitted[-1]

		sound.export(
			fname_compressed,
			format="mp3",
			bitrate=str(bitrate) + 'k',
			# заголовок, исполнитель, альбом, жанр (Podcast), год
			tags=ainfo)
		return fname_compressed

	except Exception as e:
		logger.err(e)
		return fname
