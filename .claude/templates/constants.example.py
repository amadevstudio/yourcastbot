# -*- coding: utf-8 -*-
"""Placeholder secrets used by dev sessions (Claude Code on the web).

The real ``constants.py`` is gitignored and lives only on the developer machine
and on the production server; see ``how-to.txt`` for the meaning of every value.
This template only exists so the project stays importable (``import config``
pulls this module in), which is what mypy and any script need. Nothing here is
a real credential and nothing here talks to Telegram: the bot must not be
started with these values.
"""

creatorId = 0
botId = 0
storageChatId = 0
trustRssPodcasts = True  # False: RSS-only podcasts go by URL only (never downloaded)
diagToken = ''  # read-only /api/diag token; empty = off
heartbeatUrl = ''  # dead man's switch ping (healthchecks.io), every minute; empty = off

donate_link = 'https://example.invalid/donate'
advertising_contact = '@example'

transmitterBotToken = ''

# Robokassa
payment_login = ''
payment_p1 = ''
payment_p2 = ''
payment_p1_test = ''
payment_p2_test = ''

# Telegram app credentials (Telethon).
# Left empty on purpose: agent/bot_telethon.py calls TelegramClient(...).start() at
# import time, so any module that pulls it in (app.routes.*, app.core.controller,
# app.jobs.podcastsUpdater, ...) would otherwise try to reach Telegram from the
# sandbox. Empty values make Telethon raise a ValueError immediately instead of
# hanging on connection retries; the other ~55 modules import fine.
app_api_id = 0
app_api_hash = ''

isServer = False
isUnderMaintenance = False
isTest = True

serverWorkDir = ''
serverToken = ''
serverBotName = 'yourcast_bot'
serverAgentId = 0
serverTransmitterChatId = ''
payment_log_path = ''

localWorkDir = ''
localToken = ''
localBotName = 'yourcast_local_bot'
localAgentId = 0
localTransmitterChatId = ''

testToken = ''
testBotName = 'yourcast_test_bot'

databaseName = 'yourcast.db'

noPhoto = ''

yandex_disk_mail = 'dev@example.invalid'
yandex_disk_backup_token = ''

special_paid_emails: list[str] = []

# AI summaries and questions: optional, off unless all three are set (OpenRouter ids)
openrouterApiKey = ''
openrouterModel = ''
openrouterTranscribeModel = ''
# better models for chats that paid (app/service/ai/paid_models.py), each optional:
# speech to text that labels speakers (e.g. 'x-ai/grok-stt-2.0'; a comma list or a list is a chain, config's
# fallbacks follow), and the summary/answer model
openrouterPaidTranscribeModel = ''
openrouterPaidModel = ''
# a podcast made from a link or a file (app/service/studio), optional: a text-to-speech id that voices a
# two-speaker dialogue (e.g. 'google/gemini-3.8-flash-tts') and its two voices, commas
openrouterTtsModel = ''
openrouterTtsVoices = 'Kore,Puck'
# optional: GitHub's API for repository links in the studio (no scopes needed; without it 60 requests an hour)
githubToken = ''

patreon_creator_access_token = ''

crypto_bot_api_key = ''
crypto_bot_api_key_test = ''

amplitude_analytics_api_key = ''

# the web app and Mini App (app/web, docs/web-app.md), optional: its address, the one place it is set; empty = off
webBaseUrl = ''
# sign-in from any browser, each optional: BotFather's Login Widget (OpenID Connect), Google's OAuth client
webTelegramClientId = ''
webTelegramClientSecret = ''
webGoogleClientId = ''
webGoogleClientSecret = ''
