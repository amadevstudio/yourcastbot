# -*- coding: utf-8 -*-
"""The bot end to end in botsim (README.md): a fresh database, no network, a canned AI.

A new user's /start (welcome screen, the welcome plan), the menu and its
settings, the storefront (Stars first, change-plan kept), an OPML file whose
feeds do not answer, the link page (Spotify, Apple, RSS), and a summary with a
question: what the user sees,
through the real handlers, dispatcher and database. Needs the bot's
requirements (skipped where they are not installed, as in CI).

Run from the repo root: python tools/botsim/test_botsim.py
"""
import json
import os
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

try:
    import telebot  # noqa: F401
    import telethon  # noqa: F401
    import tgsim  # noqa: F401  (tools/botsim/requirements.txt)
except ImportError as e:  # CI has no bot requirements
    print("skip botsim (%s)" % e.__class__.__name__)
    sys.exit(0)

from app.i18n.messages import get_message  # noqa: E402
from tools.botsim import sim  # noqa: E402

USER = 1001


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _db():
    return sqlite3.connect(sim._state['database'])


def own_show(user_id):
    """The chat subscribed to a show of its own: its pending trial starts (app/service/plan/trial.py)."""
    from app.service.plan import trial
    return trial.start(user_id, 1000 + user_id % 1000, sim._state['database'])


def test_start(user):
    step = user.send('/start')
    _assert(step.handlers[-1] == 'processor(start)' and len(step.new) == 2 and not step.edited
            and '14 days of Relay free' in step.new[0].text and 'Welcome to Yourcast!' in step.new[1].text,
            "/start: the welcome text stays, the welcome screen comes under it (it used to be edited into it)")
    intro = step.new[1]
    _assert(len(intro.text.split('\n\n')) >= 4 and 'search' in intro.button_texts()[0].lower()
            and 'Skip' in intro.button_texts()[-1] and not any('Next' in text for text in intro.button_texts()),
            "the first screen: the intro and how to begin at once, no step in between")
    _assert(not step.errors, "no error on the way")
    plan = _db().execute("SELECT ut.tariff_id, ut.time_left FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
                         "WHERE u.telegramId = ?", (USER,)).fetchone()
    _assert(plan is not None and plan[0] == 0, "no plan yet: the trial waits for a show of the chat's own")
    _assert(own_show(USER) == 14 * 24, "the first show of its own starts the welcome Relay")
    _assert(('new_user', ) == step.analytics[0][:1],
            "a newcomer's first /start reaches Amplitude as new_user (recorded, not sent)")

    subscriptions = "SELECT count(*) FROM user_channel_cs WHERE user_telegram_id = ?"
    before = _db().execute(subscriptions, (USER,)).fetchone()[0]
    picker = user.tap_data('{"tp": "wNext"}', intro)
    _assert(picker.handlers == ['action_processor(start, wNext)'] and picker.edited
            and not picker.errors and not picker.unanswered_tap and not picker.new
            and any('search' in text.lower() for text in picker.edited[0].button_texts())
            and _db().execute(subscriptions, (USER,)).fetchone()[0] == before,
            "Next of an older first screen still opens the picker without subscribing")
    intro = user.send('/start').new[-1]
    menu = user.tap('Skip', intro)
    _assert(menu.edited and any('Spotify, Apple, RSS' in text for text in menu.edited[0].button_texts()),
            "the menu replaces the welcome screen")
    settings = user.tap('Settings')
    _assert(settings.edited and len(settings.edited[0].buttons) >= 2, "settings: a list of sections")
    _assert(not menu.unanswered_tap and not settings.unanswered_tap,
            "a tap without a toast is answered when its handler is done (the button kept spinning)")


def test_command_without_chat(user):
    """Telethon can give us the chat id without the cached chat entity."""
    from app.repository.storage import storage
    from tools.botsim import fake_telegram

    user.send('/settings')
    event = fake_telegram.NewMessageEvent(user.user_id, user._user_message('/menu'), user.lang)
    event.chat = None
    step = user._run('/menu without a cached chat', event)
    _assert('processor(menu)' in step.handlers and step.new and storage.get_user_states(user.user_id) == ['menu'],
            "the command answers and resets this chat's navigation even without event.chat")


def test_text_is_a_search(user):
    """A podcast's name typed on the welcome screen or the menu is searched, not ignored."""
    user.send('/start')
    step = user.send('Some podcast')
    _assert(step.handlers[-1] == 'processor(search)' and step.new, "on the welcome screen a text is a search")
    user.send('/menu')
    step = user.send('Some podcast')
    _assert(step.handlers[-1] == 'processor(search)' and step.new, "on the menu too")
    from app.controller.builders import searchModule
    pasted = 'sample article ' * 200
    with patch.object(searchModule.catalog.requests, 'get') as get:
        with patch('app.service.studio.screens.enabled', return_value=True):
            user.send('/search')
            searchModule.storage.set_user_state_data(user.user_id, 'search', {'search': pasted})
            step = user.tap_data(json.dumps({'tp': 'search', 'p': 2}))
            _assert(not step.errors and not step.unanswered_tap and step.toasts
                    and step.toasts[0].text == get_message('searchTooLong', 'en'),
                    "a saved long search gets only the short prompt in its callback toast")
            user.send('/menu')
            step = user.send(pasted)
            _assert(not step.errors and any(get_message('searchTooLong', 'en') in t
                                            and get_message('studioHint', 'en') in t for t in step.texts),
                    "a pasted article gets a prompt for the title and a Studio hint, not a catalog error")
        with patch.object(searchModule.bot, 'answer_inline_query') as answer:
            searchModule.inline_podcast_searcher({'inline': SimpleNamespace(id='42', query='🎧' * 160)})
            answer.assert_called_once_with('42', [], cache_time=0, is_personal=True)
        get.assert_not_called()
        get.return_value.content = b'{"results":[]}'
        step = user.send('Книжный клуб 🎧')
        _assert(get.call_count == 3 and not step.errors and get_message('searchResultsNotFound', 'en') in step.texts,
                "a shorter title can be entered immediately")
    db = _db()
    channel = db.execute("INSERT INTO channels (name, rss_link) VALUES ('Some podcast', 'https://feed.example/s')"
                         ).lastrowid
    db.execute("INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?, ?, 1)", (USER, channel))
    db.commit()
    subscriptions = user.send('/subscriptions')
    step = user.send('Some podcast')
    _assert('processor(search)' not in step.handlers and 'processor(subs)' in step.handlers and subscriptions.new,
            "other screens keep their own input: a name typed on the subscriptions filters them")
    db.execute("DELETE FROM user_channel_cs WHERE channel_id = ?", (channel,))
    db.execute("DELETE FROM channels WHERE id = ?", (channel,))
    db.commit()
    db.close()


def test_storefront(user):
    step = user.send('/subscription')
    kinds = [json.loads(button['callback_data']).get('tp')
             for row in step.new[0].buttons for button in row if button.get('callback_data')]
    _assert(kinds[:4] == ['bs_recur', 'bs_once', 'bs_once', 'bs_trfs'],
            "/subscription: a subscription, a one-time payment, no card (the same page), change plan")
    step = user.tap('💳')
    once = [json.loads(button['callback_data']).get('tp')
            for row in step.edited[0].buttons for button in row if button.get('callback_data')]
    _assert(once[:2] == ['bs_stars', 'bs_cryptobot'], "one-time payment: Stars first, CryptoBot kept")


