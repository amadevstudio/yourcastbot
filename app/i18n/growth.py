"""Copy for sharing an episode (app/service/record/share.py), episodes in search and Spotify's links."""
LANGUAGES = ('ru', 'en', 'pt-BR', 'es', 'de', 'he')
ROWS = {
    'shareEpisodeButton': (
        '↗️ Поделиться',
        '↗️ Share',
        '↗️ Compartilhar',
        '↗️ Compartir',
        '↗️ Teilen',
        '↗️ שיתוף'),
    # plain text for Telegram's share sheet, the link is above it
    'shareEpisodeText': (
        '🎧 {title}\n{show}\n\nНажмите на ссылку, и выпуск придёт аудиофайлом в Telegram.',
        '🎧 {title}\n{show}\n\nTap the link and the episode comes as an audio file in Telegram.',
        '🎧 {title}\n{show}\n\nToque no link e o episódio chega como áudio no Telegram.',
        '🎧 {title}\n{show}\n\nToca el enlace y el episodio llegará como audio en Telegram.',
        '🎧 {title}\n{show}\n\nTippe auf den Link, und die Folge kommt als Audiodatei in Telegram.',
        '🎧 {title}\n{show}\n\nלחצו על הקישור והפרק יגיע כקובץ שמע בטלגרם.'),
    'searchAdv': (
        '🔍 Напишите название подкаста, гостя или тему, или пришлите ссылку из Spotify или Apple Podcasts.',
        '🔍 Type a podcast’s name, a guest or a topic, or send a link from Spotify or Apple Podcasts.',
        '🔍 Digite o nome de um podcast, um convidado ou um tema, ou envie um link do Spotify ou do Apple Podcasts.',
        '🔍 Escribe el nombre de un pódcast, un invitado o un tema, o envía un enlace de Spotify o Apple Podcasts.',
        '🔍 Schreib den Namen eines Podcasts, einen Gast oder ein Thema, oder schick einen Link aus Spotify oder Apple Podcasts.',
        '🔍 כתבו שם של פודקאסט, אורח או נושא, או שלחו קישור מ-Spotify או מ-Apple Podcasts.'),
    'searchEpisodesHint': (
        '🎧 – отдельные выпуски: нажмите, и придёт аудиофайл.',
        '🎧 are single episodes: tap one to get the audio file.',
        '🎧 são episódios avulsos: toque para receber o áudio.',
        '🎧 son episodios sueltos: toca uno para recibir el audio.',
        '🎧 sind einzelne Folgen: tippe darauf, und die Audiodatei kommt.',
        '🎧 הם פרקים בודדים: לחצו וקובץ השמע יגיע.'),
    'searchEpisodesFound': (
        'Выпуски по вашему запросу:',
        'Episodes for your search:',
        'Episódios da sua busca:',
        'Episodios de tu búsqueda:',
        'Folgen zu deiner Suche:',
        'פרקים לחיפוש שלכם:'),
    'searchMoreEpisodes': (
        '🎧 Ещё выпуски',
        '🎧 More episodes',
        '🎧 Mais episódios',
        '🎧 Más episodios',
        '🎧 Mehr Folgen',
        '🎧 עוד פרקים'),
    'searchBackToShows': (
        '❮ К подкастам',
        '❮ Podcasts',
        '❮ Podcasts',
        '❮ Pódcast',
        '❮ Podcasts',
        '❮ פודקאסטים'),
    'alreadySubscribed': (
        'Вы уже подписаны на {show}',
        'You already follow {show}',
        'Você já assina {show}',
        'Ya sigues {show}',
        'Du hast {show} schon abonniert',
        'אתם כבר מנויים ל-{show}'),
    # /help
    'helpLink': (
        '🔗 Добавить подкаст по ссылке: просто пришлите её сюда. Подойдут RSS, Spotify, Apple Podcasts, iVoox.',
        '🔗 Add a podcast by a link: just send it here. RSS, Spotify, Apple Podcasts, iVoox.',
        '🔗 Adicionar um podcast por link: é só enviar aqui. RSS, Spotify, Apple Podcasts, iVoox.',
        '🔗 Añadir un pódcast por enlace: envíalo aquí. RSS, Spotify, Apple Podcasts, iVoox.',
        '🔗 Einen Podcast per Link hinzufügen: schick ihn einfach hierher. RSS, Spotify, Apple Podcasts, iVoox.',
        '🔗 הוספת פודקאסט לפי קישור: פשוט שלחו אותו לכאן. RSS, Spotify, Apple Podcasts, iVoox.'),
    'spotifyNotFound': (
        'Не получилось найти этот подкаст вне Spotify: возможно, он выходит только там. '
        'Попробуйте написать его название.',
        'Could not find this podcast outside Spotify: it may be published only there. Try typing its name.',
        'Não foi possível encontrar este podcast fora do Spotify: talvez ele só exista lá. Tente digitar o nome dele.',
        'No se pudo encontrar este pódcast fuera de Spotify: quizá solo se publique allí. Prueba a escribir su nombre.',
        'Dieser Podcast ließ sich außerhalb von Spotify nicht finden: vielleicht gibt es ihn nur dort. '
        'Versuch es mit seinem Namen.',
        'לא הצלחנו למצוא את הפודקאסט הזה מחוץ ל-Spotify: ייתכן שהוא מתפרסם רק שם. נסו לכתוב את שמו.'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': value} for lang, value in zip(LANGUAGES, row)}
                for key, row in ROWS.items()}
