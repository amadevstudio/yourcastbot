def get_record_uniq_id(guid: str, full_pub_date: str, title: str) -> str:
    uid = guid + "_" + full_pub_date + "_" + title
    return uid


def prepare_podcast_update_time(input_date) -> str:
    """The day part of a catalog or feed date; '' when there is none (Apple lists shows
    without a releaseDate: search failed on one with a KeyError, 2026-12-16)."""
    if not input_date:
        return ''
    return (str(input_date).split('T'))[0]
