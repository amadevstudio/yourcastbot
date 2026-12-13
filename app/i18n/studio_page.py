"""The menu's Studio page (voice messages, links, files and GitHub in one section) and the studio's
status lines and ways back, in every supported interface language."""
LANGS = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
_COPY = {
# a row of its own in the menu (full width, under 358 px: tgsim lint)
'studioMenuButton': ('🪄 Studio: voice messages, links, files', '🪄 Студия: голосовые, ссылки, файлы',
                     '🪄 Estúdio: áudios, links, arquivos', '🪄 Estudio: audios, enlaces, archivos',
                     '🪄 Studio: Sprachnachrichten, Links, Dateien', '🪄 סטודיו: הודעות קוליות, קישורים, קבצים',
                     '🪄 استودیو: پیام صوتی، لینک، فایل'),
'studioPageTitle': ('🪄 <b>Studio</b>', '🪄 <b>Студия</b>', '🪄 <b>Estúdio</b>', '🪄 <b>Estudio</b>',
                    '🪄 <b>Studio</b>', '🪄 <b>סטודיו</b>', '🪄 <b>استودیو</b>'),
'studioPageIntro': (
    'Send it here and AI makes of it what you need:',
    'Пришлите сюда, и ИИ сделает из этого то, что нужно:',
    'Envie aqui e a IA faz disso o que você precisa:',
    'Envíalo aquí y la IA hará con ello lo que necesites:',
    'Schick es hierher und die KI macht daraus, was du brauchst:',
    'שלחו לכאן והבינה המלאכותית תעשה מזה את מה שצריך:',
    'اینجا بفرست و هوش مصنوعی از آن همان چیزی را می‌سازد که لازم داری:'),
'studioPageVoice': (
    '🎙 Voice messages, a batch at once too: a summary or the full text',
    '🎙 Голосовые, можно сразу пачку: пересказ или полный текст',
    '🎙 Mensagens de voz, até várias de uma vez: um resumo ou o texto completo',
    '🎙 Mensajes de voz, también varios a la vez: un resumen o el texto completo',
    '🎙 Sprachnachrichten, auch mehrere auf einmal: eine Zusammenfassung oder der volle Text',
    '🎙 הודעות קוליות, גם כמה בבת אחת: סיכום או הטקסט המלא',
    '🎙 پیام‌های صوتی، حتی چندتا با هم: خلاصه یا متن کامل'),
'studioPageLink': (
    '🔗 A link to an article: a summary, the full text or a podcast',
    '🔗 Ссылку на статью: пересказ, полный текст или подкаст',
    '🔗 Um link para um artigo: um resumo, o texto completo ou um podcast',
    '🔗 Un enlace a un artículo: un resumen, el texto completo o un pódcast',
    '🔗 Einen Link zu einem Artikel: eine Zusammenfassung, der volle Text oder ein Podcast',
    '🔗 קישור למאמר: סיכום, הטקסט המלא או פודקאסט',
    '🔗 لینک یک مقاله: خلاصه، متن کامل یا پادکست'),
'studioPageRepo': (
    '📦 A link to a GitHub repository: what the project is, or a podcast about it',
    '📦 Ссылку на репозиторий GitHub: о чём проект, или подкаст о нём',
    '📦 Um link para um repositório do GitHub: o que é o projeto, ou um podcast sobre ele',
    '📦 Un enlace a un repositorio de GitHub: de qué trata el proyecto, o un pódcast sobre él',
    '📦 Einen Link zu einem GitHub-Repository: worum es im Projekt geht, oder ein Podcast darüber',
    '📦 קישור למאגר GitHub: במה עוסק הפרויקט, או פודקאסט עליו',
    '📦 لینک یک مخزن GitHub: پروژه دربارهٔ چیست، یا پادکستی دربارهٔ آن'),
'studioPageFile': (
    '📄 A PDF, DOCX, EPUB or TXT file: the same as an article',
    '📄 Файл PDF, DOCX, EPUB, TXT: то же, что со статьёй',
    '📄 Um arquivo PDF, DOCX, EPUB ou TXT: o mesmo que um artigo',
    '📄 Un archivo PDF, DOCX, EPUB o TXT: lo mismo que un artículo',
    '📄 Eine PDF-, DOCX-, EPUB- oder TXT-Datei: dasselbe wie bei einem Artikel',
    '📄 קובץ PDF,‏ DOCX,‏ EPUB או TXT: כמו מאמר',
    '📄 فایل PDF، DOCX، EPUB یا TXT: همان کاری که با مقاله'),
'studioPagePodcast': (
    '🗣 A podcast is two AI hosts talking your text over, up to {minutes} minutes.',
    '🗣 Подкаст – это два ИИ-ведущих, которые обсуждают ваш текст, до {minutes} минут.',
    '🗣 O podcast são dois apresentadores de IA conversando sobre o seu texto, até {minutes} minutos.',
    '🗣 El pódcast son dos presentadores de IA que comentan tu texto, hasta {minutes} minutos.',
    '🗣 Der Podcast: zwei KI-Moderatoren sprechen über deinen Text, bis zu {minutes} Minuten.',
    '🗣 הפודקאסט הוא שני מגישי AI שמשוחחים על הטקסט שלכם, עד {minutes} דקות.',
    '🗣 پادکست یعنی دو مجری هوش مصنوعی که دربارهٔ متن تو گفتگو می‌کنند، تا {minutes} دقیقه.'),
# what the chat's plan gives: no AI (none, or a grant without it)
'studioPageNoAi': (
    'The full text of links and files is free. Summaries come with any plan, the trial included, podcasts '
    'with a paid one: /subscription',
    'Полный текст ссылок и файлов – бесплатно. Пересказы входят в любой тариф, в том числе пробный, '
    'подкасты – в оплаченный: /subscription',
    'O texto completo de links e arquivos é grátis. Os resumos vêm com qualquer plano, inclusive o de teste, '
    'e os podcasts com um plano pago: /subscription',
    'El texto completo de enlaces y archivos es gratis. Los resúmenes vienen con cualquier plan, también el '
    'de prueba, y los pódcast con uno de pago: /subscription',
    'Der volle Text von Links und Dateien ist kostenlos. Zusammenfassungen gibt es mit jedem Tarif, auch dem '
    'Testtarif, Podcasts mit einem bezahlten: /subscription',
    'הטקסט המלא של קישורים וקבצים בחינם. סיכומים כלולים בכל מסלול, גם בניסיון, ופודקאסטים במסלול בתשלום: '
    '/subscription',
    'متن کامل لینک‌ها و فایل‌ها رایگان است. خلاصه‌ها با هر طرحی می‌آیند، حتی طرح آزمایشی، و پادکست‌ها با طرح '
    'پولی: /subscription'),
# the same while the studio is off: voice messages only
'studioPageNoAiVoice': (
    'Voice messages are processed with any plan, the trial included: /subscription',
    'Голосовые обрабатываются в любом тарифе, в том числе пробном: /subscription',
    'As mensagens de voz são processadas com qualquer plano, inclusive o de teste: /subscription',
    'Los mensajes de voz se procesan con cualquier plan, también el de prueba: /subscription',
    'Sprachnachrichten werden mit jedem Tarif verarbeitet, auch mit dem Testtarif: /subscription',
    'הודעות קוליות מעובדות בכל מסלול, גם בניסיון: /subscription',
    'پیام‌های صوتی با هر طرحی پردازش می‌شوند، حتی طرح آزمایشی: /subscription'),
'studioPageAiLeft': (
    '🤖 AI for audio this month: {left} of {limit} left',
    '🤖 ИИ для аудио в этом месяце: осталось {left} из {limit}',
    '🤖 IA para áudio neste mês: restam {left} de {limit}',
    '🤖 IA para audio este mes: quedan {left} de {limit}',
    '🤖 KI für Audio in diesem Monat: {left} von {limit} übrig',
    '🤖 AI לאודיו החודש: נותרו {left} מתוך {limit}',
    '🤖 هوش مصنوعی برای صدا در این ماه: {left} از {limit} مانده'),
'studioPageMinutesLeft': (
    '🗣 Podcasts: {left} of {limit} min left',
    '🗣 Подкасты: осталось {left} из {limit} мин',
    '🗣 Podcasts: restam {left} de {limit} min',
    '🗣 Pódcast: quedan {left} de {limit} min',
    '🗣 Podcasts: {left} von {limit} Min. übrig',
    '🗣 פודקאסטים: נותרו {left} מתוך {limit} דק׳',
    '🗣 پادکست‌ها: {left} از {limit} دقیقه مانده'),
'studioPagePaidOnly': (
    '🗣 Podcasts come with a paid plan: /subscription',
    '🗣 Подкасты – в оплаченном тарифе: /subscription',
    '🗣 Os podcasts vêm com um plano pago: /subscription',
    '🗣 Los pódcast vienen con un plan de pago: /subscription',
    '🗣 Podcasts gibt es mit einem bezahlten Tarif: /subscription',
    '🗣 פודקאסטים כלולים במסלול בתשלום: /subscription',
    '🗣 پادکست‌ها با طرح پولی می‌آیند: /subscription'),
# the details, in a collapsed quote
'studioPageVoiceDetails': (
    'Voice messages: up to 60 minutes and 20 MB each, 6 hours and 200 MB in a batch. Nothing is transcribed '
    'until you choose; a batch you do not start is deleted after 24 hours. When you start, the audio goes to '
    'AI services and is deleted after transcription; the text is yours only, for 7 days.',
    'Голосовые: до 60 минут и 20 МБ каждое, до 6 часов и 200 МБ в пачке. Пока вы не выберете, ничего не '
    'распознаётся; незапущенная пачка удаляется через 24 часа. При запуске аудио уходит ИИ-сервисам и '
    'удаляется после распознавания, текст доступен только вам 7 дней.',
    'Mensagens de voz: até 60 minutos e 20 MB cada, 6 horas e 200 MB por conjunto. Nada é transcrito antes '
    'da sua escolha; um conjunto não iniciado é apagado após 24 horas. Ao iniciar, o áudio vai para serviços '
    'de IA e é apagado após a transcrição; o texto fica só para você por 7 dias.',
    'Mensajes de voz: hasta 60 minutos y 20 MB cada uno, 6 horas y 200 MB por grupo. Nada se transcribe '
    'antes de que elijas; un grupo sin iniciar se borra a las 24 horas. Al iniciar, el audio va a servicios '
    'de IA y se borra tras la transcripción; el texto es solo tuyo durante 7 días.',
    'Sprachnachrichten: bis zu 60 Minuten und 20 MB je Nachricht, 6 Stunden und 200 MB pro Sammlung. Vor '
    'deiner Wahl wird nichts transkribiert; eine nicht gestartete Sammlung wird nach 24 Stunden gelöscht. '
    'Beim Start geht das Audio an KI-Dienste und wird nach der Transkription gelöscht; der Text ist 7 Tage '
    'lang nur für dich da.',
    'הודעות קוליות: עד 60 דקות ו-20 MB כל אחת, 6 שעות ו-200 MB לאוסף. שום דבר לא מתומלל לפני שתבחרו; '
    'אוסף שלא הופעל נמחק אחרי 24 שעות. בהפעלה האודיו נשלח לשירותי AI ונמחק אחרי התמלול; הטקסט זמין רק לכם '
    'למשך 7 ימים.',
    'پیام‌های صوتی: هر کدام تا 60 دقیقه و 20 MB، هر مجموعه تا 6 ساعت و 200 MB. پیش از انتخاب تو چیزی '
    'رونویسی نمی‌شود؛ مجموعهٔ شروع‌نشده پس از 24 ساعت پاک می‌شود. هنگام شروع، صدا به سرویس‌های هوش مصنوعی '
    'می‌رود و پس از رونویسی پاک می‌شود؛ متن تا 7 روز فقط برای خودت است.'),
'studioPageStudioDetails': (
    'Links and files: files up to {mb} MB; a summary takes one of your AI questions of the day. The text is '
    'kept for a day so the card\'s buttons work; Cancel deletes it at once.',
    'Ссылки и файлы: файлы до {mb} МБ, пересказ расходует один из вопросов ИИ на день. Текст хранится сутки, '
    'чтобы работали кнопки карточки; "Отмена" удаляет его сразу.',
    'Links e arquivos: arquivos de até {mb} MB; um resumo usa uma das suas perguntas de IA do dia. O texto '
    'fica guardado por um dia para os botões do cartão funcionarem; Cancelar o apaga na hora.',
    'Enlaces y archivos: archivos de hasta {mb} MB; un resumen usa una de tus preguntas de IA del día. El '
    'texto se guarda un día para que funcionen los botones de la tarjeta; Cancelar lo borra al momento.',
    'Links und Dateien: Dateien bis {mb} MB; eine Zusammenfassung zählt als eine deiner KI-Fragen des Tages. '
    'Der Text wird einen Tag aufbewahrt, damit die Knöpfe der Karte funktionieren; Abbrechen löscht ihn sofort.',
    'קישורים וקבצים: קבצים עד {mb} MB; סיכום משתמש באחת משאלות ה-AI שלכם להיום. הטקסט נשמר יום אחד כדי '
    'שכפתורי הכרטיס יעבדו; ביטול מוחק אותו מיד.',
    'لینک‌ها و فایل‌ها: فایل تا {mb} MB؛ هر خلاصه یکی از پرسش‌های هوش مصنوعی امروزت را مصرف می‌کند. متن یک '
    'روز نگه داشته می‌شود تا دکمه‌های کارت کار کنند؛ "لغو" آن را فوراً پاک می‌کند.'),
'studioPageAiSettings': ('⚙️ AI settings', '⚙️ Настройки ИИ', '⚙️ Configurações de IA', '⚙️ Ajustes de IA',
                         '⚙️ KI-Einstellungen', '⚙️ הגדרות AI', '⚙️ تنظیمات هوش مصنوعی'),
# /help: one paragraph, while AI is on
# a link or a file is read before its card comes: this line at once, then edited into the card
'studioReadingFile': ('⏳ Reading the file…', '⏳ Читаю файл…', '⏳ Lendo o arquivo…', '⏳ Leyendo el archivo…',
                      '⏳ Datei wird gelesen…', '⏳ קוראים את הקובץ…', '⏳ در حال خواندن فایل…'),
'studioOpeningLink': ('⏳ Opening the link…', '⏳ Открываю ссылку…', '⏳ Abrindo o link…', '⏳ Abriendo el enlace…',
                      '⏳ Link wird geöffnet…', '⏳ פותחים את הקישור…', '⏳ در حال باز کردن لینک…'),
'studioReadingRepo': ('⏳ Reading the repository…', '⏳ Читаю репозиторий…', '⏳ Lendo o repositório…',
                      '⏳ Leyendo el repositorio…', '⏳ Repository wird gelesen…', '⏳ קוראים את המאגר…',
                      '⏳ در حال خواندن مخزن…'),
# a card that leads nowhere (cancelled, unreadable, expired): the way to Studio and to the menu
'studioPageButton': ('🪄 Studio', '🪄 Студия', '🪄 Estúdio', '🪄 Estudio', '🪄 Studio', '🪄 סטודיו', '🪄 استودیو'),
# the example podcast (config.studio_example_audio): a button on the Studio page and on the offer, its caption
'studioExampleButton': ('🎧 Example podcast', '🎧 Пример подкаста', '🎧 Exemplo de podcast', '🎧 Ejemplo de pódcast',
                        '🎧 Beispiel-Podcast', '🎧 פודקאסט לדוגמה', '🎧 نمونه پادکست'),
'studioExampleCaption': (
    '🪄 A Studio example: two AI hosts talk the material over. Send a link to an article, a file or a GitHub '
    'repository, and you get an episode about it.',
    '🪄 Пример из Студии: два ИИ-ведущих обсуждают материал. Пришлите ссылку на статью, файл или репозиторий '
    'GitHub, и получится выпуск о нём.',
    '🪄 Um exemplo do Estúdio: dois apresentadores de IA conversam sobre o material. Envie o link de um artigo, '
    'um arquivo ou um repositório do GitHub e receba um episódio sobre ele.',
    '🪄 Un ejemplo del Estudio: dos presentadores de IA conversan sobre el material. Envía el enlace de un '
    'artículo, un archivo o un repositorio de GitHub y recibe un episodio sobre él.',
    '🪄 Ein Beispiel aus dem Studio: Zwei KI-Moderatoren sprechen über das Material. Schick einen Link zu einem '
    'Artikel, eine Datei oder ein GitHub-Repository, und du bekommst eine Folge darüber.',
    '🪄 דוגמה מהסטודיו: שני מנחים של בינה מלאכותית משוחחים על החומר. שלחו קישור למאמר, קובץ או מאגר GitHub, '
    'ותקבלו פרק עליו.',
    '🪄 نمونه‌ای از استودیو: دو مجری هوش مصنوعی درباره‌ی محتوا گفتگو می‌کنند. لینک یک مقاله، یک فایل یا مخزن '
    'GitHub بفرست تا قسمتی درباره‌اش بگیری.'),
'studioExampleGone': (
    'The example is not available right now.', 'Пример сейчас недоступен.', 'O exemplo não está disponível agora.',
    'El ejemplo no está disponible ahora.', 'Das Beispiel ist gerade nicht verfügbar.', 'הדוגמה לא זמינה כרגע.',
    'نمونه الان در دسترس نیست.'),
'studioExpired': (
    'This card is no longer active: its text is kept for a day. Send the link or the file again.',
    'Карточка устарела: текст хранится сутки. Пришлите ссылку или файл ещё раз.',
    'Este cartão expirou: o texto fica guardado por um dia. Envie o link ou o arquivo de novo.',
    'Esta tarjeta caducó: el texto se guarda un día. Envía el enlace o el archivo otra vez.',
    'Diese Karte ist abgelaufen: Der Text wird einen Tag aufbewahrt. Schick den Link oder die Datei noch einmal.',
    'הכרטיס הזה פג: הטקסט נשמר יום אחד. שלחו את הקישור או הקובץ שוב.',
    'این کارت منقضی شده است: متن یک روز نگه داشته می‌شود. لینک یا فایل را دوباره بفرست.'),
'helpStudio': (
    '🪄 Studio: send a voice message, a link to an article or a GitHub repository, or a PDF, DOCX, EPUB or '
    'TXT file, and the bot offers a summary, the full text or a podcast. More in the menu, "Studio".',
    '🪄 Студия: пришлите голосовое, ссылку на статью или репозиторий GitHub либо файл PDF, DOCX, EPUB, TXT, '
    'и бот предложит пересказ, полный текст или подкаст. Подробнее – в меню, кнопка "Студия".',
    '🪄 Estúdio: envie uma mensagem de voz, um link para um artigo ou um repositório do GitHub, ou um arquivo '
    'PDF, DOCX, EPUB ou TXT, e o bot oferece um resumo, o texto completo ou um podcast. Mais no menu, "Estúdio".',
    '🪄 Estudio: envía un mensaje de voz, un enlace a un artículo o a un repositorio de GitHub, o un archivo '
    'PDF, DOCX, EPUB o TXT, y el bot te ofrece un resumen, el texto completo o un pódcast. Más en el menú, '
    '"Estudio".',
    '🪄 Studio: schick eine Sprachnachricht, einen Link zu einem Artikel oder einem GitHub-Repository oder '
    'eine PDF-, DOCX-, EPUB- oder TXT-Datei, und der Bot bietet eine Zusammenfassung, den vollen Text oder '
    'einen Podcast an. Mehr im Menü, "Studio".',
    '🪄 סטודיו: שלחו הודעה קולית, קישור למאמר או למאגר GitHub, או קובץ PDF,‏ DOCX,‏ EPUB או TXT, '
    'והבוט יציע סיכום, את הטקסט המלא או פודקאסט. עוד בתפריט, "סטודיו".',
    '🪄 استودیو: یک پیام صوتی، لینک یک مقاله یا مخزن GitHub، یا فایل PDF، DOCX، EPUB یا TXT بفرست تا ربات '
    'خلاصه، متن کامل یا پادکست پیشنهاد دهد. بیشتر در منو، "استودیو".'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
