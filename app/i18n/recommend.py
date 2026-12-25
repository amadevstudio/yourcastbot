# -*- coding: utf-8 -*-
"""The bot's texts of recommendations (app/service/recommend). The app's own are in web/src/i18n."""
LANGS = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
_COPY = {
    # the menu's row; with the number of the ones not seen yet
    'forYouButton': ('✨ For you', '✨ Для вас', '✨ Para você', '✨ Para ti', '✨ Für dich', '✨ בשבילך', '✨ برای شما'),
    'forYouTitle': ('✨ <b>For you</b>', '✨ <b>Для вас</b>', '✨ <b>Para você</b>', '✨ <b>Para ti</b>', '✨ <b>Für dich</b>',
                    '✨ <b>בשבילך</b>', '✨ <b>برای شما</b>'),
    'forYouPopular': (
        'These are popular with listeners. Subscribe to a podcast you like, and the list becomes yours.',
        'Это популярное у слушателей. Подпишитесь на подкаст, который вам нравится, и советы станут вашими.',
        'Estes são populares entre os ouvintes. Assine um podcast de que goste, e a lista passa a ser sua.',
        'Estos son populares entre los oyentes. Suscríbete a un pódcast que te guste y la lista será tuya.',
        'Das ist bei Hörern beliebt. Abonniere einen Podcast, den du magst, und die Liste wird deine.',
        'אלה פופולריים בקרב המאזינים. הירשמו לפודקאסט שאתם אוהבים, והרשימה תהיה שלכם.',
        'این‌ها میان شنوندگان محبوب‌اند. پادکستی را که دوست دارید دنبال کنید تا فهرست مال خودتان شود.'),
    'forYouNew': ('🆕 New', '🆕 Новое', '🆕 Novo', '🆕 Nuevo', '🆕 Neu', '🆕 חדש', '🆕 تازه'),
    'forYouSeen': ('Seen before', 'Уже видели', 'Já vistos', 'Ya vistos', 'Schon gesehen', 'כבר ראית', 'قبلاً دیده‌اید'),
    'forYouHint': (
        'Tap a number and the episode comes to this chat.', 'Нажмите номер, и выпуск придёт в этот чат.',
        'Toque em um número e o episódio chega neste chat.', 'Toca un número y el episodio llegará a este chat.',
        'Tippe auf eine Nummer, und die Folge kommt in diesen Chat.', "לחיצה על מספר, והפרק יגיע לצ'אט הזה.",
        'روی یک شماره بزنید تا قسمت به این چت بیاید.'),
    'forYouEmpty': (
        'Nothing to suggest yet. Follow a couple of podcasts, and similar ones will appear here.',
        'Пока советовать нечего. Подпишитесь на пару подкастов, и здесь появятся похожие.',
        'Ainda não há sugestões. Assine alguns podcasts, e outros parecidos vão aparecer aqui.',
        'Aún no hay sugerencias. Suscríbete a un par de pódcasts y aquí aparecerán otros parecidos.',
        'Noch keine Empfehlungen. Abonniere ein paar Podcasts, dann erscheinen hier ähnliche.',
        'עדיין אין המלצות. הירשמו לכמה פודקאסטים, ודומים להם יופיעו כאן.',
        'هنوز پیشنهادی نیست. چند پادکست را دنبال کنید تا مشابه‌ها اینجا بیایند.'),
    'pickMoreButton': ('🔄 Pick more', '🔄 Подобрать ещё', '🔄 Mais sugestões', '🔄 Buscar más', '🔄 Mehr finden',
                       '🔄 עוד הצעות', '🔄 پیشنهاد بیشتر'),
    'pickedNothing': (
        'That is all for now. New ones come tomorrow.', 'Пока всё, новое подберём завтра.',
        'Por enquanto é só. Amanhã tem mais.', 'Es todo por ahora. Mañana habrá más.',
        'Das war es für heute. Morgen gibt es Neues.', 'זה הכול בינתיים. מחר יהיו חדשים.',
        'فعلاً همین بود. فردا موارد تازه می‌آید.'),
    'notInterestedButton': ('🙈 Not interested', '🙈 Не интересно', '🙈 Não me interessa', '🙈 No me interesa',
                            '🙈 Kein Interesse', '🙈 לא מעניין', '🙈 علاقه ندارم'),
    'notInterestedHint': (
        'Which one to remove? Tap its number, and this podcast will not come again.',
        'Что убрать? Нажмите номер, и этот подкаст больше не появится.',
        'Qual remover? Toque no número, e esse podcast não aparece mais.',
        '¿Cuál quitamos? Toca su número y ese pódcast no volverá a aparecer.',
        'Welcher soll weg? Tippe auf die Nummer, und dieser Podcast kommt nicht wieder.',
        'מה להסיר? לחיצה על המספר, והפודקאסט הזה לא יופיע שוב.',
        'کدام را حذف کنیم؟ شماره‌اش را بزنید تا دیگر نیاید.'),
    'notInterestedDone': ('We will not suggest it again.', 'Больше не посоветуем.', 'Não vamos sugerir de novo.',
                          'No lo sugeriremos más.', 'Den schlagen wir nicht mehr vor.', 'לא נציע אותו שוב.',
                          'دیگر پیشنهادش نمی‌کنیم.'),
    'notInterestedCancel': ('✅ Done', '✅ Готово', '✅ Pronto', '✅ Listo', '✅ Fertig', '✅ סיום', '✅ تمام'),
    # the button of a podcast's page, its list
    'similarButton': ('✨ Similar podcasts', '✨ Похожие подкасты', '✨ Podcasts parecidos', '✨ Pódcasts parecidos',
                      '✨ Ähnliche Podcasts', '✨ פודקאסטים דומים', '✨ پادکست‌های مشابه'),
    'similarTitle': ('<b>Similar to {show}</b>', '<b>Похожие на {show}</b>', '<b>Parecidos com {show}</b>',
                     '<b>Parecidos a {show}</b>', '<b>Ähnlich wie {show}</b>', '<b>דומים ל-{show}</b>', '<b>مشابه {show}</b>'),
    'similarHint': (
        'Tap one to open it, listen and subscribe.', 'Нажмите на подкаст, чтобы открыть его, послушать и подписаться.',
        'Toque em um para abrir, ouvir e assinar.', 'Toca uno para abrirlo, escucharlo y suscribirte.',
        'Tippe auf einen, um ihn zu öffnen, zu hören und zu abonnieren.', 'לחיצה על פודקאסט פותחת אותו, להאזנה ולהרשמה.',
        'برای باز کردن، شنیدن و دنبال کردن، روی یکی بزنید.'),
    'similarNone': (
        'No similar podcasts found yet.', 'Похожих пока не нашли.', 'Ainda não encontramos parecidos.',
        'Aún no hemos encontrado parecidos.', 'Noch keine ähnlichen gefunden.', 'עדיין לא מצאנו דומים.',
        'هنوز مورد مشابهی پیدا نشد.'),
    # why it is advised (algorithm.py): only what is true
    'reasonBecause': ('Because you listen to {show}', 'Потому что вы слушаете {show}', 'Porque você ouve {show}',
                      'Porque escuchas {show}', 'Weil du {show} hörst', 'כי אתם מאזינים ל-{show}', 'چون {show} را گوش می‌دهید'),
    'reasonGenre': ('Same genre as {show}', 'Тот же жанр, что у {show}', 'Mesmo gênero de {show}', 'Mismo género que {show}',
                    'Gleiches Genre wie {show}', "אותו ז'אנר כמו {show}", 'هم‌ژانر با {show}'),
    'reasonSimilar': ('May suit listeners of {show}', 'Может понравиться слушателям {show}', 'Pode agradar a quem ouve {show}',
                      'Puede gustar a quien escucha {show}', 'Könnte Hörern von {show} gefallen',
                      'עשוי להתאים למאזיני {show}', 'شاید شنوندگان {show} بپسندند'),
    'reasonPopular': ('Popular with listeners', 'Популярно у слушателей', 'Popular entre os ouvintes', 'Popular entre los oyentes',
                      'Beliebt bei Hörern', 'פופולרי בקרב המאזינים', 'محبوب میان شنوندگان'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
