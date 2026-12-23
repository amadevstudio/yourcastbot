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
        'in /menu. Your podcasts are already there, no sign-up. The player remembers where you stopped. To listen '
        'without internet, send the episode to this chat and load the file.',
        '🎧 <b>Приложение Yourcast</b> открывается прямо в Telegram: кнопка "App" возле поля ввода или "Открыть плеер" '
        'в /menu. Ваши подкасты уже внутри, регистрация не нужна. Плеер помнит, где вы остановились. Чтобы слушать '
        'без интернета, отправьте выпуск в этот чат и загрузите файл.',
        '🎧 <b>O app do Yourcast</b> abre direto no Telegram: o botão "App" ao lado do campo de mensagem ou "Abrir o '
        'player" em /menu. Seus podcasts já estão lá, sem cadastro. O player lembra onde você parou. Para ouvir sem '
        'internet, envie o episódio para este chat e baixe o arquivo.',
        '🎧 <b>La app de Yourcast</b> se abre en Telegram: el botón "App" junto al campo de mensaje o "Abrir el '
        'reproductor" en /menu. Tus podcasts ya están ahí, sin registro. El reproductor recuerda dónde lo dejaste. '
        'Para escuchar sin internet, envía el episodio a este chat y descarga el archivo.',
        '🎧 <b>Die Yourcast-App</b> öffnet sich direkt in Telegram: mit dem Button "App" neben dem Eingabefeld oder '
        '"Player öffnen" in /menu. Deine Podcasts sind schon da, ohne Anmeldung. Der Player merkt sich, wo du '
        'aufgehört hast. Zum Hören ohne Internet schick die Folge in diesen Chat und lade die Datei.',
        '🎧 <b>האפליקציה של Yourcast</b> נפתחת ישירות בטלגרם: הכפתור "App" ליד שדה ההודעה או "פתיחת הנגן" ב-/menu. '
        'הפודקאסטים שלכם כבר שם, בלי הרשמה. הנגן זוכר איפה עצרתם. להאזנה בלי אינטרנט שלחו '
        "את הפרק לצ'אט הזה והורידו את הקובץ.",
        '🎧 <b>برنامه Yourcast</b> مستقیم در تلگرام باز می‌شود: دکمه "App" کنار کادر پیام یا "باز کردن پخش‌کننده" در '
        '/menu. پادکست‌های شما از قبل آنجا هستند و ثبت‌نام لازم نیست. پخش‌کننده یادش می‌ماند کجا متوقف شدید. برای '
        'شنیدن بدون اینترنت، قسمت را به همین گفتگو بفرستید و فایل را دانلود کنید.'),
    # its next line, with config.web_browser_url
    'helpAppBrowser': (
        'It opens in a browser too, and there episodes can be saved to play without internet: {address}',
        'Можно и в браузере, там выпуски сохраняются и играют без интернета: {address}',
        'Também abre no navegador, e lá dá para salvar episódios e ouvir sem internet: {address}',
        'También se abre en el navegador, y allí puedes guardar episodios para escucharlos sin internet: {address}',
        'Es geht auch im Browser, dort lassen sich Folgen speichern und ohne Internet hören: {address}',
        'אפשר גם בדפדפן, ושם אפשר לשמור פרקים ולהאזין בלי אינטרנט: {address}',
        'در مرورگر هم باز می‌شود و آنجا می‌توانید قسمت‌ها را ذخیره کنید و بدون اینترنت گوش دهید: {address}'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
