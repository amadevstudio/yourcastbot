"""Copy for the feed pause notice and the episode digest (all supported languages)."""
LANGUAGES = ('ru', 'en', 'pt-BR', 'es', 'de', 'he')
ROWS = {
    'feedPausedNotice': (
        'Источник временно недоступен. Мы автоматически проверяем его и повторяем попытку ежедневно. Настройка уведомлений сохранена.',
        'The feed is temporarily unavailable. We check it automatically and retry daily. Your notification preference is saved.',
        'O feed está temporariamente indisponível. Nós o verificamos automaticamente e tentamos diariamente. Sua preferência de notificações foi mantida.',
        'El feed no está disponible temporalmente. Lo comprobamos automáticamente y lo intentamos a diario. Tu preferencia de notificaciones se conserva.',
        'Der Feed ist vorübergehend nicht verfügbar. Wir prüfen ihn automatisch und versuchen es täglich erneut. Deine Benachrichtigungseinstellung bleibt erhalten.',
        'הפיד אינו זמין זמנית. אנחנו בודקים אותו אוטומטית ומנסים שוב מדי יום. העדפת ההתראות שלך נשמרה.'),
    'playLater': ('Слушать', 'Listen', 'Ouvir', 'Escuchar', 'Anhören', 'האזנה'),
    # the cheapest plan's price: Bronze delivers files too (the owner's call, 2026-12-18)
    'digestFilesLine': (
        '📨 Новые выпуски ваших подкастов могут приходить сюда файлом: от {price} в месяц, оплата звёздами Telegram.',
        '📨 New episodes of your podcasts can arrive here as files: from {price}/mo, paid with Stars.',
        '📨 Os episódios novos dos seus podcasts podem chegar aqui como arquivo: a partir de {price} por mês, pago com Stars.',
        '📨 Los episodios nuevos de tus pódcasts pueden llegar aquí como archivo: desde {price} al mes, con Stars.',
        '📨 Neue Folgen deiner Podcasts können hier als Datei ankommen: ab {price} im Monat, bezahlt mit Stars.',
        '📨 פרקים חדשים של הפודקאסטים שלך יכולים להגיע לכאן כקובץ: החל מ-\u200e{price} לחודש, בתשלום ב-Stars.'),
    'digestEpisodes': ('Новые выпуски в ваших подписках', 'New episodes in your subscriptions', 'Novos episódios nas suas assinaturas', 'Nuevos episodios en tus suscripciones', 'Neue Folgen in deinen Abos', 'פרקים חדשים במינויים שלך'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': value} for lang, value in zip(LANGUAGES, row)}
                for key, row in ROWS.items()}
