# -*- coding: utf-8 -*-
"""A link or a file made into a summary, its full text or a podcast, end to end in botsim (OpenRouter
stubbed): a PDF from a chat without a plan gets the card with Summary, Full text and Podcast; the full text
comes as a file, Summary and Podcast say what plan gives them; paying Relay through the Podcast button's
invoice (the bot's own pre-checkout and payment) makes the next card offer lengths with the minutes left;
Summary replies with the summary; a length queues the podcast, an old button does nothing, the jobs role's
worker sends the audio replying to the file and edits the card to ready; the same file again gets that
audio at once and charges no minutes; a link that is no feed opens its page's card, a GitHub link its
repository's; a photo is not taken, a broken PDF is said.

Needs the bot's and botsim's requirements (and ffmpeg). Run from the repo root:
python tools/botsim/test_studio.py
"""
import json
import os
import shutil
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER = 8301


NAV = ['🪄 Studio', '❮❮ Go back to menu']


EXAMPLE_HOLDER = 3901  # another chat, where the example podcast is uploaded once to get a file_id


def first_text(message) -> str:
    """What the message said when it was sent (tgsim keeps the earlier versions)."""
    first = message.history[0] if message.history else message
    return first.text if hasattr(first, 'text') else first.get('text')


def repo_card_ref(message) -> str:
    data = json.loads(message.buttons[0][0]['callback_data'])
    return data['p'].split(':')[0]


def ok(step, label):
    assert not step.errors, step.errors
    print("ok  %s" % label)
    return step


