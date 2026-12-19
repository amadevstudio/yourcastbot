#!/usr/bin/env python3

# ATTENTION!
# visudo
# add to the end:
# nobody ALL = NOPASSWD: /home/yourcast/yourcast/scripts/cryptoBot.py
# or www-data ALL =(root) NOPASSWD: *same path*
# sudo chmod u+x /home/yourcast/yourcast/scripts/cryptoBot.py

from telethon.tl.custom import Button

import json
import base64

import os
import sys
# bot_path = os.getcwd().split('/yourcast')[0]
# bot_path = '/home/yourcast/yourcast'
# bot_path = '/home/kinton/Projects/Telegram/yourcast/bot'

bot_path = str(sys.argv[1])

sys.path.insert(1, bot_path)
os.chdir(bot_path)

# import storage
import config

# from mainf import formatRssLastDate, user_language as user_language_processor
from app.i18n.messages import get_message

from lib.api.payment.cryptoBotApi import CryptoBotApi
from app.service.payment.paymentSafeModule import get_tariff_info_message, decode_tariff, award_referrer_for_payment
from app.service import analytics_events
from scripts.payment.webhook_input import crypto_invoice, crypto_net, crypto_paid_cents
from scripts.payment.credit import credit_once, notify, payment_log_path as _dated_log, telegram_bot
from app.service.payment import purchase

# TODO: refactor the file, make some tests

# the body and the headers, base64: on stdin from the admin process (webhooks.py; argv has a
# size limit and is visible to every local user in the process list), or as argv[2:4]
if len(sys.argv) > 3:
	paramsString = base64.b64decode(sys.argv[2]).decode('utf-8')
	headersString = base64.b64decode(sys.argv[3]).decode('utf-8')
else:
	_lines = sys.stdin.read().split('\n') + ['', '']
	paramsString = base64.b64decode(_lines[0]).decode('utf-8')
	headersString = base64.b64decode(_lines[1]).decode('utf-8')

payment_log_path = _dated_log()  # a script runs for one request: today's file

isOk = False
output = ""

