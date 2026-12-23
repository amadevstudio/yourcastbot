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
    # /help, while the app's address is set. "App" is the button @BotFather holds, one name in every language
    'helpApp': (
        '🎧 <b>The Yourcast app</b> opens right in Telegram: the "App" button by the message field, or "Open the player" '
        'in /menu. Your podcasts are already there, no sign-up. The player remembers where you stopped, and an episode '
        'can be saved to play without internet.',
        '🎧 <b>Приложение Yourcast</b> открывается прямо в Telegram: кнопка "App" возле поля ввода или "Открыть плеер" '
        'в /menu. Ваши подкасты уже внутри, регистрация не нужна. Плеер помнит, где вы остановились, а выпуск можно '
        'сохранить и слушать без интернета.',
        '🎧 <b>O app do Yourcast</b> abre direto no Telegram: o botão "App" ao lado do campo de mensagem ou "Abrir o '
        'player" em /menu. Seus podcasts já estão lá, sem cadastro. O player lembra onde você parou, e dá para salvar '
        'um episódio e ouvir sem internet.',
        '🎧 <b>La app de Yourcast</b> se abre en Telegram: el botón "App" junto al campo de mensaje o "Abrir el '
        'reproductor" en /menu. Tus podcasts ya están ahí, sin registro. El reproductor recuerda dónde lo dejaste, y '
        'puedes guardar un episodio para escucharlo sin internet.',
        '🎧 <b>Die Yourcast-App</b> öffnet sich direkt in Telegram: mit dem Button "App" neben dem Eingabefeld oder '
        '"Player öffnen" in /menu. Deine Podcasts sind schon da, ohne Anmeldung. Der Player merkt sich, wo du '
        'aufgehört hast, und eine Folge lässt sich speichern und ohne Internet hören.',
        '🎧 <b>האפליקציה של Yourcast</b> נפתחת ישירות בטלגרם: הכפתור "App" ליד שדה ההודעה או "פתיחת הנגן" ב-/menu. '
        'הפודקאסטים שלכם כבר שם, בלי הרשמה. הנגן זוכר איפה עצרתם, ואפשר לשמור פרק ולהאזין בלי אינטרנט.',
        '🎧 <b>برنامه Yourcast</b> مستقیم در تلگرام باز می‌شود: دکمه "App" کنار کادر پیام یا "باز کردن پخش‌کننده" در '
        '/menu. پادکست‌های شما از قبل آنجا هستند و ثبت‌نام لازم نیست. پخش‌کننده یادش می‌ماند کجا متوقف شدید و می‌توانید '
        'قسمت را ذخیره کنید و بدون اینترنت گوش دهید.'),
    # its next line, with config.web_browser_url
    'helpAppBrowser': (
        'On a computer it opens in a browser too: {address}', 'На компьютере можно и в браузере: {address}',
        'No computador, abre também no navegador: {address}', 'En el ordenador también se abre en el navegador: {address}',
        'Am Computer geht es auch im Browser: {address}', 'במחשב אפשר גם בדפדפן: {address}',
        'در رایانه در مرورگر هم باز می‌شود: {address}'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