def test_cryptobot(user):
    """CryptoBot bills dollars, the coin is picked there: no rate (USDC had none and every amount failed)."""
    from app.service.payment import cryptoBotPaymentModule as crypto
    invoices = []

    class Api:
        def createInvoice(self, **params):
            invoices.append(params)
            return {'pay_url': 'https://t.me/CryptoBot?start=IV%d' % len(invoices)}
    saved = crypto.cryptoBotApi, crypto.CryptoBotApi
    crypto.cryptoBotApi = Api()
    crypto.CryptoBotApi = lambda *args: Api()
    try:
        user.send('/subscription')
        user.tap('💳')
        page = user.tap('Crypto Bot')
        data = [json.loads(button['callback_data']) for row in page.edited[0].buttons for button in row
                if button.get('callback_data')]
        plans = [d for d in data if d.get('tp') == 'bs_crbot_input' and d.get('pl')]
        _assert(len(plans) >= 2 and not any('asset' in d for d in data) and 'USDC' in page.edited[0].text,
                "CryptoBot: the plans at once, no coin to pick first (CryptoBot asks for it)")
        _assert(any(text == 'Another amount' for text in page.edited[0].button_texts())
                and data[-1].get('tp') == 'bck', "another amount, and Back")
        relay = next(d for d in plans if d['pl'] == 3)
        step = user.tap_data(json.dumps(relay))
        invoice = invoices[-1]
        _assert(invoice['currency_type'] == 'fiat' and invoice['fiat'] == 'USD' and invoice['amount'] == '5.00'
                and json.loads(invoice['payload']) == {'tgid': USER, 'amount': 500, 'v': 3, 'net': 'testnet'},
                "a plan's invoice: dollars, any coin, the plan in the payload")
        sent = (step.edited or step.new)[0]
        _assert('$5' in sent.text and sent.buttons[0][0].get('url', '').endswith('IV1') and not step.errors,
                "the invoice comes as a Pay button")
        user.tap_data(json.dumps({'tp': 'bs_crbot_input', 'v': 0.01, 'pl': 3}))
        _assert(invoices[-1]['amount'] == '5.00' and json.loads(invoices[-1]['payload'])['amount'] == 500,
                "a forged button's amount is not billed: a plan's invoice asks the plan's price")
        missing = user.tap_data(json.dumps({'tp': 'bs_crbot_input', 'v': 0.01, 'pl': 999}))
        _assert(len(invoices) == 2 and missing.toasts, "no such plan: no invoice")
        user.tap_data(json.dumps({'tp': 'bs_cryptobot'}))
        bundles = user.tap('Several months')
        page = (bundles.edited or bundles.new)[0]
        _assert('6 mo: $25.50, you save $4.50' in page.text and '⭐' not in page.text,
                "CryptoBot has every plan's prepaid months too, priced in dollars")
        six = next(json.loads(b['callback_data']) for row in page.buttons for b in row
                   if json.loads(b['callback_data']).get('pl') == 3 and json.loads(b['callback_data']).get('m') == 6)
        step = user.tap_data(json.dumps(six))
        _assert(invoices[-1]['amount'] == '25.50' and json.loads(invoices[-1]['payload'])
                == {'tgid': USER, 'amount': 3000, 'v': 3, 'm': 6, 'd': 15, 'net': 'testnet'},
                "6 months of Relay: 15% off charged, the full price credited, the terms in the payload")
        _assert('$30 to your balance for $25.50' in (step.edited or step.new)[0].text,
                "the invoice says what goes to the balance and what is paid")
        user.tap_data(json.dumps({'tp': 'bs_crbot_input', 'pl': 3, 'm': 6, 'd': 60}))
        _assert(json.loads(invoices[-1]['payload'])['d'] == 15, "the discount is the bundle's, not the button's")
        user.tap_data(json.dumps({'tp': 'bs_crbot_input'}))
        typed = user.send('3')
        _assert(invoices[-1]['amount'] == '3.00' and 'v' not in json.loads(invoices[-1]['payload'])
                and not typed.errors, "a typed amount is a top-up, no plan")
    finally:
        crypto.cryptoBotApi, crypto.CryptoBotApi = saved


def test_opml_offline(user):
    opml = (b'<opml version="2.0"><body>'
            b'<outline type="rss" text="Offline Show" xmlUrl="https://feeds.example.com/offline.xml"/>'
            b'</body></opml>')
    step = user.send_file('subs.opml', opml, 'text/x-opml')
    _assert(step.handlers == ['opml_file (stop)'], "an OPML file is read before the routes, and only there")
    _assert(any('Offline Show' in text for text in step.texts), "a feed that does not answer is named")
    _assert(any(text.endswith('1 of 1…') for text in step.texts),
            "the status line is edited to the full count (message_master's result is read right)")
    _assert(not step.errors, "and nothing breaks")
    other = user.send_file('photo.jpg', b'\xff\xd8\xff', 'image/jpeg')
    _assert('opml_file (stop)' not in other.handlers, "other documents are not taken for OPML")


def test_inline_audio_duration():
    from app.controller.builders import searchModule
    links = ['https://ivoox.com/story_mf_123_feed_1.mp3', 'https://other.example/story.mp3']
    records = {'links': links, 'guids': ['one', 'two'], 'title': ['First', 'Second'],
               'channelLink': 'https://example.com', 'chName': 'Show', 'durations': ['1:00:00'] * 2,
               'pubDates': ['2026-09-15T10:00:00'] * 2, 'pubDatesFormatted': ['2026-09-15'] * 2,
               'descrs': ['Story.'] * 2}
    with patch.object(searchModule, 'get_file_size_HTTP', return_value=2000000):
        cards = searchModule.construct_inline_podcast_searcher_records({'collectionId': 4321}, records, 2, 'en')
    first, second = [json.loads(card.to_json()) for card in cards]
    _assert('audio_duration' not in first and second['audio_duration'] == 3600
            and [first['audio_url'], second['audio_url']] == links,
            "inline audio: iVoox skips the feed duration, other hosts keep it, both links stay intact")


def test_inline_media_evidence():
    from lxml import etree
    from app.controller.builders import recsModule, searchModule
    from app.core.sender import send_record_helper
    from app.service.record import request
    channel = etree.fromstring(b"""<channel xmlns:m="http://search.yahoo.com/mrss/">
        <title>Show</title><link>https://show.example/</link>
        <item><title>First</title><guid>first</guid><pubDate>Tue, 29 Sep 2026 23:00:00 +0000</pubDate>
        <link>https://www.ivoox.com/story_rf_123_1.html</link>
        <enclosure url="https://www.ivoox.com/story_mf_123_feed_1.mp3"/></item>
        <item><title>Second</title><guid>second</guid><pubDate>Mon, 28 Sep 2026 23:00:00 +0000</pubDate>
        <link>https://show.example/second</link><enclosure url="https://cdn.example/episode.mp3"/>
        <m:group><m:content expression="sample" url="https://cdn.example/episode.mp3"/></m:group></item>
        </channel>""")
    records = recsModule.load_records_data(channel, take_file_links=True)
    for i, item in enumerate(channel.findall('item')):
        direct = request.collect_record_info(item.getchildren(), 'https://show.example/')
        assert direct['media'] == records['media'][i]

    def head(link, **options):
        if 'ivoox' in link:
            assert options['verify']
            options['on_resolved']('https://audio.ivoox.com/preview-1234567890_test-ivoox123.mp3?private=1')
        return {'Content-Type': 'audio/mpeg', 'Content-Length': '2000000'}

    with patch.object(send_record_helper.requester, 'get_headers', side_effect=head) as calls:
        cards = searchModule.construct_inline_podcast_searcher_records({'collectionId': 4321}, records, 2, 'es')
    captions = [json.loads(card.to_json())['caption'] for card in cards]
    _assert(calls.call_count == 2 and 'story_rf_123_1.html' in captions[0] and 'private' not in captions[0]
            and 'https://show.example/second' in captions[1]
            and all(c.count('Fragmento') == 1 and 'Abrir episodio' in c for c in captions),
            "inline and direct XML: verified iVoox, exact Media RSS, one caption line per item, no extra I/O")


