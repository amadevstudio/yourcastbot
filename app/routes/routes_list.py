from typing import Literal

AvailableRoutes = Literal[
    'start', 'privacy',
    'menu',
    'subs',
    'search',
    'podcast', 'recs',
    'ask', 'showAsk',
    'forYou', 'similar',
    'why',
    'another',
    'update',
    'donate',
    'botSub', 'bs_trfs', 'bs_trf_v', 'bs_patr', 'bs_patrem',
    'bs_cryptobot', 'bs_crbot_input',
    'bs_stars', 'bs_stars_pay', 'bs_pack', 'bs_stars_sub', 'bs_recur', 'bs_once', 'bs_chan', 'bs_ref', 'bs_long',
    'bs_robokassa', 'bs_robokassa_input',
    'help',
    'studio', 'voiceHelp',
    'setts', 'settsText', 'settsSum', 'settsRem',
    'addChByRss', 'addBRss',
    'MyTgChannels', 'addTgChannel', 'myTgChnlList', 'myTgChannel', 'myTgChSubs',
    'topGnrs', 'top_ch',

    # Admin commands
    'usersCount', 'admin_restartBot', 'addToBalance', 'cmd',

    'empty'
]


AvailableCommands = Literal[
    'start',
    'menu',
    'subscriptions',
    'search',
    'subscription', 'payment',
    'top',
    'my_tg_channels',
    'settings'
]


AvailableActions = Literal[
    'update',
    'subscription', 'notifications',
    'rate',
    'rec', 'nrec', 'sep', 'esub',
    'wNext', 'wPick', 'wSub',
    'sum', 'sumLangOrig', 'sumLangMine', 'aiLang', 'sumLen', 'sumAuto', 'aiPaid', 'askDone', 'desc', 'trn',
    'digestMute', 'digestToggle',
    'fyMore', 'fyHide',
    'episodeFormatBrief', 'episodeFormatRich', 'episodeFormatSeparate', 'episodeFormatCaption', 'episodeFormatMeta',
    'episodeFormatHint',
    'bs_patrupd',
    'bs_trf_ok',
    'bs_chan_ok',
    'myTgChDel', 'changeTgChActive', 'myTgChDel', 'myTgChSubChActive'
]
