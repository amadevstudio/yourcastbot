"""Which results were made by code we have made better since: they get a "Redo" button.

Every AI result is kept and served to whoever asks next (db/ai.py, db/studio.py), so an old one outlives the
code that made it. Each part has a date of its own: a new way of writing summaries makes old summaries old,
and no transcript. A result older than its part's date is still shown, free as before; under it stands the
button that makes it anew and puts the new one in its place, for everyone, so a result is made anew once
per change. One that could not be made leaves the old one.

When a change makes a part's results better (a prompt, how much is asked for, a model, a parser), set its
date to when that change goes live. A fix that changes no result needs none. None: not changed yet.
Private voice messages are not here: their audio is deleted once transcribed and their texts live a week.
Lock: python app/service/ai/test_engines.py (it fails when a prompt changed and nobody looked here).
"""
from datetime import datetime, timezone

SUMMARY, TRANSCRIPT, STUDIO_SUMMARY, STUDIO_PODCAST = 'summary', 'transcript', 'studio_summary', 'studio_podcast'


def _utc(*parts) -> float:
    return datetime(*parts, tzinfo=timezone.utc).timestamp()


CHANGED = {
    SUMMARY: _utc(2026, 12, 28, 9, 8),  # the whole episode, as many points as its length needs
    TRANSCRIPT: _utc(2026, 11, 2, 16),  # Whisper is told the language; a feed's times and speakers are kept
    STUDIO_SUMMARY: None,
    STUDIO_PODCAST: None,
}


def old(part, made_at) -> bool:
    """Was a result of `part` made (`made_at`, its created_at) before the part's last change?"""
    changed = CHANGED[part]
    return changed is not None and made_at is not None and float(made_at) < changed