def test_link_page(user):
    """The menu's link page takes any podcast link (it used to take three hosts only)."""
    from app.controller.builders import searchModule
    user.send('/menu')
    page = user.tap('Spotify, Apple, RSS')
    _assert(page.edited and 'Apple Podcasts' in page.edited[0].text and 'OPML' in page.edited[0].text,
            "the menu's long button opens the page: Spotify, Apple, RSS, the OPML import")
    _assert(any('Copy' in text for text in page.texts) and not any('castos' in text for text in page.texts),
            "it says how to get a link, no list of hosts")
    wrong = user.send('hello')
    _assert(wrong.handlers[-1] == 'processor(addBRss)' and any('does not match' in t for t in wrong.texts),
            "a text that is no link: said so")

    user.tap('Back')
    feed = user.send('https://feeds.example.com/offline.xml')
    _assert(feed.handlers[-1] == 'processor(addBRss)' and not any('does not match' in t for t in feed.texts)
            and feed.new and not feed.errors, "any RSS feed is taken (offline here: the podcast page says so)")

    sent, saved = [], searchModule.send_apple_episode_later
    searchModule.send_apple_episode_later = lambda link, chat_id, lang: sent.append((link, chat_id))
    try:
        user.tap('Back')
        user.send('https://podcasts.apple.com/us/podcast/a-show/id42?i=1000000000007')
        user.send('/menu')
        user.tap('Spotify, Apple, RSS')
        user.send('https://podcasts.apple.com/us/podcast/a-show/id42')
        user.send('/menu')
        user.send('https://podcasts.apple.com/gb/podcast/id43?i=9&ref=' + 'a' * 300)
    finally:
        searchModule.send_apple_episode_later = saved
    _assert([(link.show_id, link.episode_id, chat) for link, chat in sent] == [(42, 1000000000007, USER), (43, 9, USER)],
            "an Apple episode link sends its episode, from the page and from search; a show link does not")

    sent, saved = [], (searchModule.send_ivoox_episode_later, searchModule.ivoox.show_of_episode)
    searchModule.send_ivoox_episode_later = lambda page, episode, chat_id, lang: sent.append((page, episode, chat_id))
    searchModule.ivoox.show_of_episode = lambda episode: '1234567' if episode == '987654321' else None
    try:
        user.send('/menu')
        page = user.tap('Spotify, Apple, RSS')
        _assert(any('iVoox' in text for text in page.texts), "the link page names iVoox")
        show = user.send('https://www.ivoox.com/podcast-a-show_sq_f1234567_1.html')
        _assert(show.handlers[-1] == 'processor(addBRss)' and not any('does not match' in t for t in show.texts)
                and show.new and not show.errors and not sent, "an iVoox show's page opens the show, sends nothing")
        user.send('/menu')
        episode = user.send('https://www.ivoox.com/an-episode-audios-mp3_rf_987654321_1.html')
        _assert(episode.new and not episode.errors, "an iVoox episode link from search opens its show")
        user.send('/menu')
        user.tap('Spotify, Apple, RSS')
        lost = user.send('https://www.ivoox.com/unknown-audios-mp3_rf_111_1.html')
        _assert(any('does not match' in t for t in lost.texts), "an episode whose page names no show: said so")
    finally:
        searchModule.send_ivoox_episode_later, searchModule.ivoox.show_of_episode = saved
    _assert([(page.get('sId'), episode, chat) for page, episode, chat in sent]
            == [('https://www.ivoox.com/feed_fg_f1234567_filtro_1.xml', '987654321', USER)],
            "an iVoox episode link sends its episode from the show's feed")


def test_summary_and_question(user):
    from db import ai
    ai.remember_episode('simref0000000001', 'https://cdn.example.com/ep.mp3', None, 'Episode One', 'Sim Show',
                        1800)
    step = _ask_summary(user, 'simref0000000001')
    _assert(not step.new and step.edited[0].text == '📝 Summary: queued…',
            "Summary, Short: a status line at once (it takes minutes)")
    status = step.edited[0]
    again = _ask_summary(user, 'simref0000000001')
    _assert(not again.new and not user.api.messages[(USER, status.message_id)].deleted,
            "a second tap adds no second status line")
    made = user.run_ai()
    _assert(not made.new and len(made.edited) == 1 and made.edited[0].message_id == status.message_id
            and sim.FAKE_SUMMARY.splitlines()[0] in made.edited[0].text,
            "the jobs process turns the status line into the summary")
    _assert(any(button.get('text') for button in made.edited[0].buttons[0]), "with its Ask button")
    transcript = user.tap('Transcript', message=made.edited[0])
    _assert(transcript.handlers == ['action_processor(recs, trn)'] and len(transcript.new) == 1
            and transcript.new[0].kind == 'document' and 'Episode One' in transcript.new[0].text,
            "Transcript: the text the summary was made from, as a file")
    ask = user.tap('Ask', message=made.edited[0])
    _assert(ask.handlers == ['processor(ask)'] and ask.new, "Ask opens the question screen")
    answer = user.send('Who is the guest?')
    _assert(answer.handlers[-1] == 'processor(ask)' and any(sim.FAKE_ANSWER in text for text in answer.texts),
            "a text there is a question, answered")
    thinking = [method for method, params, _ in user.api.log if method == 'editMessageText'
                and sim.FAKE_ANSWER in str(params.get('text'))]
    _assert(len(answer.new) == 1 and thinking, "the answer is the 'Thinking…' line, edited")
    left = _db().execute("SELECT COUNT(*) FROM usage_events WHERE user_id = ? AND kind = 'ask'", (USER,)).fetchone()
    _assert(left[0] == 1, "and counted in the usage ledger")
    done = user.tap('Done')
    _assert(done.handlers == ['action_processor(ask, askDone)'] and done.new, "Done: the menu as a new message")
    again = user.send('Who is the guest?')
    _assert('processor(ask)' not in again.handlers, "after Done a text is no question")


