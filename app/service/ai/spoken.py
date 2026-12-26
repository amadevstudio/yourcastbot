# -*- coding: utf-8 -*-
"""Which language a text is in, by its letters and its commonest words: enough to name the language of a transcript
to the model, and to see that a summary came in another one. Unsure is None, never a guess."""
import re
import unicodedata
from collections import Counter

# words of a language's own (no word stands in two lists that share letters and are often confused)
WORDS = {
    'en': 'the and of to is that with for you it was this are what they have not be we',
    'es': 'el los las una es por con para del lo pero como más está muy porque este esto hay yo',
    'pt': 'o os um uma é não com para do da em mas como mais está muito porque isso você eu tem',
    'it': 'il gli una è non che per con del della di ma come più sono questo perché anche io hai',
    'fr': 'le les une est pas que pour avec des du mais comme plus dans ce on je vous et il',
    'de': 'der die das und ist nicht ein eine zu mit auf für aber auch ich wir sie es man so',
    'nl': 'de het een en is niet van dat met voor maar ook ik we ze je op wat er zijn',
    'tr': 'bir ve bu için de da çok ne ama gibi daha ben var mı olarak o kadar sonra şey değil',
    'pl': 'i w nie to się na że jest z do jak ale co tak są dla po tym tego czy',
    'id': 'yang dan di ini itu dengan untuk tidak ada dari akan kita saya juga ke bisa aku kamu apa karena',
    'uk': 'і в не на що це я та як але до так є для ми за вони він його з',
    'ru': 'и в не на что это я как но с так мы то он а по у вот все есть',
}
_WORDS = {code: frozenset(words.split()) for code, words in WORDS.items()}
_WORD = re.compile(r'[^\W\d_]+')
SAMPLE = 60_000  # characters are plenty


def language(text) -> str | None:
    """'en', 'pt', 'fa'... or None: too short, a mix, or one this does not know."""
    text = str(text or '')[:SAMPLE]
    words = _WORD.findall(text.lower())
    if len(words) < 8:
        return None
    scripts = Counter(unicodedata.name(word[0], '').split(' ')[0] for word in words)
    script, count = scripts.most_common(1)[0]
    if count < 0.6 * len(words):  # a mix of alphabets: a language lesson, a garbled transcript
        return None
    if script == 'HEBREW':
        return 'he'
    if script == 'ARABIC':
        own = len(re.findall('[پچژگکی]', text))  # Persian's own letters, its ک and ی too
        arabic = len(re.findall('[ةىيك]', text))
        return 'fa' if own > 2 * arabic else 'ar' if arabic > 2 * own else None
    if script not in ('LATIN', 'CYRILLIC'):
        return {'HANGUL': 'ko', 'HIRAGANA': 'ja', 'KATAKANA': 'ja', 'CJK': 'zh', 'GREEK': 'el',
                'DEVANAGARI': 'hi', 'GEORGIAN': 'ka', 'ARMENIAN': 'hy', 'THAI': 'th'}.get(script)
    known = Counter({code: sum(word in own for word in words) for code, own in _WORDS.items()})
    (first, most), (_, second) = known.most_common(2)
    if most < 0.1 * len(words) or most < 1.25 * second:
        return None
    return first
