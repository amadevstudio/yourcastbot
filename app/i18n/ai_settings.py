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
# the length of an episode's summary: a line of the page, the buttons under a summary (summaryModule)
'aiLength': ('📏 Episode summary', '📏 Пересказ выпуска', '📏 Resumo do episódio', '📏 Resumen del episodio',
             '📏 Zusammenfassung', '📏 סיכום פרק', '📏 خلاصهٔ قسمت'),
'aiLengthBrief': ('short', 'краткий', 'curto', 'breve', 'kurz', 'קצר', 'کوتاه'),
'aiLengthDetailed': ('detailed', 'подробный', 'detalhado', 'detallado', 'ausführlich', 'מפורט', 'مفصل'),
'aiLengthHelp': (
    'A short summary is the main points, a detailed one can be read instead of listening. Under a short one there '
    'is a "More detail" button.',
    'Краткий пересказ - это главное, подробный можно читать вместо прослушивания. Под кратким есть кнопка '
    '"Подробнее".',
    'O resumo curto traz o principal, o detalhado pode ser lido em vez de ouvir. Sob o curto há o botão '
    '"Mais detalhes".',
    'El resumen breve es lo principal, el detallado se puede leer en lugar de escuchar. Bajo el breve hay un botón '
    '"Más detalle".',
    'Die kurze Fassung ist das Wichtigste, die ausführliche kann man statt zu hören lesen. Unter der kurzen steht '
    'der Knopf "Ausführlicher".',
    'הסיכום הקצר הוא העיקר, את המפורט אפשר לקרוא במקום להאזין. מתחת לקצר יש כפתור "עוד פרטים".',
    'خلاصهٔ کوتاه نکته‌های اصلی است، خلاصهٔ مفصل را می‌شود به جای گوش دادن خواند. زیر خلاصهٔ کوتاه دکمهٔ '
    '"جزئیات بیشتر" هست.'),
'summaryMore': ('📖 More detail', '📖 Подробнее', '📖 Mais detalhes', '📖 Más detalle', '📖 Ausführlicher',
                '📖 עוד פרטים', '📖 جزئیات بیشتر'),
'summaryLess': ('📝 Shorter', '📝 Кратко', '📝 Mais curto', '📝 Más breve', '📝 Kürzer', '📝 קצר יותר',
                '📝 کوتاه‌تر'),
'summaryDetailedWriting': (
    '📖 Writing the detailed summary…', '📖 Пишу подробный пересказ…', '📖 Escrevendo o resumo detalhado…',
    '📖 Escribiendo el resumen detallado…', '📖 Schreibe die ausführliche Zusammenfassung…',
    '📖 כותב את הסיכום המפורט…', '📖 در حال نوشتن خلاصهٔ مفصل…'),
'summaryDetailedFailed': (
    'Could not make the detailed summary. Try again a little later.',
    'Не получилось сделать подробный пересказ. Попробуйте чуть позже.',
    'Não foi possível fazer o resumo detalhado. Tente um pouco mais tarde.',
    'No se pudo hacer el resumen detallado. Inténtalo un poco más tarde.',
    'Die ausführliche Zusammenfassung hat nicht geklappt. Versuch es etwas später noch einmal.',
    'לא הצלחנו להכין סיכום מפורט. נסו שוב מעט מאוחר יותר.',
    'ساخت خلاصهٔ مفصل ممکن نشد. کمی بعد دوباره امتحان کنید.'),
# under a result made by code we have made better since (app/service/ai/engines.py)
'redoButton': ('🔄 Redo', '🔄 Переделать', '🔄 Refazer', '🔄 Rehacer', '🔄 Neu machen', '🔄 להכין מחדש', '🔄 ساخت دوباره'),
'redoSummaryNote': (
    'Made by an earlier version. A new one will be better and takes no AI hours.',
    'Сделано прежней версией. Новая будет лучше, часы ИИ на неё не тратятся.',
    'Feito por uma versão anterior. O novo será melhor e não gasta horas de IA.',
    'Hecho con una versión anterior. El nuevo será mejor y no gasta horas de IA.',
    'Mit einer früheren Version gemacht. Neu wird es besser und kostet keine KI-Stunden.',
    'הוכן בגרסה קודמת. החדש יהיה טוב יותר ולא יעלה שעות AI.',
    'با نسخهٔ قبلی ساخته شده است. نسخهٔ جدید بهتر است و ساعت هوش مصنوعی مصرف نمی‌کند.'),