def test_detailed_summary(user):
    """ "More detail" under a summary: the message becomes the detailed one, page by page, and back; what was being
    read stays while it is made and when it cannot be; /settings makes it the first one."""
    from db import ai
    ref = 'simref0000000007'
    ai.remember_episode(ref, 'https://cdn.example.com/ep7.mp3', None, 'Episode Seven', 'Sim Show', 1800)
    audio = user.bot_message('audio', 'Episode Seven')
    summary = lambda length='Short': _ask_summary(user, ref, length, audio)  # noqa: E731
    summary()
    short = user.run_ai().edited[0]
    gist = sim.FAKE_SUMMARY.splitlines()[0]
    asked = user.tap('More detail', message=short)
    _assert(not asked.new and len(asked.edited) == 1 and gist in asked.edited[0].text
            and 'Summary: queued…' in asked.edited[0].text and [b['text'] for r in asked.edited[0].buttons for b in r] == ['✖️ Cancel'],
            "More detail: the short summary stays, a line under it says the detailed one is on its way")
    copy = summary().edited[0]
    again = user.tap('More detail', message=copy)
    _assert(not again.new and not again.edited, "asked from another copy meanwhile: only said so")
    made = user.run_ai()
    long = made.edited[0]
    _assert(any('Writing the detailed summary' in str(params.get('text')) and gist in str(params.get('text'))
                for _, params, _ in user.api.log), "then that it is being written")
    labels = [button['text'] for row in long.buttons for button in row]
    _assert(not made.new and long.message_id == short.message_id and 'The episode at length' in long.text
            and 'point 15' not in long.text and labels[:2] == ['2/2 ❯', '📝 Shorter'] and len(long.text) <= 4096,
            "it turns into the detailed one, its first page")
    charged = [row[0] for row in _db().execute('SELECT seconds FROM ai_requests WHERE ref = ? ORDER BY id', (ref,))]
    _assert(len(charged) == 2 and charged[0] and not charged[1], "the same episode's audio is not charged twice")
    second = user.tap('2/2', message=long)
    _assert(not second.new and 'point 15' in second.edited[0].text and 'The episode at length' not in second.edited[0].text
            and [b['text'] for row in second.edited[0].buttons for b in row][0] == '❮ 1/2', "the second page, in place")
    back = user.tap('Shorter', message=second.edited[0])
    _assert(not back.new and gist in back.edited[0].text, "Shorter: the short one again")
    at_once = user.tap('More detail', message=back.edited[0])
    _assert(not at_once.new and 'The episode at length' in at_once.edited[0].text, "made once: at once the next time")
    _assert(not any(step.errors for step in (asked, made, second, back, at_once)), "Telegram took every one")

    user.send('/settings')
    user.tap('AI')
    turned = user.tap('Episode summary')
    _assert('📏 Episode summary · detailed' in [b['text'] for row in turned.edited[0].buttons for b in row],
            "Settings, AI: the length switches in place")
    first = user.tap_data(json.dumps({'tp': 'sum', 'r': ref}), message=audio)
    _assert('Which summary?' in first.new[0].text, "it is for those that come by themselves: Summary asks all the same")

    from app.jobs import ai_watcher
    from app.controller.builders import summaryModule
    from app.service.ai import quota
    other = 'simref0000000008'
    ai.remember_episode(other, 'https://cdn.example.com/ep8.mp3', None, 'Episode Eight', 'Sim Show', 1800)
    ai.save_summary(other, 'original', sim.FAKE_SUMMARY, 0.0)
    real, summaryModule._quota = summaryModule._quota, lambda chat_id, episode, redo=False: quota.Quota(False, 0, 0, 1800, 0)
    try:
        free = _ask_summary(user, other, 'Short', audio)
        offered = user.tap('More detail', message=free.edited[0])
        chosen = _ask_summary(user, other, 'Detailed', audio)
        never = 'simref0000000012'
        ai.remember_episode(never, 'https://cdn.example.com/ep12.mp3', None, 'Episode Twelve', 'Sim Show', 1800)
        nothing = user.tap_data(json.dumps({'tp': 'sum', 'r': never}), message=audio)
    finally:
        summaryModule._quota = real
    _assert(gist in free.edited[0].text and 'come with a plan' in offered.new[0].text and not offered.edited
            and 'come with a plan' in chosen.new[0].text,
            "no plan: the short one made already is free as before, the plans come at More detail and at Detailed")
    _assert('come with a plan' in str([m.text for m in nothing.new + nothing.edited]) and 'Which summary?' not in str(nothing.texts), "neither is made: the plans at once, no question")
    user.tap('Episode summary', message=turned.edited[0])
    said = ai_watcher.failure({'chat_id': USER, 'ref': other, 'lang': 'original+detailed', 'kind': 'summary',
                               'reply_to': 5, 'ui_lang': 'en'})
    _assert(gist in said['text'] and 'Could not make the detailed summary' in said['text']
            and said['reply_markup'][0][0]['text'] == '📖 More detail', "it could not be made: the short one stays, with its buttons")


def _ask_summary(user, ref, length='Short', message=None):
    """Summary under an episode, then which one: the step of the choice."""
    asked = user.tap_data(json.dumps({'tp': 'sum', 'r': ref}), message=message)
    return user.tap(length, message=asked.new[0])


def test_length_and_cancel(user):
    """Summary asks which one before anything is made; Cancel there, and under the status line until a model is asked."""
    from db import ai
    ref = 'simref0000000010'
    ai.remember_episode(ref, 'https://cdn.example.com/ep10.mp3', None, 'Episode Ten', 'Sim Show', 1800)
    audio = user.bot_message('audio', 'Episode Ten')
    labels = lambda message: [button['text'] for row in message.buttons or [] for button in row]  # noqa: E731
    gone = lambda message: user.api.messages[(USER, message.message_id)].deleted  # noqa: E731
    asked = user.tap_data(json.dumps({'tp': 'sum', 'r': ref}), message=audio)
    question = asked.new[0]
    _assert(labels(question) == ['Short', 'Detailed', '✖️ Cancel'] and 'Which summary?' in question.text
            and question.reply_to == audio.message_id and ai.request_progress(USER, ref, 'original') is None,
            "Summary: which one, and nothing is made yet")
    left = user.tap('Cancel', message=question)
    _assert(gone(question) and not left.new, "Cancel there: the question goes")

    line = _ask_summary(user, ref, 'Detailed', audio)
    _assert(not line.new and line.edited[0].text == '📝 Summary: queued…' and labels(line.edited[0]) == ['✖️ Cancel'],
            "Detailed: the question becomes the status line")
    cancelled = user.tap('Cancel', message=line.edited[0])
    _assert(cancelled.handlers == ['action_processor(recs, sumStop)'] and gone(line.edited[0]) and not cancelled.new
            and any('No AI hours' in str(toast) for toast in cancelled.toasts), "Cancel: the line goes, a toast says it cost nothing")
    _assert(not user.run_ai().edited and ai.summary(ref, 'original+detailed') is None, "and nothing is made")

    line = user.tap_data(json.dumps({'tp': 'trn', 'r': ref}), message=audio).new[0]
    _assert(labels(line) == ['✖️ Cancel'], "a transcript has no length to ask")
    user.tap('Cancel', message=line)
    _assert(gone(line), "and is cancelled as well")

    line = _ask_summary(user, ref, 'Detailed', audio).edited[0]
    again = _ask_summary(user, ref, 'Detailed', audio)
    _assert(not again.new and not again.edited and any('queued' in str(toast) for toast in again.toasts),
            "asked for twice: only said so, no second line")
    made = user.run_ai()
    _assert('The episode at length' in made.edited[0].text and made.edited[0].message_id == line.message_id
            and ai.summary(ref, 'original') is None, "the detailed one comes there, the short one was never made")
    ready = _ask_summary(user, ref, 'Detailed', audio)
    _assert(not ready.new and 'The episode at length' in ready.edited[0].text, "made once: at once after the choice")

    ref = 'simref0000000011'
    ai.remember_episode(ref, 'https://cdn.example.com/ep11.mp3', None, 'Episode Eleven', 'Sim Show', 1800)
    ai.enqueue(USER, ref, 'original', 1800, auto=True)
    line = _ask_summary(user, ref, 'Short', audio).edited[0]
    short = user.run_ai().edited[0]
    _assert(short.message_id == line.message_id and [row[0] for row in _db().execute(
        'SELECT seconds FROM ai_requests WHERE ref=?', (ref,))] != [], "one queued by itself comes where it was asked for")
    waiting = user.tap('More detail', message=short).edited[0]
    _assert(labels(waiting) == ['✖️ Cancel'], "More detail under it: Cancel while it waits")
    back = user.tap('Cancel', message=waiting)
    _assert(not back.new and labels(back.edited[0]) == labels(short) and back.edited[0].text == short.text,
            "Cancel: the short one again, with its buttons")

    waiting = user.tap('More detail', message=back.edited[0]).edited[0]
    ai.begin(ai.waiting(USER, waiting.message_id)['id'])
    late = user.tap('Cancel', message=waiting)
    _assert(not late.edited and any('Too late' in str(toast) for toast in late.toasts), "a model was asked: too late, said so")
    _assert('The episode at length' in user.run_ai().edited[0].text, "and it comes")
    _assert(not any(step.errors for step in (asked, left, cancelled, again, made, ready, back, late)), "Telegram took every one")


