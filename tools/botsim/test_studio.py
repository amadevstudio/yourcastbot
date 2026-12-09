# -*- coding: utf-8 -*-
"""A podcast from a file or a link, end to end in botsim (OpenRouter stubbed): a PDF from a chat
without a plan gets the card with the plans and their invoices; paying Relay through that invoice
(the bot's own pre-checkout and payment) makes the next card offer lengths with the minutes left; a
tap queues it, an old button does nothing, the jobs role's worker sends the audio replying to the
file and edits the card to ready; a link that is no feed opens its page's card; a photo is not taken,
a broken PDF is said.

Needs the bot's and botsim's requirements (and ffmpeg). Run from the repo root:
python tools/botsim/test_studio.py
"""
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER = 8301


def ok(step, label):
    assert not step.errors, step.errors
    print("ok  %s" % label)
    return step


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

    offer = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "a PDF from a chat without a plan")
    card = offer.new[-1]
    assert 'studio_file (stop)' in offer.handlers, offer.handlers
    assert 'A podcast from this file' in card.text and 'Fox notes' in card.text, card.text
    assert 'come with a paid plan' in card.text and 'Relay' in card.text, card.text
    assert [e for e, _, _ in offer.analytics] == ['studio_card'], offer.analytics
    print("ok  the card: the file's title, what each plan gives, every plan's invoice")

    invoice = ok(user.tap((0, 0), card), "the first plan's invoice from the card")
    ok(user.pay(), "paid through the bot's pre-checkout and payment handlers")
    level = studio_watcher.screens.minutes_of(3)
    assert level == config.studio_minutes_per_month[3]

    again = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "the same PDF once the plan is paid")
    card = again.new[-1]
    assert 'Left this month: 45 of 45 min' in card.text and '~5 min' in ' '.join(card.button_texts()), card.text
    print("ok  a paid plan: the lengths and the minutes left")

    queued = ok(user.tap('~5 min', card), "a length tapped")
    assert 'Queued' in queued.edited[-1].text and not queued.unanswered_tap, queued
    stale = user.tap('~5 min', card)
    assert any('out of date' in str(getattr(toast, 'text', toast)) for toast in stale.toasts), stale
    assert studio.used_seconds(USER) == 300, "an old button reserves nothing more"
    print("ok  the minutes reserved once, an old button does nothing")

    def work():
        job = studio.claim()
        assert job is not None
        studio_watcher.handle(job, None)
    made = ok(user._observe('studio worker', work), "the jobs role makes it")
    audio = [m for m in made.new if m.kind == 'audio']
    assert audio and 'Fox notes' in audio[0].text and 'Made by AI' in audio[0].text, made
    assert 'ready' in made.edited[-1].text, made.edited[-1].text
    assert studio.used_seconds(USER) < 300, "charged what it lasts"
    print("ok  the audio replies to the file, the card says ready, charged what it lasts")

    source.from_link = lambda url, session=None: source.Source(
        'link', url, 'An article about foxes', 'Foxes are clever. ' * 200)
    user.send('/menu')
    link = ok(user.send('https://example.com/foxes'), "a link that is no feed, from the menu (search)")
    assert any('A podcast from this page' in m.text and 'example.com' in m.text for m in link.new), link
    user.send('/menu')
    user.tap('Apple Podcasts, RSS')
    page = ok(user.send('https://example.com/foxes'), "the same link on the link page")
    assert any('A podcast from this page' in m.text for m in page.new) and \
        not any('does not match' in t for t in page.texts), page
    print("ok  a page's card for a link, from search and from the link page")
    source.from_link = lambda url, session=None: source.Source(
        'repo', 'https://github.com/acme/foxes', 'acme/foxes: Routes requests', 'def route(): pass\n' * 200)
    user.send('/menu')
    repo = ok(user.send('https://github.com/acme/foxes'), "a GitHub repository link")
    assert any('A podcast about this repository' in m.text and 'github.com/acme/foxes' in m.text for m in repo.new), repo
    print("ok  a repository's card")

    photo = ok(user.send_file('photo.jpg', b'\xff\xd8\xff', 'image/jpeg'), "a photo")
    assert 'studio_file (stop)' not in photo.handlers, photo.handlers
    broken = ok(user.send_file('broken.pdf', b'%PDF-1.4 garbage' * 40, 'application/pdf'), "a broken PDF")
    assert any('Could not read this file' in m.text for m in broken.new), broken
    print("ok  a photo is not taken, a broken PDF is said")
    print("all studio walk checks passed")


if __name__ == "__main__":
    main()
