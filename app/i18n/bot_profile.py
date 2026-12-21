# -*- coding: utf-8 -*-
"""The bot's own page in Telegram, per language: its name, the line on its profile and in shared links
("short", at most 120 characters), the text in an empty chat above Start ("about", at most 512) and the
command menu. Set by app/core/bot_profile.py. The default (any other language) is BotFather's, the owner's:
English users keep its name. Not part of `messages`: the bot never sends these.
"""
CHANNEL = '@yourcast_channel'

PROFILE = {
    'ru': {
        'name': 'Yourcast Bot – слушать подкасты',
        'short': 'Любой подкаст аудиофайлом в чат: поиск, подписка, офлайн. Пересказы и расшифровки ИИ. ' + CHANNEL,
        'about': (
            'Подкасты прямо в Telegram.\n\n'
            '🔍 Напишите название подкаста или тему, или пришлите ссылку\n'
            '🎧 Выпуск придёт аудиофайлом: слушайте офлайн, на любой скорости\n'
            '🔔 Подпишитесь, и бот сообщит о новых выпусках\n'
            '📝 ИИ сделает краткий пересказ и расшифровку\n\n'
            'Нажмите "Старт" и напишите, что хотите послушать.'),
        'commands': {
            'start': 'Начать', 'menu': 'Главное меню', 'privacy': 'Конфиденциальность',
            'top': 'Лучшие подкасты', 'search': 'Найти подкаст', 'subscriptions': 'Мои подписки',
            'subscription': 'Тарифы', 'payment': 'Оплата', 'my_tg_channels': 'Мои Telegram-каналы',
            'update': 'Проверить новые выпуски', 'help': 'Помощь', 'donate': 'Поддержать бота',
            'another': 'Другие проекты', 'settings': 'Настройки'},
    },
    'en': {
        'name': '',  # BotFather's
        'short': 'Any podcast as an audio file in your chat: search, subscribe, offline. AI summaries, transcripts. ' + CHANNEL,
        'about': (
            'Podcasts right in Telegram.\n\n'
            '🔍 Type a podcast’s name or a topic, or send a link\n'
            '🎧 The episode comes as an audio file: listen offline, at any speed\n'
            '🔔 Subscribe, and the bot tells you about new episodes\n'
            '📝 AI makes a short summary and a transcript\n\n'
            'Tap Start and type what you want to listen to.'),
        'commands': {
            'start': 'Start', 'menu': 'Main menu', 'privacy': 'Privacy',
            'top': 'Best podcasts', 'search': 'Find a podcast', 'subscriptions': 'My subscriptions',
            'subscription': 'Plans', 'payment': 'Payment', 'my_tg_channels': 'My Telegram channels',
            'update': 'Check for new episodes', 'help': 'Help', 'donate': 'Support the bot',
            'another': 'Other projects', 'settings': 'Settings'},
    },
    'pt': {
        'name': 'Yourcast Bot – ouvir podcasts',
        'short': 'Qualquer podcast como áudio no chat: busque, assine, ouça offline. Resumos e transcrições com IA. ' + CHANNEL,
        'about': (
            'Podcasts direto no Telegram.\n\n'
            '🔍 Digite o nome de um podcast ou um tema, ou envie um link\n'
            '🎧 O episódio chega como arquivo de áudio: ouça offline, em qualquer velocidade\n'
            '🔔 Assine, e o bot avisa dos episódios novos\n'
            '📝 A IA faz um resumo curto e a transcrição\n\n'
            'Toque em Iniciar e escreva o que quer ouvir.'),
        'commands': {
            'start': 'Começar', 'menu': 'Menu principal', 'privacy': 'Privacidade',
            'top': 'Melhores podcasts', 'search': 'Buscar um podcast', 'subscriptions': 'Minhas assinaturas',
            'subscription': 'Planos', 'payment': 'Pagamento', 'my_tg_channels': 'Meus canais do Telegram',
            'update': 'Verificar episódios novos', 'help': 'Ajuda', 'donate': 'Apoiar o bot',
            'another': 'Outros projetos', 'settings': 'Configurações'},
    },
    'es': {
        'name': 'Yourcast Bot – escuchar podcasts',
        'short': 'Cualquier pódcast como audio en tu chat: busca, suscríbete, sin conexión. Resúmenes con IA. ' + CHANNEL,
        'about': (
            'Pódcast directamente en Telegram.\n\n'
            '🔍 Escribe el nombre de un pódcast o un tema, o envía un enlace\n'
            '🎧 El episodio llega como archivo de audio: escúchalo sin conexión, a cualquier velocidad\n'
            '🔔 Suscríbete y el bot te avisará de los episodios nuevos\n'
            '📝 La IA hace un resumen breve y la transcripción\n\n'
            'Pulsa Iniciar y escribe qué quieres escuchar.'),
        'commands': {
            'start': 'Empezar', 'menu': 'Menú principal', 'privacy': 'Privacidad',
            'top': 'Los mejores pódcast', 'search': 'Buscar un pódcast', 'subscriptions': 'Mis suscripciones',
            'subscription': 'Planes', 'payment': 'Pago', 'my_tg_channels': 'Mis canales de Telegram',
            'update': 'Buscar episodios nuevos', 'help': 'Ayuda', 'donate': 'Apoyar al bot',
            'another': 'Otros proyectos', 'settings': 'Ajustes'},
    },
    'de': {
        'name': 'Yourcast Bot – Podcasts hören',
        'short': 'Jeder Podcast als Audiodatei im Chat: suchen, abonnieren, offline hören. KI-Zusammenfassungen. ' + CHANNEL,
        'about': (
            'Podcasts direkt in Telegram.\n\n'
            '🔍 Schreib den Namen eines Podcasts oder ein Thema, oder schick einen Link\n'
            '🎧 Die Folge kommt als Audiodatei: offline und in jedem Tempo hören\n'
            '🔔 Abonniere, und der Bot meldet neue Folgen\n'
            '📝 Die KI macht eine kurze Zusammenfassung und ein Transkript\n\n'
            'Tippe auf Starten und schreib, was du hören möchtest.'),
        'commands': {
            'start': 'Starten', 'menu': 'Hauptmenü', 'privacy': 'Datenschutz',
            'top': 'Beste Podcasts', 'search': 'Podcast suchen', 'subscriptions': 'Meine Abos',
            'subscription': 'Tarife', 'payment': 'Bezahlung', 'my_tg_channels': 'Meine Telegram-Kanäle',
            'update': 'Nach neuen Folgen suchen', 'help': 'Hilfe', 'donate': 'Den Bot unterstützen',
            'another': 'Andere Projekte', 'settings': 'Einstellungen'},
    },
    'he': {
        'name': 'Yourcast Bot – האזנה לפודקאסטים',
        'short': 'כל פודקאסט כקובץ שמע בצ׳אט: חיפוש, הרשמה, האזנה בלי רשת. סיכומים ותמלולים בבינה מלאכותית. ' + CHANNEL,
        'about': (
            'פודקאסטים ישר בטלגרם.\n\n'
            '🔍 כתבו שם של פודקאסט או נושא, או שלחו קישור\n'
            '🎧 הפרק מגיע כקובץ שמע: אפשר להאזין בלי רשת ובכל מהירות\n'
            '🔔 הירשמו, והבוט יודיע על פרקים חדשים\n'
            '📝 הבינה המלאכותית מכינה סיכום קצר ותמלול\n\n'
            'לחצו על "התחל" וכתבו למה תרצו להאזין.'),
        'commands': {
            'start': 'התחלה', 'menu': 'תפריט ראשי', 'privacy': 'פרטיות',
            'top': 'הפודקאסטים הטובים ביותר', 'search': 'חיפוש פודקאסט', 'subscriptions': 'ההרשמות שלי',
            'subscription': 'מסלולים', 'payment': 'תשלום', 'my_tg_channels': 'ערוצי הטלגרם שלי',
            'update': 'בדיקת פרקים חדשים', 'help': 'עזרה', 'donate': 'תמיכה בבוט',
            'another': 'פרויקטים אחרים', 'settings': 'הגדרות'},
    },
    'fa': {
        'name': 'Yourcast Bot – شنیدن پادکست',
        'short': 'هر پادکستی به‌صورت فایل صوتی در چت شما: جستجو، اشتراک، شنیدن آفلاین. خلاصه و متن با هوش مصنوعی. ' + CHANNEL,
        'about': (
            'پادکست‌ها مستقیم در تلگرام.\n\n'
            '🔍 نام پادکست یا موضوعی را بنویسید، یا لینک بفرستید\n'
            '🎧 قسمت به‌صورت فایل صوتی می‌آید: آفلاین و با هر سرعتی گوش کنید\n'
            '🔔 مشترک شوید تا ربات قسمت‌های جدید را خبر بدهد\n'
            '📝 هوش مصنوعی خلاصهٔ کوتاه و متن کامل می‌سازد\n\n'
            'دکمهٔ شروع را بزنید و بنویسید چه می‌خواهید بشنوید.'),
        'commands': {
            'start': 'شروع', 'menu': 'منوی اصلی', 'privacy': 'حریم خصوصی',
            'top': 'بهترین پادکست‌ها', 'search': 'جستجوی پادکست', 'subscriptions': 'اشتراک‌های من',
            'subscription': 'طرح‌ها', 'payment': 'پرداخت', 'my_tg_channels': 'کانال‌های تلگرام من',
            'update': 'بررسی قسمت‌های جدید', 'help': 'راهنما', 'donate': 'حمایت از ربات',
            'another': 'پروژه‌های دیگر', 'settings': 'تنظیمات'},
    },
}
