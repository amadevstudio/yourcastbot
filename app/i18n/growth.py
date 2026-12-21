"""Copy for sharing an episode (app/service/record/share.py)."""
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
}
TRANSLATIONS = {key: {lang: {'ro_msg': value} for lang, value in zip(LANGUAGES, row)}
                for key, row in ROWS.items()}
