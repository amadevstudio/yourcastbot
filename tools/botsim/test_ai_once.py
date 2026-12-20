# -*- coding: utf-8 -*-
"""One episode's AI for Stars end to end in botsim (app/service/ai/once.py): a chat without a plan taps
Summary and hears this episode's summary and transcript for Stars first, every plan still under it; the
button opens a Stars invoice Telegram accepts, paying it goes through the bot's own pre-checkout and
payment handlers, the payment is credited once and the summary is queued at once (a status line replying
to the audio, made by the jobs process), the transcript of that episode is then the chat's too, the
worker asks no quota for its measured length, a second tap on the button charges nothing, and an
invoice whose price changed is refused before the money.

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_ai_once.py
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER = 8301
REF, REF2 = 'onceref000000001', 'onceref000000002'


def ok(step, label):
    assert not step.errors, step.errors
    print("ok  %s" % label)
    return step


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip ai once walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False, ai='fake')
    try:
        import config
        from app.jobs import ai_watcher
        from app.service.payment import starsPaymentModule as stars
        from db import ai, ai_once, tariff_rows

        user = sim.BotSim(user_id=USER, lang='en')
        ok(user.send('/start'), "a new user, no plan until a show of their own")
        ai.remember_episode(REF, 'https://cdn.example.com/once1.mp3', None, 'Episode Once', 'Sim Show', 1800)
        ai.remember_episode(REF2, 'https://cdn.example.com/once2.mp3', None, 'Episode Twice', 'Sim Show', 1800)
        audio = user.bot_message('audio', 'Episode Once')

        step = ok(user.tap_data(json.dumps({'tp': 'sum', 'r': REF}), message=audio), "Summary without a plan")
        offer = (step.new + step.edited)[-1]  # the plans' screen, drawn in place
        texts = offer.button_texts()
        assert texts[0].startswith('📝 This episode: summary + transcript'), texts
        assert any('Relay' in t for t in texts[1:]) and any('Bronze' in t for t in texts[1:]), texts
        assert 'Or just this episode' in offer.text, offer.text
        assert any(event[0] == 'ai_once_offer' for event in step.analytics), step.analytics
        print("ok  this episode first, every plan still under it, the offer counted")

        step = ok(user.tap('📝', offer), "the episode's button")
        invoice = step.new[-1]
        assert invoice.kind == 'invoice' and not step.unanswered_tap, invoice
        payload = json.loads(invoice.media['invoice']['payload'])
        assert payload['e'] == REF and payload['w'] == 's' and payload['a'] == audio.message_id, payload
        assert payload['b'] == config.ai_once_cents and len(invoice.media['invoice']['payload']) <= 128, payload
        print("ok  a Stars invoice for this episode, within Telegram's 128 bytes")

        step = ok(user.pay(), "paid through the bot's pre-checkout and payment handlers")
        assert not step.notes, step.notes
        status = [m for m in step.new if m.text == '📝 Summary: queued…']
        assert status and status[0].reply_to == audio.message_id, [m.text for m in step.new]
        print("ok  the summary is queued at once, a status line under the audio")
        charge = sim._state['tg'].payments[-1]['telegram_payment_charge_id']
        raw = json.dumps(payload, separators=(",", ":"))
        assert not stars.process_successful_payment(USER, 'XTR', payload['s'], raw, charge), "credited once"
        assert ai_once.bought(USER, REF) and not ai_once.bought(USER, REF2)
        assert not tariff_rows.ever_paid(USER), "no payment for a plan"
        print("ok  credited once, this episode only, no plan's rights")

        made = ok(user.run_ai(), "the jobs process")
        assert any(sim.FAKE_SUMMARY.splitlines()[0] in m.text for m in made.edited), [m.text for m in made.edited]
        print("ok  the status line turns into the summary")

        admit = ai_watcher.admission({'chat_id': USER, 'ref': REF, 'seconds': 0}, False)
        admit(5 * 3600)  # no quota: the episode is paid for whatever its length
        try:
            ai_watcher.admission({'chat_id': USER, 'ref': REF2, 'seconds': 0}, False)(3600)
            raise AssertionError("an episode not bought asks the quota")
        except Exception as e:
            assert type(e).__name__ == 'AudioRefused', e
        print("ok  the worker asks no quota for the bought episode's measured length, and does for another")

        step = ok(user.tap_data(json.dumps({'tp': 'trn', 'r': REF}), message=audio), "Transcript of it")
        assert step.new and step.new[-1].kind == 'document', [m.kind for m in step.new]
        print("ok  its transcript is the chat's too")

        again = ok(user.tap('📝', offer), "the button again")
        assert not any(m.kind == 'invoice' for m in again.new) and again.new, [m.kind for m in again.new]
        print("ok  paid before: the summary, no second invoice")

        other = user.bot_message('audio', 'Episode Twice')
        step = ok(user.tap_data(json.dumps({'tp': 'sum', 'r': REF2}), message=other), "another episode")
        ok(user.tap('📝', (step.new + step.edited)[-1]), "its invoice")
        saved = config.ai_once_cents
        config.ai_once_cents = saved + 10  # the price changed between the invoice and the payment
        try:
            step = user.pay()
        finally:
            config.ai_once_cents = saved
        assert any('refused the payment: Invalid payment offer' in note for note in step.notes), step.notes
        assert not ai_once.bought(USER, REF2), "nothing credited"
        print("ok  an invoice whose price changed is refused at the pre-checkout, before the money")
    finally:
        sim.shutdown()
    print("all ai once walk checks passed")


if __name__ == "__main__":
    main()
