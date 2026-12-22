# -*- coding: utf-8 -*-
"""The bot's texts about the web app (app/web). The app's own texts are in web/src/i18n."""
LANGS = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
_COPY = {
    # a row of its own in the menu, there while the app's address is set (config.web_base_url)
    'webAppButton': ('🎧 Open the player', '🎧 Открыть плеер', '🎧 Abrir o player', '🎧 Abrir el reproductor',
                     '🎧 Player öffnen', '🎧 פתיחת הנגן', '🎧 باز کردن پخش‌کننده'),
    # on a podcast's page: the same show in the app
    'openInApp': ('🎧 Open in the app', '🎧 Открыть в приложении', '🎧 Abrir no app', '🎧 Abrir en la app',
                  '🎧 In der App öffnen', '🎧 פתיחה באפליקציה', '🎧 باز کردن در برنامه'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