def test_redo(user):
    """A summary and a transcript made by older code have Redo: made anew, the old one there until the new one is."""
    from app.jobs import ai_watcher
    from app.service.ai import engines
    from db import ai
    ref = 'simref0000000009'
    ai.remember_episode(ref, 'https://cdn.example.com/ep9.mp3', None, 'Episode Nine', 'Sim Show', 1800)
    audio = user.bot_message('audio', 'Episode Nine')
    before = engines.CHANGED[engines.SUMMARY] - 1

    def age(table):
        connection = _db()
        with connection:
            connection.execute('UPDATE %s SET created_at=? WHERE ref=?' % table, (before, ref))
        connection.close()
    labels = lambda message: [button['text'] for row in message.buttons or [] for button in row]  # noqa: E731
    summary = lambda length='Short': _ask_summary(user, ref, length, audio)  # noqa: E731
    ai.save_transcript(ref, '[0:00] Hello.', 'whisper', 0.0, 1800)
    ai.save_summary(ref, 'original', 'The old summary.', 0.0)
    _assert('🔄 Redo' not in labels(summary().edited[0]), "made by today's code: no Redo")
    age('ai_summaries')
    old = summary().edited[0]
    _assert('The old summary.' in old.text and 'earlier version' in old.text and labels(old)[0] == '🔄 Redo',
            "made by older code: shown at once as before, says so, with Redo")
    asked = user.tap('Redo', message=old)
    _assert(not asked.new and 'The old summary.' in asked.edited[0].text and 'queued' in asked.edited[0].text
            and labels(asked.edited[0]) == ['✖️ Cancel'], "Redo: the old one stays, a line under it says the new one is on its way")
    said = ai_watcher.failure({'chat_id': USER, 'ref': ref, 'lang': 'original', 'kind': 'summary', 'reply_to': 5, 'ui_lang': 'en'})
    _assert('The old summary.' in said['text'] and 'the earlier one stays' in said['text']
            and said['reply_markup'][0][0]['text'] == '🔄 Redo', "it could not be made: the old one stays, with Redo")
    made = user.run_ai()
    gist = sim.FAKE_SUMMARY.splitlines()[0]
    _assert(not made.new and made.edited[0].message_id == old.message_id and gist in made.edited[0].text
            and '🔄 Redo' not in labels(made.edited[0]) and 'earlier version' not in made.edited[0].text,
            "the new one in its place, no Redo any more")
    charged = _db().execute('SELECT seconds FROM ai_requests WHERE ref=?', (ref,)).fetchall()
    _assert([row[0] for row in charged] == [0], "no hours, though this chat never paid for the audio")
    again = user.tap_data(json.dumps({'tp': 'sum', 'r': ref, 'v': -1, 'm': audio.message_id}), message=made.edited[0])
    _assert(gist in ai.summary(ref, 'original')['text'] and ai.request_progress(USER, ref, 'original') is None
            and not again.new, "Redo of a new one (an old message): just the new one, nothing is queued")

    transcript = lambda: user.tap_data(json.dumps({'tp': 'trn', 'r': ref}), message=audio)  # noqa: E731
    _assert('🔄 Redo' not in labels(transcript().new[0]), "a transcript of today's code: no Redo")
    ai.save_summary(ref, 'original', gist, 0.0)
    connection = _db()
    with connection:
        connection.execute('UPDATE ai_transcripts SET created_at=1 WHERE ref=?', (ref,))
    connection.close()
    _assert('🔄 Redo' not in labels(summary().edited[0]), "an old transcript does not make the summary old")
    file = transcript().new[0]
    _assert(labels(file) == ['🔄 Redo'] and 'takes AI hours' in (file.text or ''), "an old one: the file at once, says so, with Redo")
    asked = user.tap('Redo', message=file)
    _assert(len(asked.new) == 1 and 'Transcript' in asked.new[0].text and not asked.edited, "Redo: a status line, the old file stays")
    done = user.run_ai()
    _assert(len(done.new) == 1 and '🔄 Redo' not in labels(done.new[0]) and ai.transcript(ref)['created_at'] > before
            and ai.transcript(ref)['text'] != '[0:00] Hello.', "a new file, transcribed anew")
    last = _db().execute('SELECT seconds FROM ai_requests WHERE ref=? ORDER BY id DESC LIMIT 1', (ref,)).fetchone()[0]
    _assert(last > 0, "charged as a new transcript")


def test_transcript_alone(user):
    """Transcript under the audio, no summary first: a status line, then only the transcript as a file
    (no summary made); Summary after it is made from that transcript."""
    from db import ai
    ai.remember_episode('simref0000000005', 'https://cdn.example.com/ep5.mp3', None, 'Episode Five', 'Sim Show',
                        1800)
    audio = user.bot_message('audio', 'Episode Five')  # the audio the buttons are on
    step = user.tap_data(json.dumps({'tp': 'trn', 'r': 'simref0000000005'}), message=audio)
    _assert(step.handlers == ['action_processor(recs, trn)'] and len(step.new) == 1
            and step.new[0].text == '📥 Transcript: queued…' and step.new[0].reply_to == audio.message_id,
            "Transcript: a status line at once, under the audio")
    status = step.new[0]
    made = user.run_ai()
    files = [m for m in made.new if m.kind == 'document']
    _assert(len(files) == 1 and 'Episode Five' in files[0].text and not made.errors,
            "the jobs process sends the transcript as a file")
    _assert(user.api.messages[(USER, status.message_id)].deleted and not any(
        sim.FAKE_SUMMARY.splitlines()[0] in m.text for m in made.new + made.edited),
            "its status line goes, and no summary is made")
    _assert(ai.transcript('simref0000000005')['text'] == sim.FAKE_TRANSCRIPT, "the transcript is cached")
    again = user.tap_data(json.dumps({'tp': 'trn', 'r': 'simref0000000005'}), message=audio)
    _assert(len(again.new) == 1 and again.new[0].kind == 'document', "a second tap: the file at once")
    summary = _ask_summary(user, 'simref0000000005', message=audio)
    made = user.run_ai()
    _assert(summary.edited and any(sim.FAKE_SUMMARY.splitlines()[0] in m.text for m in made.edited),
            "Summary after it: made from that transcript")