# !!!
# Точка входа
def income_processing():
	async def send_to_creator(message):
		await bot.send_message(config.creatorId, message, parse_mode='html')

	async def error_to_user(tgid, language_code):
		message = get_message('error', language_code)
		await bot.send_message(int(tgid), message, parse_mode='html')

	async def send_to_user(
		tgid, result, current_tariff, current_subscription, language_code):

		tariff_str = decode_tariff(current_tariff['level'], language_code)
		tariff_info_message = get_tariff_info_message(
			tariff_str, current_subscription['balance'],
			current_tariff['price'], current_subscription['time_left'],
			current_subscription['notify_count'], language_code)
		buttons = [
			Button.inline(
				get_message('tariffs', language_code), b'{\"tp\": \"bs_trfs\"}'),
			Button.inline(
				get_message('goBackMenu', language_code), b'{\"tp\": \"menu\"}')
		]
		# деньги пришли, подпишитесь
		if result == 0:
			message = get_message('money_came', language_code) \
				+ " " + get_message('subscribe_now', language_code) \
				+ "\n\n" + tariff_info_message
		# деньги пришли, осталось до конца х дней, хватает для продления?
		elif result == 1:
			if current_subscription['balance'] >= current_tariff['price']:  # the tick renews at >=
				prolongation = get_message('enough_to_prolongation', language_code)
			else:
				prolongation = get_message('not_enough_to_prolongation', language_code)
			message = get_message('money_came', language_code) \
				+ "\n" + prolongation \
				+ "\n\n" + tariff_info_message
		# деньги пришли, тариф продлен
		elif result == 2:
			message = get_message('money_came', language_code) \
				+ " " + get_message('tariff_prolonged', language_code) \
				+ "\n\n" + tariff_info_message
		# деньги пришли, не хватает на продление
		elif result == 3:
			message = get_message('money_came', language_code) \
				+ " " + get_message('not_enough_to_prolongation', language_code) \
				+ "\n\n" + tariff_info_message
		else:
			message = get_message('money_came', language_code)

		message = await bot.send_message(int(tgid), message, buttons=buttons, parse_mode='html')

		# storage.clear_user_storage(tgid)
		# storage.add_user_state(tgid, "menu")
		# storage.add_user_state(tgid, "bot_sub")
		# storage.add_user_state(tgid, "cryptobot_bot_sub")
		#
		# storage.del_user_resend_flag(tgid)
		# storage.set_user_last_text(tgid, message.id)

	async def notify_refer(refer_id, message):
		message = message.replace('*', '**')  # bold in telethon's markdown
		message = await bot.send_message(int(refer_id), message, parse_mode='html')
		# storage.del_user_resend_flag(refer_id)
		# storage.set_user_last_text(refer_id, message.id)

	try:
		parsed = crypto_invoice(paramsString, headersString)
		if parsed is None:
			return
		params, headers = parsed

		signature = headers.get('Crypto-Pay-Api-Signature', '') or ''
		customPayload = json.loads(params["payload"]["payload"])

		test_mode = crypto_net(params) == "testnet"

		if test_mode and config.server:
			# testnet coins are free: a testnet invoice never credits the live database
			return

		if test_mode:
			cryptoBotApi = CryptoBotApi(config.crypto_bot_api_key_test, "testnet")
		else:
			cryptoBotApi = CryptoBotApi(config.crypto_bot_api_key)

		queryVerified = cryptoBotApi.isDataSignatureCorrect(paramsString, signature)
		if not queryVerified:
			return

		invoice_id = params["payload"]["invoice_id"]
		invoice_hash = params["payload"]["hash"]
		paid_at = params["payload"]["paid_at"]
		status = params["payload"]["status"]

		chat_tg_id = customPayload["tgid"]
		amountCents = customPayload["amount"]

		if status != "paid":
			print("OK")
			return

		if not isinstance(amountCents, int) or isinstance(amountCents, bool) or amountCents < 1:
			return

		terms = purchase.from_payload(customPayload, amountCents)
		paid = crypto_paid_cents(params["payload"])
		if paid is not None and paid < terms.charge:
			# the invoice was for less than its payload's terms: what was paid, a top-up
			if paid < 1:
				return
			terms = purchase.Terms(paid)

		# the invoice is checked and written with the credit: a retried webhook credits nothing
		# a plan's invoice (`v`) turns that plan on when none runs, as a Stars invoice does; its
		# months and offer are checked now (no pre-checkout here): what no longer holds is a top-up
		terms = purchase.at_credit(chat_tg_id, terms)
		plan_id = terms.plan_id or None
		user, credited = credit_once(chat_tg_id, "cryptoBot", invoice_id, amountCents, invoice_hash, terms=terms)
		user_language = user['lang'] if user['lang'] is not None else 'en'
		invoice_already_paid = credited['already_processed']
		if not invoice_already_paid:
			result_mode = credited['result_mode']
			current_tariff = credited['current_tariff']
			current_subscription = credited['current_subscription']

		if not invoice_already_paid:
			# what the payment sets off goes before any Telegram call: a login that fails loses a notice,
			# never the inviter's award
			analytics_events.track(user['telegramId'], 'payment', {'method': 'cryptoBot', 'amount_cents': terms.credit, 'charged_cents': terms.charge, 'plan': plan_id, 'months': terms.months, 'offer': terms.offer or None}, sync=True)
			try:
				refer_id, message = award_referrer_for_payment(user['telegramId'])
			except Exception as e:
				refer_id, message = None, None
				if config.server:
					with open(payment_log_path, 'a+') as pfl:
						pfl.write("%s %s: referral award failed tgid=%s\n" % (type(e).__name__, e, chat_tg_id))
				else:
					print(e, flush=True)
			try:
				bot = telegram_bot()
				with bot:
					notify(bot, send_to_user(
						user['telegramId'], result_mode, current_tariff,
						current_subscription, user_language), "payer")

					if config.server:
						with open(payment_log_path, 'a+') as psl:
							psl.write(
								"cryptoBot paid invoice=%s tgid=%s amount=%s\n"
								% (invoice_id, chat_tg_id, amountCents))

				if message is not None:
					with bot:
						notify(bot, notify_refer(refer_id, message), "inviter")

				with bot:
					bot.loop.run_until_complete(
						send_to_creator("New income by cryptobot",))

			except Exception as e:
				exc_type, exc_obj, exc_tb = sys.exc_info()
				fename = os.path.split(exc_tb.tb_frame.f_code.co_filename)[1]
				if config.server:
					with open(payment_log_path, 'a+') as pfl:
						pfl.write(
							str(e) + " : "
							+ str(exc_type) + ' ' + str(fename) + ' '
							+ str(exc_tb.tb_lineno)
							+ ": invoice notify failed tgid=%s\n\n" % chat_tg_id)
				else:
					print(e, exc_type, fename, exc_tb.tb_lineno, flush=True)

		print("OK")

	except Exception as e:
		exc_type, exc_obj, exc_tb = sys.exc_info()
		fename = os.path.split(exc_tb.tb_frame.f_code.co_filename)[1] if exc_tb else "?"
		if config.server:
			try:
				with open(payment_log_path, 'a+') as pfl:
					pfl.write(
						"%s : %s %s %s: cryptoBot webhook error\n\n"
						% (e, exc_type, fename,
						   getattr(exc_tb, "tb_lineno", "")))
			except Exception:
				pass
		else:
			print(e, exc_type, fename, getattr(exc_tb, "tb_lineno", ""), flush=True)


income_processing()
