"""Copy for the welcome screens."""
LANGUAGES = ('ru', 'en', 'pt-BR', 'es', 'de', 'he')
ROWS = {
    'welcomeIntro': (
        '🎧 <b>Добро пожаловать в Yourcast!</b> Подписывайтесь на любимые подкасты и получайте новые выпуски прямо в Telegram.\n\n'
        '📝 ИИ сделает краткий пересказ выпуска, чтобы вы быстро узнали главное.\n\n'
        '🪄 В Студии из голосового, статьи, файла или репозитория GitHub получится пересказ, полный текст или подкаст с двумя ведущими.',
        '🎧 <b>Welcome to Yourcast!</b> Subscribe to your favorite podcasts and get new episodes right here in Telegram.\n\n'
        '📝 Use AI to get the key points of a podcast episode.\n\n'
        '🪄 In Studio, a voice message, an article, a file or a GitHub repository becomes a summary, the full text or a podcast with two hosts.',
        '🎧 <b>Boas-vindas ao Yourcast!</b> Assine seus podcasts favoritos e receba novos episódios aqui no Telegram.\n\n'
        '📝 Use a IA para obter um resumo de um episódio de podcast.\n\n'
        '🪄 No Estúdio, uma mensagem de voz, um artigo, um arquivo ou um repositório do GitHub vira um resumo, o texto completo ou um podcast com duas vozes.',
        '🎧 <b>¡Te damos la bienvenida a Yourcast!</b> Suscríbete a tus pódcast favoritos y recibe los nuevos episodios aquí en Telegram.\n\n'
        '📝 Usa la IA para resumir un episodio de pódcast.\n\n'
        '🪄 En el Estudio, un mensaje de voz, un artículo, un archivo o un repositorio de GitHub se convierte en un resumen, el texto completo o un pódcast con dos voces.',
        '🎧 <b>Willkommen bei Yourcast!</b> Abonniere deine Lieblingspodcasts und erhalte neue Folgen direkt hier in Telegram.\n\n'
        '📝 Lass dir Podcastfolgen von der KI zusammenfassen.\n\n'
        '🪄 Im Studio wird aus einer Sprachnachricht, einem Artikel, einer Datei oder einem GitHub-Repository eine Zusammenfassung, der volle Text oder ein Podcast mit zwei Stimmen.',
        '🎧 <b>ברוכים הבאים ל־Yourcast!</b> הירשמו לפודקאסטים האהובים עליכם וקבלו פרקים חדשים כאן בטלגרם.\n\n'
        '📝 אפשר להשתמש בבינה מלאכותית כדי לסכם פרקי פודקאסט.\n\n'
        '🪄 בסטודיו, הודעה קולית, כתבה, קובץ או מאגר GitHub הופכים לסיכום, לטקסט המלא או לפודקאסט עם שני מנחים.'),
    'welcomeSkipIntro': ('⏭ Пропустить', '⏭ Skip', '⏭ Pular', '⏭ Saltar', '⏭ Überspringen', '⏭ דילוג'),
    'welcomeNext': ('➡️ Далее', '➡️ Next', '➡️ Avançar', '➡️ Siguiente', '➡️ Weiter', '➡️ הבא'),
    'welcomePickSearch': (
        '🔍 Напишите прямо сюда название подкаста, гостя или тему, или пришлите ссылку из Spotify или Apple Podcasts: выпуски придут в этот чат.',
        '🔍 Type a podcast’s name, a guest or a topic right here, or send a link from Spotify or Apple Podcasts: episodes arrive in this chat.',
        '🔍 Digite aqui mesmo o nome de um podcast, um convidado ou um tema, ou envie um link do Spotify ou do Apple Podcasts: os episódios chegam neste chat.',
        '🔍 Escribe aquí mismo el nombre de un pódcast, un invitado o un tema, o envía un enlace de Spotify o Apple Podcasts: los episodios llegan a este chat.',
        '🔍 Schreib direkt hier den Namen eines Podcasts, einen Gast oder ein Thema, oder schick einen Link aus Spotify oder Apple Podcasts: die Folgen kommen in diesen Chat.',
        '🔍 כתבו כאן שם של פודקאסט, אורח או נושא, או שלחו קישור מ-Spotify או מ-Apple Podcasts: הפרקים יגיעו לצ׳אט הזה.'),
    'welcomePickHint': (
        '🎧 Или выберите популярный ниже: нажмите, чтобы подписаться, ещё раз – чтобы отписаться.',
        '🎧 Or pick a popular one below: tap to subscribe, tap again to unsubscribe.',
        '🎧 Ou escolha um popular abaixo: toque para assinar, toque de novo para cancelar.',
        '🎧 O elige uno popular abajo: toca para suscribirte y otra vez para cancelar.',
        '🎧 Oder wähle unten einen beliebten: Tippe zum Abonnieren, erneut zum Beenden.',
        '🎧 או בחרו פודקאסט פופולרי למטה: הקישו כדי להירשם, ושוב כדי לבטל.'),
    'ownShowNudge': (
        '🎧 Что вы слушаете? Пришлите название подкаста или ссылку на него, и новые выпуски будут приходить сюда файлом. Слушаете в другом приложении? Пришлите файл экспорта подписок (OPML), перенесём всё сразу. Или нажмите на популярный подкаст ниже:',
        '🎧 What do you listen to? Send a podcast’s name or link, and new episodes will arrive here as files. Using another app? Send its subscriptions export (OPML) and we’ll move them all at once. Or tap a popular one below:',
        '🎧 O que você ouve? Envie o nome ou o link de um podcast, e os episódios novos vão chegar aqui como arquivo. Usa outro app? Envie a exportação das assinaturas (OPML) e trazemos tudo de uma vez. Ou toque num popular abaixo:',
        '🎧 ¿Qué escuchas? Envía el nombre o el enlace de un pódcast, y los episodios nuevos llegarán aquí como archivo. ¿Usas otra app? Envía la exportación de tus suscripciones (OPML) y las pasamos todas de una vez. O toca uno popular abajo:',
        '🎧 Was hörst du? Schick den Namen oder Link eines Podcasts, und neue Folgen kommen hier als Datei an. Nutzt du eine andere App? Schick deren Abo-Export (OPML), wir übernehmen alles auf einmal. Oder tippe unten auf einen beliebten:',
        '🎧 מה אתם שומעים? שלחו שם או קישור של פודקאסט, ופרקים חדשים יגיעו לכאן כקובץ. משתמשים באפליקציה אחרת? שלחו את קובץ ייצוא המינויים (OPML) ונעביר הכול בבת אחת. או הקישו על פודקאסט פופולרי למטה:'),
    'welcomeSubscribePicked': (
        '👍 Готово ({count})',
        '👍 Done ({count})',
        '👍 Pronto ({count})',
        '👍 Listo ({count})',
        '👍 Fertig ({count})',
        '👍 סיימתי ({count})'),
    'welcomePickNothing': (
        'Нажмите хотя бы на один подкаст',
        'Tap at least one podcast first',
        'Toque em pelo menos um podcast primeiro',
        'Toca al menos un pódcast primero',
        'Tippe zuerst auf mindestens einen Podcast',
        'הקישו קודם על פודקאסט אחד לפחות'),
    'welcomeSubscribing': (
        'Подписываю…',
        'Subscribing…',
        'Assinando…',
        'Suscribiendo…',
        'Abonniere…',
        'נרשם…'),
    'welcomeSubscribed': (
        '✅ Вы подписаны: {names}. Новые выпуски придут сюда.',
        '✅ Subscribed: {names}. New episodes will arrive here.',
        '✅ Assinado: {names}. Os episódios novos vão chegar aqui.',
        '✅ Suscrito: {names}. Los episodios nuevos llegarán aquí.',
        '✅ Abonniert: {names}. Neue Folgen kommen hier an.',
        '✅ נרשמתם: {names}. פרקים חדשים יגיעו לכאן.'),
    'welcomeSubscribeFailed': (
        'Не удалось подписаться: {names}. Попробуйте найти их через поиск.',
        'Could not subscribe to: {names}. Try finding them with search.',
        'Não foi possível assinar: {names}. Tente encontrá-los pela busca.',
        'No se pudo suscribir a: {names}. Prueba a buscarlos.',
        'Abonnieren fehlgeschlagen: {names}. Versuche, sie über die Suche zu finden.',
        'לא הצלחנו להירשם ל: {names}. נסו למצוא אותם בחיפוש.'),
    # an OPML file of subscriptions from another app (app/controller/builders/opmlModule.py)
    'opmlHint': (
        '📥 Есть подписки в другом приложении? Выгрузите их файлом OPML (в настройках приложения: экспорт) и пришлите сюда – подпишу на всё сразу.',
        '📥 Have subscriptions in another app? Export them as an OPML file (in the app settings: export) and send it here – I will subscribe you to all of them at once.',
        '📥 Tem inscrições em outro app? Exporte-as como arquivo OPML (nas configurações do app: exportar) e envie aqui – eu inscrevo você em todas de uma vez.',
        '📥 ¿Tienes suscripciones en otra app? Expórtalas como archivo OPML (en los ajustes de la app: exportar) y envíalo aquí – te suscribo a todas a la vez.',
        '📥 Abos in einer anderen App? Exportiere sie als OPML-Datei (in den App-Einstellungen: Export) und schick sie hierher – ich abonniere alle auf einmal.',
        '📥 יש לך מינויים באפליקציה אחרת? ייצא/י אותם כקובץ OPML (בהגדרות האפליקציה: ייצוא) ושלח/י לכאן – אני ארשום אותך לכולם בבת אחת.'),
    'opmlStarted': (
        '📥 Подписываю на подкасты из файла: {count}. Это займёт до пары минут.',
        '📥 Subscribing you to the podcasts in the file: {count}. This takes up to a couple of minutes.',
        '📥 Inscrevendo você nos podcasts do arquivo: {count}. Isso leva até alguns minutos.',
        '📥 Te suscribo a los pódcasts del archivo: {count}. Tarda hasta un par de minutos.',
        '📥 Ich abonniere die Podcasts aus der Datei: {count}. Das dauert bis zu ein paar Minuten.',
        '📥 רושם אותך לפודקאסטים מהקובץ: {count}. זה לוקח עד כמה דקות.'),
    'opmlProgress': (
        '📥 Подписываю на подкасты из файла: {done} из {count}…',
        '📥 Subscribing you to the podcasts in the file: {done} of {count}…',
        '📥 Inscrevendo você nos podcasts do arquivo: {done} de {count}…',
        '📥 Te suscribo a los pódcasts del archivo: {done} de {count}…',
        '📥 Ich abonniere die Podcasts aus der Datei: {done} von {count}…',
        '📥 רושם אותך לפודקאסטים מהקובץ: {done} מתוך {count}…'),
    'opmlDone': (
        '✅ Подписал на {count}: {names}',
        '✅ Subscribed you to {count}: {names}',
        '✅ Inscrevi você em {count}: {names}',
        '✅ Te suscribí a {count}: {names}',
        '✅ Abonniert ({count}): {names}',
        '✅ נרשמת ל-{count}: {names}'),
    'opmlHad': (
        'Уже были в подписках: {count}.',
        'Already in your subscriptions: {count}.',
        'Já estavam nas suas inscrições: {count}.',
        'Ya estaban en tus suscripciones: {count}.',
        'Schon abonniert: {count}.',
        'כבר היו במינויים שלך: {count}.'),
    'opmlFailedFeeds': (
        'Не открылись ({count}): {names}. Попробуйте найти их в поиске.',
        'Could not open ({count}): {names}. Try finding them in search.',
        'Não abriram ({count}): {names}. Tente encontrá-los na busca.',
        'No se abrieron ({count}): {names}. Prueba a buscarlos.',
        'Ließen sich nicht öffnen ({count}): {names}. Versuch, sie über die Suche zu finden.',
        'לא נפתחו ({count}): {names}. נסו למצוא אותם בחיפוש.'),
    'opmlOver': (
        'Не добавлены ({count}): {names}',
        'Not added ({count}): {names}',
        'Não adicionados ({count}): {names}',
        'No añadidos ({count}): {names}',
        'Nicht hinzugefügt ({count}): {names}',
        'לא נוספו ({count}): {names}'),
    'opmlCut': (
        'В файле больше {limit} подкастов: взял первые {limit}.',
        'The file has more than {limit} podcasts: I took the first {limit}.',
        'O arquivo tem mais de {limit} podcasts: peguei os primeiros {limit}.',
        'El archivo tiene más de {limit} pódcasts: tomé los primeros {limit}.',
        'Die Datei hat mehr als {limit} Podcasts: Ich habe die ersten {limit} genommen.',
        'בקובץ יש יותר מ-{limit} פודקאסטים: לקחתי את {limit} הראשונים.'),
    'opmlBad': (
        'Не получилось прочитать файл. Пришлите экспорт подписок в формате OPML (.opml), до 2 МБ.',
        'Could not read the file. Send your subscriptions exported as OPML (.opml), up to 2 MB.',
        'Não consegui ler o arquivo. Envie suas inscrições exportadas em OPML (.opml), até 2 MB.',
        'No pude leer el archivo. Envía tus suscripciones exportadas en OPML (.opml), hasta 2 MB.',
        'Die Datei ließ sich nicht lesen. Schick deine Abos als OPML-Export (.opml), bis 2 MB.',
        'לא הצלחתי לקרוא את הקובץ. שלחו את המינויים בייצוא OPML \u200f(.opml), עד 2 MB.'),
    'opmlEmpty': (
        'В файле нет ссылок на подкасты (RSS).',
        'The file has no podcast (RSS) links.',
        'O arquivo não tem links de podcasts (RSS).',
        'El archivo no tiene enlaces de pódcasts (RSS).',
        'Die Datei enthält keine Podcast-Links (RSS).',
        'בקובץ אין קישורים לפודקאסטים (RSS).'),
    'opmlBusy': (
        'Предыдущий файл ещё обрабатывается: пришлю итог, когда закончу.',
        'The previous file is still being processed: I will send the result when done.',
        'O arquivo anterior ainda está sendo processado: envio o resultado quando terminar.',
        'El archivo anterior aún se está procesando: enviaré el resultado al terminar.',
        'Die vorige Datei wird noch verarbeitet: Ich schicke das Ergebnis, wenn ich fertig bin.',
        'הקובץ הקודם עדיין בעיבוד: אשלח את התוצאה כשאסיים.'),
    'opmlFailed': (
        'Импорт прервался. Подписки, которые успели добавиться, остались – можно прислать файл ещё раз.',
        'The import stopped. The subscriptions added so far stay; you can send the file again.',
        'A importação parou. As inscrições já adicionadas ficam; você pode enviar o arquivo de novo.',
        'La importación se detuvo. Las suscripciones ya añadidas se quedan; puedes enviar el archivo otra vez.',
        'Der Import wurde abgebrochen. Bereits hinzugefügte Abos bleiben; du kannst die Datei noch einmal schicken.',
        'הייבוא נעצר. המינויים שכבר נוספו נשארים; אפשר לשלוח את הקובץ שוב.'),
    'award_welcome_pending': (
        '🎧 Добро пожаловать в Yourcast Relay\n\n'
        'Подпишитесь на свой подкаст – и {days} Relay бесплатно: новые выпуски будут приходить файлом прямо в этот чат.\n\n'
        'Что сделать сейчас (30 сек):\n1) Нажмите подкаст ниже или найдите свой в Поиске\n2) Включите 🔔 уведомления\n\n'
        'Потом можно подключить свой канал – бот будет постить туда новые эпизоды сам.',
        '🎧 Welcome to Yourcast Relay\n\n'
        'Subscribe to a podcast of yours and get {days} days of Relay free: new episodes arrive as audio files right in this chat.\n\n'
        'Do this now (30 sec):\n1) Tap a podcast below or find yours in Search\n2) Turn on 🔔 notifications\n\n'
        'Then connect your channel: the bot will post new episodes for you.',
        '🎧 Bem-vindo ao Yourcast Relay\n\n'
        'Assine um podcast seu e ganhe {days} dias de Relay grátis: episódios novos chegam como arquivo neste chat.\n\n'
        'Faça agora (30 seg):\n1) Toque num podcast abaixo ou busque o seu\n2) Ligue o 🔔\n\n'
        'Depois conecte seu canal: o bot posta os episódios por você.',
        '🎧 Bienvenido a Yourcast Relay\n\n'
        'Suscríbete a un pódcast tuyo y tendrás {days} días de Relay gratis: los episodios nuevos llegan como archivo a este chat.\n\n'
        'Haz esto ahora (30 s):\n1) Toca un pódcast abajo o búscalo\n2) Activa 🔔\n\n'
        'Luego conecta tu canal: el bot publicará los episodios.',
        '🎧 Willkommen bei Yourcast Relay\n\n'
        'Abonniere einen eigenen Podcast und du bekommst {days} Tage Relay gratis: neue Folgen kommen als Datei in diesen Chat.\n\n'
        'Jetzt (30 Sek.):\n1) Tippe unten auf einen Podcast oder suche deinen\n2) Schalte 🔔 ein\n\n'
        'Danach kannst du deinen Kanal verbinden: der Bot postet die Folgen.',
        '🎧 ברוכים הבאים ל-Yourcast Relay\n\n'
        'הירשמו לפודקאסט שלכם וקבלו {days} ימי Relay בחינם: פרקים חדשים יגיעו כקובץ לצ\'אט הזה.\n\n'
        'מה לעשות עכשיו (30 שנ\'):\n1) לחצו על פודקאסט למטה או חפשו\n2) הפעילו 🔔\n\n'
        'אחר כך אפשר לחבר ערוץ: הבוט יפרסם לשם פרקים.'),
    'trialStarted': (
        '🎁 Relay включён на {days} бесплатно: новые выпуски ваших подкастов будут сами приходить сюда файлом.',
        '🎁 Relay is on for {days} days, free: new episodes of your podcasts will arrive here as files on their own.',
        '🎁 Relay ligado por {days} dias, grátis: os episódios novos dos seus podcasts vão chegar aqui como arquivo sozinhos.',
        '🎁 Relay activado {days} días gratis: los episodios nuevos de tus pódcasts llegarán aquí como archivo solos.',
        '🎁 Relay ist {days} Tage gratis an: neue Folgen deiner Podcasts kommen von selbst als Datei hierher.',
        '🎁 Relay פעיל {days} ימים בחינם: פרקים חדשים של הפודקאסטים שלכם יגיעו לכאן כקובץ מעצמם.'),
    'ownShowNudgeTrial': (
        '🎁 С первым своим подкастом включится Relay на {days} бесплатно.',
        '🎁 Your first podcast of your own turns on Relay for {days} days, free.',
        '🎁 Com o seu primeiro podcast, o Relay liga por {days} dias, grátis.',
        '🎁 Con tu primer pódcast propio se activa Relay {days} días gratis.',
        '🎁 Mit deinem ersten eigenen Podcast geht Relay für {days} Tage gratis an.',
        '🎁 עם הפודקאסט הראשון שלכם Relay נפתח ל-{days} ימים בחינם.'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': value} for lang, value in zip(LANGUAGES, row)}
                for key, row in ROWS.items()}