def test_done_opens_podcast(user):
    """Done after questions about an episode of a known podcast: that podcast's page, Back to the menu."""
    from db import ai
    db = _db()
    channel = db.execute("INSERT INTO channels (name, rss_link) VALUES ('Sim Show', 'https://feed.example/rss')"
                         ).lastrowid
    db.commit()
    db.close()
    ai.remember_episode('simref0000000004', 'https://cdn.example.com/ep4.mp3', channel, 'Episode Four', 'Sim Show',
                        1800)
    step = _ask_summary(user, 'simref0000000004')
    made = user.run_ai()
    user.tap('Ask', message=made.edited[0])
    user.send('Who is the guest?')
    done = user.tap('Done')
    _assert(done.handlers == ['action_processor(ask, askDone)'] and done.new and not done.errors,
            "Done: the podcast page as a new message")
    from app.repository.storage import storage
    _assert(storage.get_user_states(USER)[-1] == 'podcast', "the chat is on the podcast page")
    back = user.tap('Back', message=done.new[-1])
    _assert(back.handlers == ['go_back'] and not back.errors and storage.get_user_states(USER)[-1] == 'menu',
            "Back on it: the menu")
    _assert(step.edited, "the summary was asked for")


def test_show_question(user):
    """Ask about the podcast: the page's button, a question, a text answer with a download button
    per episode it names and Back (every screen has one), Back to the page."""
    import xml.etree.ElementTree as ET
    from app.controller.builders import showAskModule
    from app.repository.storage import storage
    from app.service.ai import show_ask
    feed = ET.fromstring('<rss><channel><item><title>New one</title><guid>g2</guid>'
                         '<description>About guests.</description><enclosure url="https://cdn.example.com/2.mp3"/>'
                         '</item><item><title>Old one</title><guid>g1</guid>'
                         '<enclosure url="https://cdn.example.com/1.mp3"/></item></channel></rss>').find('channel')
    saved = showAskModule._context
    showAskModule._context = lambda podcast: show_ask.build(show_ask.feed_episodes(feed), [])
    try:
        user.send('/menu')
        storage.set_user_state_data(USER, 'podcast', {
            'id': None, 'service_id': '42', 'service_name': 'itunes', 'title': 'Sim Show', 'descr': 'About.',
            'imgUrl': None, 'recCount': 2, 'lastDate': '', 'subscribed': False, 'genres': []})
        storage.add_user_state(USER, 'podcast')
        opened = user.tap_data(json.dumps({'tp': show_ask.ACTION}))
        screen = (opened.new + opened.edited)[-1]
        _assert(opened.handlers == ['processor(showAsk)'] and 'Sim Show' in screen.text
                and screen.buttons[-1][0]['text'] == 'Back', "the question screen names the show and has Back")
        answer = user.send('What does the host ask guests?')
        reply = (answer.new + answer.edited)[-1]
        _assert(answer.handlers[-1] == 'processor(showAsk)' and '[1]' in reply.text and '[E1]' not in reply.text,
                "a text there is a question about the show, its labels as numbers")
        _assert([b['text'][:8] for row in reply.buttons for b in row] == ['⬇️ 1. Ne', '⬇️ 2. Ol', 'Back']
                and json.loads(reply.buttons[0][0]['callback_data'])['tp'] == 'rec',
                "a download button per episode it names, then Back")
        back = user.tap('Back', message=reply)
        _assert(back.handlers == ['go_back'] and any('Sim Show' in text for text in back.texts),
                "Back opens the podcast page")
        _assert(not (opened.errors or answer.errors or back.errors), "and nothing breaks")
    finally:
        showAskModule._context = saved


def test_show_notes(user):
    """Show notes under a brief episode: the feed's text as a quote replying to the audio."""
    from db import ai
    ai.remember_episode('simref0000000002', 'https://cdn.example.com/ep2.mp3', None, 'Episode Two', 'Sim Show',
                        600, descr='<p>Guests &amp; links: <a href="https://example.com">site</a></p>')
    step = user.tap_data(json.dumps({'tp': 'desc', 'r': 'simref0000000002'}))
    _assert(step.handlers == ['action_processor(recs, desc)'] and len(step.new) == 1
            and step.new[0].text.startswith('<blockquote expandable>') and 'Guests &amp; links' in step.new[0].text,
            "Show notes: the description as a collapsible quote")
    _assert(step.new[0].reply_to is not None, "a reply to the message the button is on (the audio)")
    ai.remember_episode('simref0000000003', 'https://cdn.example.com/ep3.mp3', None, 'Episode Three', 'Sim Show', 600)
    empty = user.tap_data(json.dumps({'tp': 'desc', 'r': 'simref0000000003'}))
    _assert(not empty.new and empty.toasts and empty.toasts[0].text, "no text: a toast, no empty message")
    _assert(not empty.refusals, "a tap answered by a toast is not answered again")


def _plan_row(user_id):
    return _db().execute("SELECT ut.tariff_id, ut.balance, ut.time_left FROM user_tariff_cs ut "
                         "JOIN users u ON u.id = ut.uid WHERE u.telegramId = ?", (user_id,)).fetchone()


def _callbacks(step):
    return [json.loads(button['callback_data']) for message in step.new + step.edited
            for row in message.buttons for button in row if button.get('callback_data')]


def test_downgrade_refund():
    """A cheaper plan or off is asked first (a trial's tap on Bronze was a switch at once and cost
    $1.86 to undo, with Back the only button); the move gives back half of the days left, only
    when the chat ever paid: the welcome trial's days must not become balance."""
    db = _db()
    bronze = db.execute("SELECT id FROM tariffs WHERE level = 1").fetchone()[0]
    relay = db.execute("SELECT id FROM tariffs WHERE level = 3").fetchone()[0]
    db.close()
    trial = sim.BotSim(2001, 'en')
    trial.send('/start')
    own_show(2001)
    before = _plan_row(2001)
    ask = trial.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': bronze}))
    _assert(_plan_row(2001) == before and 'Change plan: ' in ask.texts[0] and 'Going back to' in ask.texts[0]
            and 'comes back' not in ask.texts[0],
            "a cheaper plan is asked first: nothing changes yet, going back's price is said, no refund to a trial")
    _assert({'tp': 'bs_trf_ok', 'v': bronze, 'c': relay} in _callbacks(ask), "the yes names the plan it was asked from")
    trial.tap_data(json.dumps({'tp': 'bs_trf_ok', 'v': bronze, 'c': bronze}))
    _assert(_plan_row(2001) == before, "a yes asked from another plan asks again, it does not switch")
    trial.tap('Yes, change plan')
    after = _plan_row(2001)
    _assert(before[1] == 0 and after[0] == bronze and after[1] == 0,
            "the welcome trial moved to Bronze: the plan changes, no money appears")
    short = trial.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': relay}))
    _assert(_plan_row(2001)[0] == bronze and {'tp': 'bs_stars'} in _callbacks(short),
            "back to Relay without the money: the Stars page is a tap away, not a dead end")

    off = sim.BotSim(2003, 'en')
    off.send('/start')
    own_show(2003)
    ask = off.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': 0}))
    _assert(_plan_row(2003)[0] == relay and 'off?' in ask.texts[0], "turning the plan off is asked first too")
    off.tap('Turn off')
    _assert(tuple(_plan_row(2003)) == (0, 0, 0), "off: no plan and no days (they stayed and read '14 days left')")

    payer = sim.BotSim(2002, 'en')
    payer.send('/start')
    own_show(2002)
    db = _db()
    db.execute("INSERT INTO payment_history (user_id, service_type, invoice_id, status, amount, datetime) "
               "SELECT id, 'stars', 'sim-1', 'paid', 500, datetime('now') FROM users WHERE telegramId = 2002")
    db.commit()
    db.close()
    ask = payer.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': bronze}))
    _assert('comes back to your balance' in ask.texts[0], "a chat that paid is told what comes back")
    payer.tap('Yes, change plan')
    _assert(_plan_row(2002)[1] > 0, "a chat that paid still gets half of the days left back")