'redoTranscriptNote': (
    'Made by an earlier version. A new one will be more accurate and takes AI hours, as any new transcript.',
    'Сделано прежней версией. Новая будет точнее, часы ИИ спишутся, как за новую расшифровку.',
    'Feito por uma versão anterior. A nova será mais precisa e gasta horas de IA, como qualquer transcrição nova.',
    'Hecho con una versión anterior. La nueva será más precisa y gasta horas de IA, como cualquier transcripción nueva.',
    'Mit einer früheren Version gemacht. Neu wird es genauer und kostet KI-Stunden wie jedes neue Transkript.',
    'הוכן בגרסה קודמת. החדש יהיה מדויק יותר ויעלה שעות AI, כמו כל תמלול חדש.',
    'با نسخهٔ قبلی ساخته شده است. نسخهٔ جدید دقیق‌تر است و مانند هر متن تازه ساعت هوش مصنوعی مصرف می‌کند.'),
'redoStudioNote': (
    'Made by an earlier version. A new one will be better.',
    'Сделано прежней версией. Новая будет лучше.',
    'Feito por uma versão anterior. O novo será melhor.',
    'Hecho con una versión anterior. El nuevo será mejor.',
    'Mit einer früheren Version gemacht. Neu wird es besser.',
    'הוכן בגרסה קודמת. החדש יהיה טוב יותר.',
    'با نسخهٔ قبلی ساخته شده است. نسخهٔ جدید بهتر است.'),
'redoPodcastNote': (
    'Made by an earlier version. A new one will be better and takes podcast minutes, as any new podcast.',
    'Сделано прежней версией. Новая будет лучше, минуты спишутся, как за новый подкаст.',
    'Feito por uma versão anterior. O novo será melhor e gasta minutos de podcast, como qualquer podcast novo.',
    'Hecho con una versión anterior. El nuevo será mejor y gasta minutos de pódcast, como cualquier pódcast nuevo.',
    'Mit einer früheren Version gemacht. Neu wird er besser und kostet Podcast-Minuten wie jeder neue Podcast.',
    'הוכן בגרסה קודמת. החדש יהיה טוב יותר ויעלה דקות פודקאסט, כמו כל פודקאסט חדש.',
    'با نسخهٔ قبلی ساخته شده است. نسخهٔ جدید بهتر است و مانند هر پادکست تازه دقیقه مصرف می‌کند.'),
'redoFailed': (
    'Could not make it anew, the earlier one stays. Try again a little later.',
    'Переделать не получилось, остался прежний вариант. Попробуйте чуть позже.',
    'Não foi possível refazer, o anterior continua. Tente um pouco mais tarde.',
    'No se pudo rehacer, se queda el anterior. Inténtalo un poco más tarde.',
    'Das hat nicht geklappt, die frühere Fassung bleibt. Versuch es etwas später noch einmal.',
    'לא הצלחנו להכין מחדש, הקודם נשאר. נסו שוב מעט מאוחר יותר.',
    'ساخت دوباره ممکن نشد و نسخهٔ قبلی باقی ماند. کمی بعد دوباره امتحان کنید.'),
'aiLangOriginal': ('original language', 'язык оригинала', 'idioma original', 'idioma original',
                   'Originalsprache', 'שפת המקור', 'زبان اصلی'),
'aiLangMine': ('Telegram language', 'язык Telegram', 'idioma do Telegram', 'idioma de Telegram',
               'Telegram-Sprache', 'שפת הטלגרם', 'زبان تلگرام'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
