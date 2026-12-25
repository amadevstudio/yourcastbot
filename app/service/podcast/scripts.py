# -*- coding: utf-8 -*-
"""Whether a show's name is written in letters its reader reads: a list of shows for an English listener has no
'پادکست جادی' in it. The feed's language is not known for most shows; the name is, and it is what a person sees."""
import unicodedata

# the scripts a language's own listeners read; other languages are not filtered
SCRIPTS = {'en': {'LATIN'}, 'pt': {'LATIN'}, 'es': {'LATIN'}, 'de': {'LATIN'},
           'ru': {'CYRILLIC', 'LATIN'}, 'he': {'HEBREW', 'LATIN'}, 'fa': {'ARABIC', 'LATIN'}}


def name_scripts(name) -> set:
    """The scripts the letters of `name` are written in ({'LATIN', 'ARABIC'}...)."""
    return {unicodedata.name(char, '').split(' ')[0] for char in str(name or '') if char.isalpha()}


def readable(name, language_code) -> bool:
    """Every letter in a script the language's readers read ('پادکست WonderLand' is not English)."""
    scripts = SCRIPTS.get(str(language_code or '').split('-')[0].lower())
    return scripts is None or name_scripts(name) <= scripts