def _set_plan(user_id, tariff_id, balance, hours, notify):
    db = _db()
    db.execute("UPDATE user_tariff_cs SET tariff_id = ?, balance = ?, time_left = ?, notify_count = ? "
               "WHERE uid = (SELECT id FROM users WHERE telegramId = ?)", (tariff_id, balance, hours, notify, user_id))
    db.commit()
    db.close()


def _notify_left(user_id):
    return _db().execute("SELECT ut.notify_count FROM user_tariff_cs ut JOIN users u ON u.id = ut.uid "
                         "WHERE u.telegramId = ?", (user_id,)).fetchone()[0]


def test_inactive_plan_payment():
    import config
    from app.service.payment.paymentSafeModule import money_text
    db = _db()
    bronze, price = db.execute("SELECT id, price FROM tariffs WHERE level = 1").fetchone()
    db.close()
    user = sim.BotSim(2021, 'en')
    user.send('/subscription')
    user.tap('Change plan')
    first = user.tap('Bronze')
    invoice = {'tp': 'bs_stars_pay', 'v': bronze, 'from_level': 0}
    _assert(tuple(_plan_row(2021)) == (bronze, 0, 0) and 'Bronze' in first.texts[0]
            and get_message('tariffSuccessChanged', 'en') not in first.texts[0]
            and get_message('tariffActivatedNotEnoughMoney', 'en').format(missing=money_text(price)) in first.texts[0]
            and invoice in _callbacks(first) and {'tp': 'bs_once'} in _callbacks(first),
            "first choice: Bronze stays inactive, with the shortfall, its own invoice and other payment methods")
    once = user.tap('One-time payment')
    _assert({'tp': 'bs_cryptobot'} in _callbacks(once), "other payment methods are reachable")
    user.tap('Back')
    again = user.tap('Bronze')
    _assert(invoice in _callbacks(again), "the inactive plan still offers its invoice")
    user.tap('Top up with Telegram Stars')
    _set_plan(2021, bronze, price, 0, 0)
    back = user.tap('Back')
    _assert(not back.errors and {'tp': 'bs_trf_v', 'v': bronze} in _callbacks(back)
            and tuple(_plan_row(2021)) == (bronze, price, 0),
            "Back from Stars shows the list without spending newly available balance")
    _assert({'tp': 'bs_trfs'} in _callbacks(user.tap('Back')),
            "the next Back opens /subscription without repeating the plan list")
    user.tap('Change plan')
    _set_plan(2021, bronze, 0, 0, 0)
    user.tap('Bronze')
    user.tap('Bronze')
    paid = user.pay()
    _assert(not paid.errors and tuple(_plan_row(2021)) == (bronze, 0, config.tariff_period),
            "paying the Bronze invoice activates Bronze for a period")


def test_plan_switch_holes():
    """The change-plan page turns a plan on as the tick does: at balance >= price, for a full period with
    the plan's own deliveries; the plan already chosen with no days is turned on too; days on no plan
    are no days (no price difference for them)."""
    import config
    db = _db()
    bronze, silver, relay = (db.execute("SELECT id FROM tariffs WHERE level = ?", (level,)).fetchone()[0]
                             for level in (1, 2, 3))
    silver_price, silver_count = db.execute("SELECT price, notify_count FROM tariffs WHERE id = ?",
                                            (silver,)).fetchone()
    relay_price = db.execute("SELECT price FROM tariffs WHERE id = ?", (relay,)).fetchone()[0]
    db.close()
    user = sim.BotSim(2020, 'en')
    user.send('/start')
    _set_plan(2020, relay, relay_price, 0, 0)
    user.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': relay}))
    _assert(tuple(_plan_row(2020)) == (relay, 0, config.tariff_period),
            "the plan chosen, no days, exactly its price: on now (it said 'top up' and the tick turned it on)")
    _set_plan(2020, bronze, silver_price, 0, 0)
    user.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': silver}))
    _assert(tuple(_plan_row(2020)) == (silver, 0, config.tariff_period) and _notify_left(2020) == silver_count,
            "Bronze with no days to Silver, exactly its price: a period with Silver's own deliveries")
    _set_plan(2020, 0, relay_price, 336, -1)
    user.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': relay}))
    _assert(tuple(_plan_row(2020)) == (relay, 0, config.tariff_period),
            "no plan with days left on the row: Relay for its price and a period, no difference for those days")


def test_bundles():
    """Prepaid months of every plan on a page of their own (the Stars page and the one-time page lead
    there); leaving a plan before its months are used takes back the discount on the months left,
    once, and the question before says how much."""
    import datetime
    from app.service.payment import offers
    from app.service.payment.offers import charged_cents
    from db import payments
    db = _db()
    bronze, relay = (db.execute("SELECT id FROM tariffs WHERE level = ?", (level,)).fetchone()[0] for level in (1, 3))
    plans = [row[0] for row in db.execute("SELECT id FROM tariffs WHERE price > 0")]
    relay_price, bronze_price = (db.execute("SELECT price FROM tariffs WHERE id = ?", (t,)).fetchone()[0]
                                 for t in (relay, bronze))
    db.close()
    user = sim.BotSim(2030, 'en')
    user.send('/start')
    _set_plan(2030, 0, 0, 0, 0)
    step = user.tap_data(json.dumps({'tp': 'bs_stars'}))
    _assert({'tp': 'bs_long'} in _callbacks(step) and not any(c.get('m') for c in _callbacks(step)),
            "the Stars page: one button to the months")
    step = user.tap_data(json.dumps({'tp': 'bs_long'}))
    terms = {(c['v'], c['m']) for c in _callbacks(step) if c.get('m')}
    _assert(step.edited and not step.new and terms == {(t, m) for t in plans for m in (3, 6, 12)},
            "the months page: every plan's 3, 6 and 12 months, an edit of the screen")
    _assert(any('12' in text and '25%' in text for text in step.texts), "it says the terms")
    step = user.tap_data(json.dumps({'tp': 'bs_once'}))
    _assert({'tp': 'bs_long'} in _callbacks(step), "the one-time page leads there too")

    # Relay bought for 12 months 40 days ago: 10 months on the balance, $1.25 off each
    credited = 12 * relay_price
    charged = charged_cents(credited, dict(config_bundles())[12])
    _set_plan(2030, relay, 10 * relay_price, 400, -1)
    db = _db()
    payments.ensure_charged_column(db)
    db.execute("INSERT INTO payment_history (user_id, service_type, invoice_id, status, amount, charged, datetime) "
               "SELECT id, 'telegramStars', 'sim-bundle', 'paid', ?, ?, ? FROM users WHERE telegramId = 2030",
               (credited, charged, str(datetime.datetime.now() - datetime.timedelta(days=40))))
    db.commit()
    db.close()
    discount_back = 10 * (credited - charged) // 12
    ask = user.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': bronze}))
    _assert(any(('$%.2f' % (discount_back / 100)) in text for text in ask.texts),
            "the question names the discount that goes back")
    user.tap('Yes, change plan')
    refund = int(((400 - 1) / 720) * (relay_price - bronze_price) / 2)
    _assert(tuple(_plan_row(2030)) == (bronze, 10 * relay_price - discount_back + refund, 400),
            "Bronze: the balance loses the discount of the 10 months, gets half of the days' difference")
    _assert(offers.bundle_discount_back(2030, relay_price, 10 * relay_price)[0] == 0,
            "taken back once: going back to Relay and off again takes nothing")


def config_bundles():
    import config
    return config.prepay_bundles


