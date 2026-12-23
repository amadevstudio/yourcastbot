# The web app and Mini App

Podcasts from a browser and inside Telegram, with the chat's own subscriptions, plan and limits.
The API is Python in this repository (`app/web`, role `web`), the page is `web/` (React, Vite).

## See it on your machine

```sh
cd web && npm ci && npm run build && cd ..
python tools/webdemo.py                                # http://localhost:8766/
python tools/webdemo.py http://127.0.0.1:8770/listen   # another address, the same build
```

A fresh database, the real podcast catalog, made-up Telegram, Google and AI. Nothing reaches Telegram.
While the page is being changed: `python tools/webdemo.py` in one terminal, `cd web && npm run dev` in another
(sign-in goes through the first one's address).

## Turn it on

Off until `webBaseUrl` is set: no process, no button in the bot's menu, no build at a deploy.

1. **A host.** Point its DNS at the server. A host of its own (`listen.example.com`), not the admin's.
2. **nginx and the certificate:** `deploy/nginx-yourcast-web.conf.example`, its first lines say how.
3. **`constants.py`:** `webBaseUrl = 'https://listen.example.com'`.
4. **Telegram sign-in from a browser** (the Mini App works without it). @BotFather, the bot, Login Widget:
   switch to OpenID Connect; Allowed URLs: `https://listen.example.com` and
   `https://listen.example.com/api/auth/telegram/callback`. Its Client ID and Secret go to
   `webTelegramClientId`, `webTelegramClientSecret`.
5. **Google sign-in.** Cloud Console, Google Auth Platform, a client of type Web application; redirect URI
   `https://listen.example.com/api/auth/google/callback`; publish the app. Its values go to `webGoogleClientId`,
   `webGoogleClientSecret`.
6. **Deploy** (Actions, Run workflow, or the next push): it makes the user `yourcast-web`, builds the page and
   restarts the bot. The bot's menu gets
   "Open the player".

## Move it to another address

Change `webBaseUrl`, nginx's `server_name` and the two providers' addresses (steps 1-5), restart. Nothing is rebuilt
or renamed: the page takes its address from the server (`<base>`), and accounts are not tied to it. People sign in once
more: a cookie belongs to its host. A path works too: `https://example.com/listen`.

## Two addresses at once

Some networks do not open one name and open another. `webOtherUrls = ['https://second.example.com']` in `constants.py`:
the same app answers there too (its own nginx `server` and certificate; the same path). The bot's buttons name
`webBaseUrl`. Each address has its own cookies and takes writes of its own pages only; a browser's sign-in there needs
that address with the providers too (steps 4, 5). `webBrowserUrl` is the address /help gives for a browser: the one
where that sign-in is set. The bot's menu button "App" is set in @BotFather, not here.

## Safe to show

- The web process starts as root with the others and becomes `yourcast-web` before it answers (`app/web/sandbox.py`):
  it cannot read `constants.py` or write code; it does write the bot's database.
- nginx limits how often one address asks and how many connections it keeps, on top of the app's own limits.
- A host nginx does not know must open nothing, not the admin: `deploy/nginx-yourcast-default.conf.example`. Do this
  before a new name points at the server.
- Its log lines are in the supervisor's `out.log`, not in `log/`.

## The look

Colours, fonts, corners and sizes are in one file, `web/src/styles/tokens.css`; a test fails when another file names one.
