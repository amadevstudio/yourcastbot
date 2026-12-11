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
    assert 'File' in card.text and 'Fox notes' in card.text and '45 on Relay' in card.text, card.text
    assert card.button_texts()[:3] == ['📝 Summary', '📄 Full text', '🎙 Podcast'], card.button_texts()
    assert [e for e, _, _ in offer.analytics] == ['studio_card'], offer.analytics
    print("ok  the card: the file's title, Summary, Full text, Podcast, what each plan gives")

    text = ok(user.tap('Full text', card), "Full text")
    assert any(m.kind == 'document' and 'Fox notes' in m.text for m in text.new), text
    summary = ok(user.tap('Summary', card), "Summary without a plan")
    assert any('AI summaries come with a plan' in m.text for m in summary.new), summary
    plans = ok(user.tap('Podcast', card), "Podcast without a plan")
    plans_message = plans.new[-1]
    assert 'Podcasts from links and files' in plans_message.text and 'Relay' in plans_message.button_texts()[0]
    print("ok  the full text for anyone; Summary and Podcast say what plan gives them")

    ok(user.tap((0, 0), plans_message), "Relay's invoice from the Podcast button")
    ok(user.pay(), "paid through the bot's pre-checkout and payment handlers")

    again = ok(user.send_file('notes.pdf', pdf, 'application/pdf'), "the same PDF once the plan is paid")
    card = again.new[-1]
    assert 'Podcast minutes left this month: 45 of 45' in card.text and '🎙 ~5 min' in card.button_texts(), card.text
    print("ok  a paid plan: the lengths and the minutes left")
    made = ok(user.tap('Summary', card), "Summary on a plan")
    assert any('Line 3 about foxes' in m.text for m in made.edited + made.new), made
    print("ok  the summary replies to the file")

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
    assert 'ready' in made.edited[-1].text and 'Summary' in ' '.join(made.edited[-1].button_texts()), made.edited[-1]
    used = studio.used_seconds(USER)
    assert used < 300, "charged what it lasts"
    print("ok  the audio replies to the file, the card says ready, charged what it lasts")

    third = ok(user.send_file('notes-copy.pdf', pdf, 'application/pdf'), "the same file uploaded again")
    cached = ok(user.tap('~5 min', third.new[-1]), "the same length")
    assert any(m.kind == 'audio' for m in cached.new) and 'ready' in cached.edited[-1].text, cached
    assert studio.used_seconds(USER) == used and studio.claim() is None, "no minutes, nothing queued"
    print("ok  the same text's podcast again: at once, no minutes")

    source.from_link = lambda url, session=None: source.Source(
        'link', url, 'An article about foxes', 'Foxes are clever. ' * 200)
    user.send('/menu')
    link = ok(user.send('https://example.com/foxes'), "a link that is no feed, from the menu (search)")
    assert any('Page' in m.text and 'example.com' in m.text for m in link.new), link
    user.send('/menu')
    user.tap('Apple Podcasts, RSS')
    page = ok(user.send('https://example.com/foxes'), "the same link on the link page")
    assert any('Page' in m.text and 'example.com' in m.text for m in page.new) and \
        not any('does not match' in t for t in page.texts), page
    print("ok  a page's card for a link, from search and from the link page")

    def unreadable(url, session=None):
        raise source.Unreadable(source.EMPTY if url.endswith('/short') else source.ACCESS_DENIED)

    source.from_link = unreadable
    user.send('/menu')
    short = ok(user.send('https://example.com/short'), "a page with too little text")
    assert len(short.new) == 1 and 'too little readable text' in short.new[0].text, short
    user.send('/menu')
    user.tap('Apple Podcasts, RSS')
    denied = ok(user.send('https://example.com/private'), "an inaccessible page on the link screen")
    assert len(denied.new) == 1 and 'denied access' in denied.new[0].text, denied
    again = ok(user.send('https://example.com/short'), "a second link from the same screen")
    assert len(again.new) == 1 and 'too little readable text' in again.new[0].text, again

    source.from_link = lambda url, session=None: source.Source(
        'repo', 'https://github.com/acme/foxes', 'acme/foxes: Routes requests', 'def route(): pass\n' * 200)
    user.send('/menu')
    repo = ok(user.send('https://github.com/acme/foxes'), "a GitHub repository link")
    assert any('GitHub repository' in m.text and 'github.com/acme/foxes' in m.text for m in repo.new), repo
    print("ok  a repository's card")

    photo = ok(user.send_file('photo.jpg', b'\xff\xd8\xff', 'image/jpeg'), "a photo")
    assert 'studio_file (stop)' not in photo.handlers, photo.handlers
    broken = ok(user.send_file('broken.pdf', b'%PDF-1.4 garbage' * 40, 'application/pdf'), "a broken PDF")
    assert any('Could not read this file' in m.text for m in broken.new), broken
    print("ok  a photo is not taken, a broken PDF is said")
    print("all studio walk checks passed")


if __name__ == "__main__":
    main()