def studio_payments(sim, pdf):
    from app.service.plan import channels, entitlements, trial
    from db import plan_grants

    def offer(user):
        card = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "PDF for Studio").new[-1]
        plans = ok(user.tap('Podcast', card), "Studio payment options").new[-1]
        buttons = {button['text']: json.loads(button['callback_data'])
                   for row in plans.buttons for button in row}
        assert buttons.pop('🎧 Example podcast') == {'tp': 'st', 'p': ':ex.o'}, "the example first"
        assert all(action['s'] == 'st' for action in buttons.values())
        assert {'bs_once', 'bs_trfs'} <= {action['tp'] for action in buttons.values()}
        return plans, {name: next(action for text, action in buttons.items() if name in text)
                       for name in ('Relay', 'Silver', 'Bronze')}

    user = sim.BotSim(USER + 1, 'en')
    ok(user.send('/start'), "a newcomer")
    assert trial.start(user.user_id, 1234)
    plans, actions = offer(user)
    assert 'Your current plan is <b>Relay</b>' in plans.text and 'remaining days' in plans.text
    assert actions['Relay']['tp'] == 'bs_stars_pay'
    assert all(actions[name]['tp'] == 'bs_trf_v' for name in ('Bronze', 'Silver'))
    ask = ok(user.tap('Bronze', plans), "switching from trial Relay to Bronze asks first")
    assert 'Going back to' in ask.texts[0] and not any(m.kind == 'invoice' for m in ask.new)
    confirmation = (ask.new + ask.edited)[-1].buttons[0][0]['callback_data']
    assert json.loads(confirmation)['from_level'] == 3 and len(confirmation.encode()) <= 64
    assert entitlements.of(user.user_id).purchase_level == 3
    changed = ok(user.tap('Yes, change plan'), "confirm Bronze")
    next_step = (changed.new + changed.edited)[-1]
    invoice = json.loads(next_step.buttons[0][0]['callback_data'])
    assert invoice['tp'] == 'bs_stars_pay' and invoice['v'] == actions['Bronze']['v']
    assert len(next_step.buttons[0][0]['callback_data'].encode()) <= 64
    assert entitlements.of(user.user_id).purchase_level == 1
    for old in (confirmation, json.dumps(actions['Silver']), json.dumps(actions['Relay'])):
        stale = ok(user.tap_data(old), "an old Studio button reopens the plan picker")
        assert not any(m.kind == 'invoice' for m in stale.new)
        choices = user.last(with_buttons=True).button_texts()
        assert all(any(name in label for label in choices) for name in ('Relay', 'Silver', 'Bronze'))
        assert entitlements.of(user.user_id).purchase_level == 1
    ok(user.tap_data(json.dumps(invoice)), "the invoice from the confirmed change")
    ok(user.pay(), "pay Bronze")
    rights = entitlements.of(user.user_id)
    assert rights.paid and rights.level == 1 and rights.get('studio_minutes') == 10

    holder = sim.BotSim(USER + 2, 'en')
    ok(holder.send('/start'), "a grant holder")
    assert plan_grants.start(holder.user_id, channels.KIND, channels.LEVEL) == plan_grants.STARTED
    plans, actions = offer(holder)
    assert all(action['tp'] == 'bs_stars_pay' for action in actions.values())
    ok(holder.tap('Silver', plans), "Silver's invoice under a grant")
    ok(holder.pay(), "buy Silver in place of the grant")
    assert entitlements.of(holder.user_id).purchase_level == 2


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip studio walk (%s)" % e.__class__.__name__)
        return
    if shutil.which('ffmpeg') is None:
        print("skip studio walk (no ffmpeg)")
        return
    sim.boot(network=False, ai='fake')
    import config
    from app.jobs import studio_watcher
    from app.service.ai import openrouter
    from app.service.studio import source, tts
    from app.service.studio.test_source import _pdf
    from db import studio

    openrouter.openrouter_api_key = 'sim-key'
    config.studio_tts_model, config.studio_voices = 'google/gemini-tts', ('Kore', 'Puck')
    config.ai_summary_model = config.ai_summary_model or 'sim/model'
    dialogue = '\n'.join('%s: Line %d about foxes and rivers.' % ('AB'[i % 2], i) for i in range(12))
    openrouter.post = lambda path, session=None, **kwargs: {
        'choices': [{'message': {'content': dialogue}, 'finish_reason': 'stop'}], 'usage': {'cost': 0.003}}
    openrouter.speech = lambda payload, session=None, timeout=None: (tts._silence_wav(0.4), 'audio/wav')

    pdf = _pdf(['Fox line %d about the river, the dog and the quiet bank today' % i for i in range(60)])
    user = sim.BotSim(user_id=USER, lang='en')
    ok(user.send('/start'), "start")
    ok(user.send('/menu'), "the menu")
    from agent.bot_telebot import bot
    example = bot.send_audio(EXAMPLE_HOLDER, ('example.wav', tts._silence_wav(0.4)), title='Example')
    config.studio_example_audio = {'en': example.audio.file_id}
    studio_page = ok(user.tap('🪄 Studio'), "the menu's Studio page without a plan").edited[-1]
    assert all(line in studio_page.text for line in ('🎙 Voice messages', '🔗 A link to an article',
                                                     '📦 A link to a GitHub repository', '📄 A PDF, DOCX'))
    assert 'The full text of links and files is free' in studio_page.text, studio_page.text
    print("ok  the Studio page: voice, links, GitHub, files; without a plan, what is free")
    heard = ok(user.tap('🎧 Example podcast', studio_page), "the example from the Studio page")
    assert [m.kind for m in heard.new] == ['audio'] and 'A Studio example' in heard.new[0].text, heard
    assert not heard.edited and ('studio_example', {'where': 'page', 'sent': True}) in \
        [(e, p) for e, _, p in heard.analytics], heard.analytics
    print("ok  the example podcast: Telegram's copy, an audio of its own, the page stays")

    offer = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "a PDF from a chat without a plan")
    card = offer.new[-1]
    assert 'studio_file (stop)' in offer.handlers, offer.handlers
    assert len(offer.new) == 1 and first_text(card) == '⏳ Reading the file…', \
        "a line at once, edited into the card: nothing new"
    assert 'File' in card.text and 'Fox notes' in card.text and '45 on Relay' in card.text, card.text
    assert card.button_texts()[:3] == ['📝 Summary', '📄 Full text', '🎙 Podcast'], card.button_texts()
    assert [e for e, _, _ in offer.analytics] == ['studio_card'], offer.analytics
    print("ok  the card: the file's title, Summary, Full text, Podcast, what each plan gives")

    text = ok(user.tap('Full text', card), "Full text")
    assert any(m.kind == 'document' and 'Fox notes' in m.text for m in text.new), text
    assert '🌐 Language: In the source language' in card.text and '🌐 Language' in card.button_texts(), card.text
    choice = ok(user.tap('🌐 Language', card), "the language, on the card itself")
    assert not choice.new and 'summaries and podcasts' in choice.edited[-1].text, choice
    back = ok(user.tap('Back', choice.edited[-1]), "back to the card")
    assert not back.new and back.edited[-1].button_texts()[:3] == card.button_texts()[:3], back
    summary = ok(user.tap('Summary', card), "Summary without AI")
    assert any('AI summaries come with a plan' in m.text for m in summary.new), summary
    plans = ok(user.tap('Podcast', card), "Podcast without a plan")
    plans_message = plans.new[-1]
    assert 'Podcasts from links and files' in plans_message.text and 'Relay' in plans_message.button_texts()[1]
    assert plans_message.button_texts()[0] == '🎧 Example podcast', plans_message.button_texts()
    heard = ok(user.tap('🎧 Example podcast', plans_message), "the example over the plans")
    assert [m.kind for m in heard.new] == ['audio'] and ('studio_example', {'where': 'offer', 'sent': True}) in \
        [(e, p) for e, _, p in heard.analytics], heard
    print("ok  the full text for anyone; Summary and Podcast say what plan gives them, the example first")

    ok(user.tap((1, 0), plans_message), "Relay's invoice from the Podcast button")
    ok(user.pay(), "paid through the bot's pre-checkout and payment handlers")

    again = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "the same PDF once the plan is paid")
    card = again.new[-1]
    from app.service.studio import screens
    short_minutes, long_minutes = screens.lengths(source.from_file(pdf, 'notes.pdf').text)
    short, long = f'~{short_minutes} min', f'~{long_minutes} min'
    assert 'Podcast minutes left this month: 45 of 45' in card.text and f'🎙 {short}' in card.button_texts(), card.text
    print("ok  a paid plan: the lengths and the minutes left")
    made = ok(user.tap('Summary', card), "Summary on a plan")
    assert any('Line 3 about foxes' in m.text for m in made.edited + made.new), made
    from app.service.studio import screens as studio_screens
    assert studio_screens.language_preference(USER) == 'original', "the first summary keeps the source's language"
    print("ok  the summary replies to the file")

    ok(user.send('/menu'), "leave the original card")
    queued = ok(user.tap(short, card), "a duration works from another route")
    assert not queued.new and 'Queued' in queued.edited[-1].text and not queued.unanswered_tap, queued
    assert queued.edited[-1].message_id == card.message_id, "the card itself says it is queued"
    busy = user.tap(long, card)
    assert any('being made' in str(getattr(toast, 'text', toast)) for toast in busy.toasts), busy
    assert studio.used_seconds(USER) == short_minutes * 60, "a second tap reserves nothing more"

    def work():
        job = studio.claim()
        assert job is not None
        studio_watcher.handle(job, None)
    made = ok(user._observe('studio worker', work), "the jobs role makes it")
    audio = [m for m in made.new if m.kind == 'audio']
    assert audio and 'Fox notes' in audio[0].text and 'Made by AI' in audio[0].text, made
    assert all(m.message_id == card.message_id for m in made.edited) and 'ready' in made.edited[-1].text, made
    assert f'🎙 {long}' in made.edited[-1].button_texts(), "the card is back: another length can be made"
    used = studio.used_seconds(USER)
    assert used < short_minutes * 60, "charged what it lasts"
    print("ok  the audio replies to the file, the card says how it goes and comes back")

    third = ok(user.send_file('notes-copy.pdf', pdf, 'application/pdf'), "the same file uploaded again")
    cached = ok(user.tap(short, third.new[-1]), "the same length")
    assert any(m.kind == 'audio' for m in cached.new) and not cached.edited, cached
    assert studio.used_seconds(USER) == used and studio.claim() is None, "no minutes, nothing queued"
    print("ok  the same text's podcast again: at once, no minutes")

    from app.service.ai import engines
    engines.CHANGED[engines.STUDIO_SUMMARY] = engines.CHANGED[engines.STUDIO_PODCAST] = time.time()
    old = ok(user.tap('Summary', third.new[-1]), "the summary made before the code changed").new[-1]
    assert 'earlier version' in old.text and old.button_texts() == ['🔄 Redo'], old
    anew = ok(user.tap('Redo', old), "made anew")
    assert not anew.new and anew.edited[-1].message_id == old.message_id and 'Line 3 about foxes' in anew.edited[-1].text \
        and 'earlier version' not in anew.edited[-1].text and not anew.edited[-1].button_texts(), anew
    old = [m for m in ok(user.tap(short, third.new[-1]), "the podcast made before").new if m.kind == 'audio'][-1]
    assert 'takes podcast minutes' in old.text and old.button_texts() == ['🔄 Redo'], old
    asked = ok(user.tap('Redo', old), "made anew too")
    assert len(asked.new) == 1 and 'Queued' in asked.new[0].text and studio.used_seconds(USER) == used + short_minutes * 60, asked
    made = ok(user._observe('studio worker', work), "the jobs role makes it")
    new = [m for m in made.new if m.kind == 'audio']
    assert new and not new[0].button_texts() and all(m.message_id == asked.new[0].message_id for m in made.edited), made
    replay = ok(user.tap(short, third.new[-1]), "the new one is the one kept")
    assert not [m for m in replay.new if m.kind == 'audio'][-1].button_texts() and studio.claim() is None, replay
    engines.CHANGED[engines.STUDIO_SUMMARY] = engines.CHANGED[engines.STUDIO_PODCAST] = None
    print("ok  a summary and a podcast made by older code: shown as they are, made anew by Redo")

    settings = ok(user.send('/settings'), "the language of links and files is in /settings, AI")
    ai_page = ok(user.tap('🤖 AI', settings.new[-1]), "the AI page")
    assert not ai_page.new, ai_page
    switched = ok(user.tap('🔗 Links and files · original language', ai_page.edited[-1]), "switch it")
    assert not switched.new and screens.language_preference(USER) == 'mine', switched
    next_episode = ok(user.tap(long, card), "the same card starts another length")
    assert not next_episode.new and 'Queued' in next_episode.edited[-1].text, next_episode
    job = studio.claim()
    assert job['lang'] == 'en' and job['minutes'] == long_minutes and job['card_message'] == card.message_id
    studio.finish(job['id'], 60, 0)

    source.from_link = lambda url, session=None: source.Source(
        'link', url, 'An article about foxes', 'Foxes are clever. ' * 200)
    user.send('/menu')
    link = ok(user.send('https://example.com/foxes?ref=' + 'a' * 300), "a long link from the menu (search)")
    assert any('Page' in m.text and 'example.com' in m.text for m in link.new), link
    user.send('/menu')
    user.tap('Spotify, Apple, RSS')
    page = ok(user.send('https://example.com/foxes'), "the same link on the link page")
    assert any('Page' in m.text and 'example.com' in m.text for m in page.new) and \
        not any('does not match' in t for t in page.texts), page
    user.send('/menu')
    studio_page = ok(user.tap('🪄 Studio'), "the Studio page on a paid plan").edited[-1]
    assert '🗣 Podcasts:' in studio_page.text and 'of 45 min left' in studio_page.text, studio_page.text
    on_page = ok(user.send('https://example.com/foxes'), "the same link on the Studio page")
    assert any('Page' in m.text and 'example.com' in m.text for m in on_page.new), on_page
    user.send('/menu')
    ok(user.tap_data(json.dumps({'tp': 'voiceHelp'})), "Studio from an old menu's voice button")
    legacy = ok(user.send('https://example.com/foxes'), "the same link after the old voice button")
    assert any('Page' in m.text and 'example.com' in m.text for m in legacy.new), legacy
    print("ok  a page's card for a link, from search, the link page and the Studio page")

    def unreadable(url, session=None):
        raise source.Unreadable(source.EMPTY if url.endswith('/short') else source.ACCESS_DENIED)

    source.from_link = unreadable
    user.send('/menu')
    short_page = ok(user.send('https://example.com/short'), "a page with too little text")
    assert len(short_page.new) == 1 and 'too little readable text' in short_page.new[0].text, short_page
    assert first_text(short_page.new[0]) == '⏳ Opening the link…', "the link's line is edited into why not"
    assert short_page.new[0].button_texts() == NAV, "an error leads on: Studio and the menu"
    lead = ok(user.tap('🪄 Studio', short_page.new[0]), "Studio from the error")
    assert not lead.new and user.last().button_texts() == ['🎧 Example podcast', '⚙️ AI settings', 'Back'], \
        "the page, in place"
    lead = ok(user.tap('⚙️ AI settings'), "AI settings from that page")
    assert not lead.new and lead.edited[-1].message_id == short_page.new[0].message_id, \
        "route taps edit the message that became the screen"
    ok(user.tap('Back'), "back to Studio")
    assert user.last().button_texts() == ['🎧 Example podcast', '⚙️ AI settings', 'Back']
    user.send('/menu')
    user.tap('Spotify, Apple, RSS')
    denied = ok(user.send('https://example.com/private'), "an inaccessible page on the link screen")
    assert len(denied.new) == 1 and 'denied access' in denied.new[0].text, denied
    again = ok(user.send('https://example.com/short'), "a second link from the same screen")
    assert len(again.new) == 1 and 'too little readable text' in again.new[0].text, again

    source.from_link = lambda url, session=None: source.Source(
        'repo', 'https://github.com/acme/foxes', 'acme/foxes: Routes requests', 'def route(): pass\n' * 200)
    user.send('/menu')
    repo = ok(user.send('https://github.com/acme/foxes'), "a GitHub repository link")
    assert any('GitHub repository' in m.text and 'github.com/acme/foxes' in m.text for m in repo.new), repo
    repo_card = repo.new[-1]
    assert first_text(repo_card) == '⏳ Reading the repository…', "a repository's own line"
    print("ok  a repository's card")

    cancelled = ok(user.tap('Cancel', repo_card), "Cancel")
    assert not cancelled.new and 'Cancelled' in cancelled.edited[-1].text, cancelled
    assert cancelled.edited[-1].button_texts() == NAV, "after Cancel: Studio and the menu, not a dead end"
    menu = ok(user.tap('Go back to menu', cancelled.edited[-1]), "the menu from a cancelled card")
    assert not menu.new and any('Studio' in t for t in user.last().button_texts()), "the menu, in place"
    stale = ok(user.tap_data(json.dumps({'tp': 'st', 'p': repo_card_ref(repo_card) + ':s'}), message=repo_card),
               "an old button of the cancelled card")
    assert not stale.new and 'no longer active' in user.last().text and user.last().button_texts() == NAV
    print("ok  Cancel and an old card lead on: Studio and the menu, drawn on the card")

    photo = ok(user.send_file('photo.jpg', b'\xff\xd8\xff', 'image/jpeg'), "a photo")
    assert 'studio_file (stop)' not in photo.handlers, photo.handlers
    broken = ok(user.send_file('broken.pdf', b'%PDF-1.4 garbage' * 40, 'application/pdf'), "a broken PDF")
    assert any('Could not read this file' in m.text for m in broken.new), broken
    print("ok  a photo is not taken, a broken PDF is said")

    # The podcast made above is cached in the source language. Exhaust this chat's
    # generation allowance with another completed job, without spending on a model.
    screens.remember_language(USER, 'original')
    limit = 45 * 60
    remaining = limit - studio.used_seconds(USER)
    filler = studio.create_draft(USER, 'file', 'quota.txt', 'Quota fixture', 'Already used minutes')
    assert studio.start(filler, USER, (remaining + 59) // 60, limit + 59)[0] == studio.STARTED
    filler_job = studio.claim()
    assert filler_job is not None
    studio.finish(filler_job['id'], remaining, 0)

    reupload = ok(user.send_file('notes-again.pdf', pdf, 'application/pdf'), "same PDF after spending every minute")
    reupload_card = reupload.new[-1]
    assert 'Podcast minutes left this month: 0 of 45' in reupload_card.text, reupload_card.text
    assert f'🎙 {short}' in reupload_card.button_texts(), reupload_card.button_texts()
    assert f'🎙 {long}' not in reupload_card.button_texts(), reupload_card.button_texts()
    replay = ok(user.tap(short, reupload_card), "play the cached duration with zero minutes left")
    assert any(m.kind == 'audio' for m in replay.new), replay
    assert studio.used_seconds(USER) == limit and studio.claim() is None, "no charge and no queued job"
    studio_payments(sim, pdf)
    print("all studio walk checks passed")


if __name__ == "__main__":
    main()
