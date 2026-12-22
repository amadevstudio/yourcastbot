def get_record_uniq_id(guid: str, full_pub_date: str, title: str) -> str:
    uid = guid + "_" + full_pub_date + "_" + title
    return uid


def prepare_podcast_update_time(input_date) -> str:
    """The day part of a catalog or feed date; '' when there is none (Apple lists shows
    without a releaseDate: search failed on one with a KeyError, 2026-12-16)."""
    if not input_date:
        return ''
    return (str(input_date).split('T'))[0]


def transform_duration(duration):
    """Seconds of an itunes:duration ("1:02:03", "754", an int); 0 when unreadable."""
    if isinstance(duration, int):  # type(duration) is int:
        duration_sec = duration
    else:
        try:
            duration = duration.split(":")
        except Exception:
            duration = []
        duration_sec = 0
        if len(duration) < 4:
            for i in range(len(duration)):
                try:
                    duration_sec = duration_sec * 60 + int(duration[i])
                except Exception:
                    duration_sec = duration_sec * 60
    return duration_sec
