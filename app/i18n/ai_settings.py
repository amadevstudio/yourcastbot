"""/settings, the AI section: every AI choice on one page, in every supported interface language."""
LANGS = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
_COPY = {
'settingsAiTitle': ('🤖 AI', '🤖 ИИ', '🤖 IA', '🤖 IA', '🤖 KI', '🤖 AI', '🤖 هوش مصنوعی'),
'settingsAiHelp': (
    'Summaries come in the original language or in your Telegram language. Each kind has a choice of its '
    'own: tap a line to switch it.',
    'Пересказы приходят на языке оригинала или на языке вашего Telegram. У каждого вида свой выбор: нажмите '
    'на строку, чтобы переключить.',
    'Os resumos chegam no idioma original ou no idioma do seu Telegram. Cada tipo tem a sua escolha: toque '
    'numa linha para trocar.',
    'Los resúmenes llegan en el idioma original o en el idioma de tu Telegram. Cada tipo tiene su elección: '
    'toca una línea para cambiarla.',
    'Zusammenfassungen kommen in der Originalsprache oder in deiner Telegram-Sprache. Jede Art hat ihre eigene '
    'Wahl: tippe auf eine Zeile, um sie zu wechseln.',
    'הסיכומים מגיעים בשפת המקור או בשפת הטלגרם שלך. לכל סוג בחירה משלו: הקישו על שורה כדי להחליף.',
    'خلاصه‌ها به زبان اصلی یا به زبان تلگرام شما می‌آیند. هر نوع انتخاب خودش را دارد: برای تغییر روی یک سطر بزنید.'),
# a line of the page: the kind, then its value (full width, under 358 px: tgsim lint)
'aiLangEpisodes': ('🎧 Episodes', '🎧 Выпуски', '🎧 Episódios', '🎧 Episodios', '🎧 Folgen', '🎧 פרקים',
                   '🎧 قسمت‌ها'),
'aiLangVoice': ('🎙 Voice messages', '🎙 Голосовые', '🎙 Mensagens de voz', '🎙 Mensajes de voz',
                '🎙 Sprachnachrichten', '🎙 הודעות קוליות', '🎙 پیام‌های صوتی'),
'aiLangStudio': ('🔗 Links and files', '🔗 Ссылки и файлы', '🔗 Links e arquivos', '🔗 Enlaces y archivos',
                 '🔗 Links und Dateien', '🔗 קישורים וקבצים', '🔗 لینک‌ها و فایل‌ها'),
'aiLangOriginal': ('original language', 'язык оригинала', 'idioma original', 'idioma original',
                   'Originalsprache', 'שפת המקור', 'زبان اصلی'),
'aiLangMine': ('Telegram language', 'язык Telegram', 'idioma do Telegram', 'idioma de Telegram',
               'Telegram-Sprache', 'שפת הטלגרם', 'زبان تلگرام'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