def test_free_bronze_for_channels():
    """Bronze for subscribing to the owner's channels: the button on /subscription, the screen with the
    channel, "Check" (not subscribed: said; subscribed: Bronze on for a week, held by the hourly check),
    the status on /subscription, the pages that sell say a plan replaces it, the AI says it has none."""
    from app.service.plan import channels
    channels.save_settings(True, [{'id': -100501, 'title': 'Sim channel', 'url': 'https://t.me/simchannel'}],
                           sim._state['database'])
    db = _db()
    bronze = db.execute("SELECT id FROM tariffs WHERE level = 1").fetchone()[0]
    db.close()
    user = sim.BotSim(2010, 'en')
    user.send('/start')
    db = _db()
    db.execute("UPDATE user_tariff_cs SET time_left = 0 WHERE uid = (SELECT id FROM users WHERE telegramId = 2010)")
    db.commit()
    db.close()
    step = user.send('/subscription')
    _assert({'tp': channels.SCREEN} in _callbacks(step), "/subscription: the button while it is on")
    _assert(not any('?start=2010' in text for text in step.texts) and {'tp': 'bs_ref'} in _callbacks(step),
            "/subscription: the referral is a page of its own")
    step = user.tap_data(json.dumps({'tp': 'bs_ref'}))
    urls = [b.get('url') or '' for m in step.new + step.edited for row in m.buttons for b in row]
    _assert(step.edited and not step.new and any('?start=2010' in text for text in step.texts)
            and any(url.startswith('https://t.me/share/url') for url in urls), "the referral page: the link, share")
    step = user.tap_data(json.dumps({'tp': channels.SCREEN}))
    urls = [b.get('url') for m in step.new + step.edited for row in m.buttons for b in row]
    _assert('https://t.me/simchannel' in urls and {'tp': channels.CHECK_ACTION} in _callbacks(step)
            and any('end it at any time' in text for text in step.texts), "the screen: the channel, Check, the terms")
    step = user.tap_data(json.dumps({'tp': channels.CHECK_ACTION}))
    _assert(step.toasts and 'Not subscribed yet: Sim channel' in step.toasts[-1].text and _plan_row(2010)[2] == 0,
            "not subscribed: said, nothing on")
    user.tg.set_member(-100501, 2010, 'member')
    step = user.tap_data(json.dumps({'tp': channels.CHECK_ACTION}))
    _assert(any('Bronze is on' in text for text in step.texts) and _plan_row(2010)[0] == bronze
            and _plan_row(2010)[2] == 168 and not step.errors, "subscribed: Bronze on for a week")
    step = user.send('/subscription')
    renewal = get_message('not_enough_for_renewal', 'en').split('%')[0].strip()
    _assert(any('Bronze for channels is on' in text for text in step.texts)
            and not any(renewal in text for text in step.texts), "/subscription says it is on, no renewal or days")
    step = user.send('/menu')
    _assert(any('Bronze for channels is on' in text for text in step.texts)
            and not any(renewal in text for text in step.texts), "the menu too")
    step = user.tap_data(json.dumps({'tp': 'bs_stars'}))
    _assert(any('replaces it' in text for text in step.texts), "the Stars page: a plan bought replaces it")
    user.tap_data(json.dumps({'tp': 'bs_trf_v', 'v': 0}))
    _assert(_plan_row(2010)[0] == 0 and _plan_row(2010)[2] == 0, "Disable: no plan left, nothing the tick renews")


def test_connect_channel():
    """A chat connects only a channel it administers, where the bot may post, that nobody else holds,
    and only while its plan posts to channels (the button was hidden, the action did not ask)."""
    db = _db()
    relay = db.execute("SELECT id, level FROM tariffs WHERE channel_control = 1 ORDER BY level DESC").fetchone()
    db.close()
    owner, other, free = sim.BotSim(2030, 'en'), sim.BotSim(2031, 'en'), sim.BotSim(2032, 'en')
    for user in (owner, other, free):
        user.send('/start')
    db = _db()
    for chat in (2030, 2031):
        db.execute("UPDATE user_tariff_cs SET tariff_id = ?, time_left = 100, notify_count = -1 "
                   "WHERE uid = (SELECT id FROM users WHERE telegramId = ?)", (relay[0], chat))
    db.execute("UPDATE user_tariff_cs SET tariff_id = 0, time_left = 0 "
               "WHERE uid = (SELECT id FROM users WHERE telegramId = 2032)")
    db.commit()
    db.close()
    tg = owner.tg
    tg.channel(-100601, 'Someone else', username='someoneelse', creator=3030)
    tg.channel(-100602, 'Mine', username='minech', creator=2030)
    tg.channel(-100603, 'Bot reads only', username='readonly', creator=2030, bot='member')
    tg.group(-100604, 'A group', username='agroup', creator=2030)

    def connect(user, text):
        user.tap_data(json.dumps({'tp': 'addTgChannel', 'p': 1}))
        return user.send(text)

    def rows(chat):
        return [str(r[0]) for r in _db().execute("SELECT tg_id FROM tg_channels WHERE user_id = ?", (str(chat),))]

    step = connect(owner, '@someoneelse')
    _assert(any('Only an administrator' in text for text in step.texts) and rows(2030) == [],
            "another user's channel: refused, nothing stored")
    step = connect(owner, '@agroup')
    _assert(any('not a channel' in text for text in step.texts) and rows(2030) == [], "a group: refused")
    step = connect(owner, '@readonly')
    _assert(any('cannot post' in text for text in step.texts) and rows(2030) == [], "the bot cannot post: refused")
    step = connect(owner, '@minech')
    _assert(any('Mine' in text for text in step.texts) and rows(2030) == ['-100602'] and not step.errors,
            "the chat's own channel: connected by its numeric id")
    tg.set_member(-100602, 2031, 'administrator')
    step = connect(other, '@minech')
    _assert(any('another account' in text for text in step.texts) and rows(2031) == [],
            "a channel another chat holds: refused, even to its other admin")
    step = connect(free, '@minech')
    _assert(rows(2032) == [] and not step.errors, "no plan that posts to channels: nothing stored")


def test_action_validator(user):
    """action_processor runs the route/action validator before dispatching the action."""
    from app.routes.routes import RouteMap
    recs = RouteMap.ROUTES['recs']
    saved = recs.get('validator')
    checked = []
    recs['validator'] = lambda params: (checked.append(params['chat_id']) and False) or False
    try:
        step = user.tap_data(json.dumps({'tp': 'desc', 'r': 'simref0000000001'}))
        _assert(checked == [USER] and not step.new and not step.edited and not step.toasts,
                "action_processor refuses an action when its route validator rejects")
    finally:
        if saved is None:
            recs.pop('validator', None)
        else:
            recs['validator'] = saved


def main():
    sim.boot(network=False, ai='fake')
    try:
        user = sim.BotSim(USER, 'en')
        test_start(user)
        test_command_without_chat(user)
        test_text_is_a_search(user)
        test_storefront(user)
        test_cryptobot(user)
        test_opml_offline(user)
        test_inline_audio_duration()
        test_inline_media_evidence()
        test_link_page(user)
        test_summary_and_question(user)
        test_detailed_summary(user)
        test_redo(user)
        test_length_and_cancel(user)
        test_transcript_alone(user)
        test_done_opens_podcast(user)
        test_show_question(user)
        test_show_notes(user)
        test_downgrade_refund()
        test_inactive_plan_payment()
        test_plan_switch_holes()
        test_bundles()
        test_free_bronze_for_channels()
        test_connect_channel()
        test_action_validator(user)
    finally:
        sim.shutdown()
    print("all botsim checks passed")


if __name__ == '__main__':
    main()
