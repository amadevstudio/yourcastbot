"""Why a Telegram channel cannot be connected (app/service/tg_channel.check)."""
LANGS = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
_COPY = {
'tgChannelNotChannel': (
    'This is not a channel. Only a Telegram channel can be connected',
    'Это не канал. Подключить можно только Telegram-канал',
    'Isto não é um canal. Só é possível conectar um canal do Telegram',
    'Esto no es un canal. Solo se puede conectar un canal de Telegram',
    'Das ist kein Kanal. Verbinden lässt sich nur ein Telegram-Kanal',
    'זה לא ערוץ. אפשר לחבר רק ערוץ טלגרם',
    'این کانال نیست. فقط کانال تلگرام را می‌توان وصل کرد'),
'tgChannelNotAdmin': (
    'Only an administrator of the channel can connect it. Ask its owner to make you an administrator',
    'Подключить канал может только его администратор. Попросите владельца сделать вас администратором',
    'Só um administrador do canal pode conectá-lo. Peça ao dono que torne você administrador',
    'Solo un administrador del canal puede conectarlo. Pide a su dueño que te haga administrador',
    'Nur ein Administrator des Kanals kann ihn verbinden. Bitte den Inhaber, dich zum Administrator zu machen',
    'רק מנהל של הערוץ יכול לחבר אותו. בקשו מהבעלים להפוך אתכם למנהלים',
    'فقط مدیر کانال می‌تواند آن را وصل کند. از مالک کانال بخواهید شما را مدیر کند'),
'tgChannelBotCantPost': (
    'The bot cannot post in this channel. Make it an administrator with the right to post messages',
    'Бот не может публиковать в этом канале. Сделайте его администратором с правом публикации сообщений',
    'O bot não pode publicar neste canal. Torne-o administrador com permissão para publicar mensagens',
    'El bot no puede publicar en este canal. Hazlo administrador con permiso para publicar mensajes',
    'Der Bot kann in diesem Kanal nicht posten. Mache ihn zum Administrator mit dem Recht, Nachrichten zu posten',
    'הבוט לא יכול לפרסם בערוץ הזה. הפכו אותו למנהל עם הרשאה לפרסם הודעות',
    'ربات نمی‌تواند در این کانال پست بگذارد. آن را مدیری با اجازهٔ ارسال پیام کنید'),
'tgChannelHeldByOther': (
    'This channel is already connected by another account',
    'Этот канал уже подключён другим аккаунтом',
    'Este canal já está conectado por outra conta',
    'Este canal ya está conectado por otra cuenta',
    'Dieser Kanal ist bereits mit einem anderen Konto verbunden',
    'הערוץ הזה כבר מחובר לחשבון אחר',
    'این کانال قبلاً با حساب دیگری وصل شده است'),
}
TRANSLATIONS = {key: {lang: {'ro_msg': text} for lang, text in zip(LANGS, texts)} for key, texts in _COPY.items()}
