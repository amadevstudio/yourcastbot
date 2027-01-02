# Agent notes

This repository is public. Do not commit secrets, tokens, private hostnames,
or production credentials. Gitignored `constants.py` / `constant_texts.py`
stay local.

Commit only what the product and its tests need. Debugging leftovers
(commented-out debug code, one-off scripts, sample payloads), agent working
files (scratch, reports, dumps, notes) and real user data (Telegram ids,
balances, payments, log lines) stay out of code, tests, docs and commit
messages. Tests use made-up ids; scratch lives outside the repo.

## Do not drop existing behavior

Build Telegram flows with the existing route map, builders, services and
storage interfaces. Reuse shared behavior, keep rendering and domain rules
in their existing layers, and walk the real flow with botsim before deploy.
Before writing Telegram copy, check related strings in `app/i18n` and
follow their emoji conventions for message sections and button labels.

A refactor that replaces *how* something works must keep *what* it
guarantees, unless the task explicitly changes that guarantee.

Before deleting a dispatcher, map, queue, or “legacy” path:

1. Name the invariant it enforced (fairness, ordering, one-resource-per-user,
   timeout, idempotency).
2. Re-implement that invariant in the new path (SQLite claim, new worker
   pool, etc.).
3. Add a test that fails if the invariant is gone.
4. Mention the invariant in the PR. Silence means it was not reviewed.

Do not treat an old in-memory structure as dead weight. `user_threads` was
not “queue code to delete”; it was “one chat books one send worker.”
Moving work into `send_outbox` without that rule let one user occupy the
whole rec pool. Incoming pin-to-slot *was* removed on purpose (it stalled
other chats). Rec booking was not. Those are different policies.

If you are unsure whether an old check is still required, keep it and ask.
Do not drop it to make the new design look simpler.

This is the default for user-facing paths too: menus, live SKUs, pay
methods, admin commands, Telegram heartbeats. A new default (Relay,
Stars first) is copy and button order. It is not permission to hide
an old plan, an old pay method, or a management screen.

## Episode text

A caption holds 1024 characters, and the bot owner's Telegram Premium does
not raise that for bots (Bot API 10.3 checked: Premium only allows custom
emoji). The description used to be cut to ~1000. Now (`app/service/record/text_format.py`,
`users.episode_format`):

- **brief** (default since 2026-10-22, NULL in the column; the owner's call:
  the text under an episode is the summary, the feed's text on request, at no
  new AI cost): the audio with its header only, and under it "Summary" and
  "Transcript" side by side (AI on, every format) and "Show notes"
  (`DESCRIPTION_ACTION` `desc`, the episode's ref; Russian "Описание выпуска") with "Share" beside it.
  Under a click "Next episode" comes first, a row of its own
  (`Sender.episode_buttons`: rows, the Bot API and the agent alike). The
  sender keeps every delivered episode with its description
  (`ai_episodes.descr`, `ai.remember_episode`, AI on or off);
  `episodeTextModule.show_description` sends it as a collapsible quote
  replying to the audio, or a toast when there is none. A format chosen in
  Settings stays (16 users on 2026-10-22). Locks:
  `python app/core/sender/test_record_delivery.py`, `python tools/botsim/test_botsim.py`.
- **rich** (the default before 2026-10-22): one `sendRichMessage` with the
  player and the whole description (`lib/telegram/rich_message.py`, up to
  32768 characters; pyTelegramBotAPI 4.11 has no such method, it goes
  through `apihelper._make_request`). The first one a user gets is followed
  once by a note on how to switch (`users.flags` JSON key `rich_hint_sent`: one-off per-user marks and small choices are keys there, not columns; button
  `episodeFormatSeparate`).
  The description keeps its http(s) links (`telegram_html.protect_links` /
  `restore_links`); other schemes and empty anchors are text. Past 32000
  characters the links go and the text stays. Separate/caption/meta show plain
  text. Lock: `python lib/telegram/test_rich_message.py`.
- **separate** (Settings, or the note's button): the audio with a header-only
  caption, then the description in `<blockquote expandable>` (one message,
  under 4096, no link preview: a link in it is not a card under the episode),
  a reply to the audio (sent anyway when its id is unknown or the audio is gone;
  the agent's uploads over 50 MB too).
- **caption** (Settings): the old way, the description cut to the caption.
- **meta** (Settings): the header only, no description in the message, as in
  channels; "Show notes" under it as under brief (2026-11-01: the owner's call).
- Channels and chats with `description_mode` none are not users here: no
  format lookup, the caption as before. `/settings` is a list of sections (Episode text;
  AI, while AI is on; Reminders, without a plan only), each a page of its own (`settsText`,
  `settsSum`, `settsRem`) and each button names what is set (AI aside: it holds several); the episode
  text page has five buttons (one per format, brief first, the current marked). Every AI choice is on
  the AI page and nowhere else in /settings or the menu (the owner's call, 2026-12-12: the voice
  language was in the menu's voice page and in /settings at once; that page is now Studio, which links here): the summaries' language of episodes,
  of voice messages and of links and files (a line each, "kind · value", a tap switches it: `aiLang`,
  `k`), the length of an episode's summary (`sumLen`), summaries of new episodes, better models. Every page is the screen edited, never a new message. The note after the first
  rich message has its own action (`episodeFormatHint`) because it also closes
  the note. Lock: `python app/controller/builders/test_settings_screens.py`.
- A rich message that fails for a reason of its own (not a blocked user, not
  a flood, not a refused file) falls back to separate for that chat and
  counts toward a 10-minute pause of rich messages (`rich_message.available`):
  the text is never lost and a broken method is not hammered.
- Over 50 MB the agent uploads a plain audio: header caption, description
  after it as in separate; chats that reuse the cached `file_id` get the rich
  message. A refused URL is a refused file (download, then rich upload), never
  a reason for the old caption.
- Locks: `python lib/telegram/test_rich_message.py`,
  `python db/test_episode_format.py`, `python app/core/sender/test_record_delivery.py`.

## Subscription storefront

`/subscription` sells Relay first (Stars). That is not permission to
remove plan management or hide Bronze/Silver.

- `/subscription` asks how to pay first (the owner's call, 2026-10-22):
  "Subscription" (`bs_recur`: every plan by a Stars subscription, Relay
  first, then Patreon) and "One-time payment" (`bs_once`: Stars, CryptoBot,
  Robokassa for the creator, Relay's longest prepaid bundle), then
  change-plan. Every pay method stays one level down; none is dropped.
  The one-time page, and the survey's answer "paying is inconvenient", say
  how to pay where cards do not work (`payAbroadHint`: Stars on
  fragment.com for TON or as a friend's gift, CryptoBot's coins): survey
  texts from Iran, Cuba and Venezuela (2026-11) could not pay at all.
  Lock: `python app/service/payment/test_storefront.py`.
- Keep `bs_trfs` on the main `/subscription` keyboard. The change-plan
  page lists every SKU (Bronze / Silver / Relay + disable).
- Where cards do not work (the survey's texts: Iran, Cuba, Venezuela) the way
  to pay is on the first screen (`storefront.pay_abroad_row`, 2026-11-24): on
  `/subscription` under "One-time payment" and at every limit that sells a
  plan (`free_limit.plans_offer`, before change-plan), "Card doesn't work?"
  opens the one-time page (`bs_once`: the hint, Stars, "Buy Stars on
  Fragment" as a link to fragment.com/stars/buy, CryptoBot). Crypto is not
  advertised (the owner's call, 2026-11-24: not legal everywhere): no text
  names coins, TON or crypto; CryptoBot is a plain button on the one-time page
  and its own pages, nothing more. No Russian acquirer: the owner turned
  Robokassa off on purpose and does not sell in Russia (2026-11-24); Russians
  buy Stars.
- Stars, Crypto, and Robokassa list every live SKU. Relay may be first.
- Digest / D-3 / expiry nudges keep change-plan next to the Relay CTA.
- D-3 ("Relay ends in N days, $5") goes only to users who will expire:
  balance below the tariff price. The hourly tick renews the others, so
  for them it was false (`get_users_nearing_expiry`; lock:
  `python app/jobs/test_relay_remind.py`).
- Do not write a test that a live SKU or the picker is gone. The lock
  is `python app/service/payment/test_storefront.py`.
- The pack of episodes at the free week's limit (Episode packs; not sold since
  2026-12-26) was first there and is no plan: every plan's invoice and change-plan
  stood under it.
- The D-3 reminder and the daemon's "not prolonged" notice name the plan
  that ends, the user's own (`plan_ending_text` / `plan_off_text` in
  `app/service/payment/storefront.py`), not always Relay. Relay's text stays
  as it is; Bronze and Silver get neutral ones that name the plan as an
  apposition (localized plan names have a gender, they cannot replace
  "Relay" inside a sentence). Both still offer Relay first, with change-plan
  next to it. Locks: `python app/jobs/test_relay_remind.py`,
  `python app/i18n/test_relay_copy.py`.
- Under the D-3 text (Relay's verbatim, first) goes what the plan brought
  (`relay_remind.recap_text`): episodes delivered and summaries received in
  the last 30 days, podcasts on auto-delivery now. Nothing delivered and no
  summary: no recap. The ledger started on 2026-10-21: the episode count
  shows only when it covers the 30 days or the user's whole time (joined
  after it began), else a two-week trial read "1 episode". It never fails
  the reminder.
  Lock: `python app/jobs/test_relay_remind.py`.
- The end of a plan names what stops (`app/service/payment/plan_end.py`):
  under the plan's text in D-3 and in the plan-off notice (built by
  `balance_watcher.plan_off_message`), before the recap, a line with the
  user's podcasts on auto-delivery (their own first, the welcome show last,
  two named, "and N more") that stop coming as files on the day the plan
  ends (D-3) or now (plan-off). With the weekly digest off it promises no
  weekly text. Show names are feed text (`telegram_html`). No podcasts: no
  line; it never fails the notice.
- A Relay trial nobody paid for (`tariff_rows.paid_for_days`) that has not
  spent the win-back offer gets it at the end of the trial, not a week
  later (27 trials ended in October 2026, 3 tapped anything in the week
  after): D-3 and plan-off add a line ("first month 30% off: $3.50 instead
  of $5") and the offer's invoice as the first row, above the rows that were
  there (Stars page of every plan, change-plan, invite, Stars subscription).
  Sending it opens the offer (`offers.mark_offer_sent`, `users.flags`
  `winback_offer_sent`); win-back repeats it. A payer, Bronze and Silver get
  no discount. The pay buttons of D-3, plan-off and win-back carry `s`
  (`d3`, `po`, `wb`): their taps say where they were.
  Locks: `python app/jobs/test_relay_remind.py` (the plan-off part needs the
  bot's requirements), `python app/i18n/test_relay_copy.py`.
- `outer_sender` never raises: what Telegram did not take (no network, a
  flood wait, a blocked user) is an empty answer. A D-3 that got one is not
  marked sent and goes again the next hour. A plan-off notice that got one is
  noted (`bot_runtime_kv` `plan_off_retry_<chat>`) and goes again each hour,
  built anew, for a day while the plan is still off
  (`balance_watcher.retry_plan_off_notices`): the tick has already ended the
  plan, and the notice used to be lost with the send (the server was without
  network for 25 minutes on 2026-10-30). A blocked user is marked deleted and
  leaves both. Lock: `python app/jobs/test_relay_remind.py`.

## Stars refunds

A Stars payment can be taken back: by the bot (`refundStarPayment`) or by the
buyer's chargeback at Apple, Google or a bank, which Telegram deducts from the
bot's balance (Bot API, `StarTransaction`) without asking us. Before 2026-11-05
the bot ignored both: the Stars went back and the plan stayed.
`db/stars_refund.py` takes the payment back once (its row turns `refunded`,
checked and changed in one transaction): what it credited leaves the balance;
money the tick already turned into days gives back the hours it bought at the
running plan's price; what those do not cover stays as a balance below zero,
which the next payment pays first and the tick never renews from. A plan left
with no hours is off at once (no tick plan-off notice: the refund notice says
it). `refunded` is not `paid`, so revenue, payers, `ever_paid` and the paid AI
models drop it. The inviter's referral days stay. Two ways in
(`app/service/payment/stars_refund.py`): the service message
(`MessageActionPaymentRefunded`, bot role) and, since the Bot API does not say
a chargeback sends one, the bot's transactions once a day in the jobs role
(`getStarTransactions`: an outgoing transaction whose id is a paid charge id).
The chat hears what was taken, the creator gets an `#info`. A Stars
subscription is left as it is. A pack of episodes (Episode packs) credited
no balance: its refund turns the row `refunded` and takes its unused
episodes, nothing else.
Lock: `python app/service/payment/test_stars_refund.py` (CD gate).

## Payment effects

What a payment sets off once credited (`db/payment_effects.py`): one row per
payment and effect (`UNIQUE(payment, effect)`), written in the transaction that
credits it: `applyPaymentReplenishmentOnce` (Stars, CryptoBot, Robokassa; status
`paid` only) and `patreon.credit_month` (a pledge of nothing sets nothing off).
The jobs role runs them (`app/jobs/payment_effects.py`, every 30 s): a handler
per effect, at least once, so idempotent; a failure retries after 10 min times
its attempts, `MAX_ATTEMPTS` then `failed` and a `#problem #warning` to the
creator. A lease that ran out is claimed again. Never inside the payment's
transaction: a failing effect never fails or undoes a payment. A transactional
outbox, not a full saga: effects are perks, what they need (a plan running) is
checked where they are used. At start, chats that paid before an effect existed
get its row once (`backfill:<users.id>`). The referral award and the offer flag
stay where they were (one more place to move them, not a reason to).
Lock: `python app/jobs/test_payment_effects.py` (CD gate).

- `paid_models`: better AI models on (`users.flags` `paid_models` 1) unless
  the user turned them off (0 stays). The first time, with a plan running, one
  message says so and where to turn them off; a renewal, a top-up with no plan
  running or a chat that chose off hears nothing.

## Paid for a plan

"Paid" (`tariff_rows.ever_paid`, `paid_for_days`: a plan paid for, its AI hours
and budget, better models, half the days back on a downgrade, the trial offer,
the inviter's award) needs a payment charged at least the cheapest plan's price
(`payments.plan_payment_sql`: `status = 'paid'`, no pack, `COALESCE(charged,
amount) >= MIN(tariffs.price > 0)`). A CryptoBot top-up of $0.01 used to turn
the welcome Relay into a paid Relay (audit 2026-12-18). A Patreon credit counts
as its payment row; a `last_replenishment` alone only from before Patreon wrote
rows (`PATREON_ROWS_SINCE`, 2026-10-24), so a pledge of nothing is not paid.
The inviter's award waits for such a payment (`ref_id` is kept until then).
Revenue and payers on the admin pages count every payment, as before. Locks:
`python db/test_tariff_rows.py` (CD gate), `python app/service/payment/test_referral_award.py`.

## Referrals, paywall, prepaid months, win-back

- A payment awards the inviter once per invitee, whatever the pay method
  (Stars, the CryptoBot and Robokassa webhooks; a pack of episodes is no
  payment for a plan and awards nothing, Episode packs): `award_referrer_for_payment`
  takes `users.ref_id` off the invitee (`claim_referrer`, one transaction)
  before `giveAward('replenished')`. Never award before the claim: a crash in
  between loses one bonus, never doubles it. A `/start` link names an
  existing user other than oneself, or nobody (`user_exists_tg`):
  `get_user_by_tg` creates a row for any number. An invitee's welcome plan is
  `tariff_ref_invitee_period` longer (it starts with the first show of the
  chat's own: Welcome trial). A user with podcasts and no plan who
  sends /start is "returning" and gets the 2-day plan, unless the row is
  under a day old (`paymentSafeModule._joined_recently`): a first command
  from the bot's menu (/search) creates the user with no plan, and a
  newcomer who subscribed before /start got 2 days instead of 14. "Invite a friend" (`referral.invite_row`,
  the share sheet with the user's own link) goes in D-3, plan-off and after a
  Stars payment, below Stars and change-plan. On `/subscription` the rules and
  the link are a page of their own ("Invite friends", `bs_ref`), not a
  paragraph under the plan.
  Lock: `python app/service/payment/test_referral_award.py`.
- A Stars invoice names its plan (payload `v`). With no plan running the
  payment switches to that plan and turns it on when the balance covers
  one period at the price the invoice sold it for (`b / m` of the payload,
  `planPrice`; today's price if lower): an invoice sent before a price rise
  and paid after it still turns its plan on
  (`applyPaymentReplenishmentOnce(planId=..., planPrice=...)`): before, a free user who paid
  for Relay got a balance and "choose a plan", and an ended Bronze paid for
  Relay renewed Bronze. A running plan is only topped up, as before (a
  mid-period change has a price difference: the change-plan page). "No
  plan running" includes a row with no plan and days on it (tariff 0 with
  `time_left`, 67 rows from before on 2026-10-26): a free user there paid
  for Bronze, got "money came" and stayed free with the money on the
  balance. An invoice without `v` (sent before) is the old top-up.
- The free limits any plan lifts (the 16th podcast, the manual update, an
  OPML import over the limit, the weekly episodes) carry every plan's invoice
  with its Stars price, Relay first (`free_limit.plans_offer`), the free
  Bronze for channels while it is on (`free_bronze=True`), and change-plan;
  their texts say any plan lifts them (they said "without Relay"). The
  channel page carries Relay's invoice (`relay_nudge_markup(invoice=True)`,
  `bs_stars_pay` without `v` bills the showcase plan): only Relay posts to
  channels (`tariffs.channel_control`). Its page for a running Bronze or
  Silver keeps the Stars page (an invoice would only top up the running plan).
  D-3, plan-off and the digest keep the Stars page of every plan.
  Locks: `python app/service/payment/test_paywall.py` (bot requirements),
  `python app/service/payment/test_storefront.py`.
- CryptoBot (`cryptoBotPaymentModule`) bills dollars: `createInvoice` with
  `currency_type=fiat`, `fiat=USD`, every coin CryptoBot accepts; the payer
  picks the coin there. The bot keeps no rates: converting by
  `getExchangeRates` failed for a coin without a USD rate (USDC, 2026-11-04:
  every amount was "parsing error"). The page lists every plan with its price,
  each button that plan's invoice (payload `v`: with no plan running the
  webhook turns it on, as Stars, `credit_once(plan_id=, plan_price=)`), and
  "Another amount" (typed, a top-up). The webhook credits the payload's cents,
  never the coin. A plan's button carries the plan only (`pl`, with `m` / `o`
  for a plan's months or an offer): the invoice asks what the plan sells for,
  read on the tap (`purchase.sell`). Before 2026-11-08 it asked the button's
  amount (`v`), and a forged button of $0.01 with Relay's `pl` turned Relay on
  for it. The webhook turns a plan on only for an invoice of at least its price
  now a month (`purchase.at_credit`), else it is a top-up: an invoice made
  before a price rise and paid after it too. Locks: `python scripts/payment/test_webhook_credit.py`,
  `python tools/botsim/test_botsim.py` (bot requirements).
- Prepaid months and offers (`app/service/payment/offers.py`) credit the full
  price and charge the discounted one; the tick renews month by month from
  the balance, so nothing else knows about them. Every pay method sells them
  through one core, `app/service/payment/purchase.py` (`Terms`: the credit,
  plan, months, discount, offer; `sell`, `refusal`, `at_credit`,
  `credit_args`); a pay method is an adapter that carries the terms its own
  way and asks the core. CryptoBot (2026-11-08; Robokassa not yet): the
  invoice's payload carries `amount` (the credit) and `v` / `m` / `d` / `o`,
  the invoice asks the charge; with no pre-checkout the webhook checks the
  terms when it credits (`at_credit`), and terms that no longer hold (another
  plan runs, an offer spent, a discount never sold) are a top-up of what was
  paid. Its page has the bundles button (`bs_long` with `pay: c`: dollars, no
  Stars, CryptoBot's buttons). The Stars payload carries
  `m` / `d` / `o` / `v`; the pre-checkout accepts only `offer_discount(m, o)` and,
  for an offer, `offer_open`, and a plan's terms (its months; the offer is
  Relay's) only while that plan or none runs (`offers.plan_terms_open`, the
  invoice's `v`, none is Relay: invoices from before; read then, not when the
  invoice was sent: a switch to Bronze in between would credit Bronze with
  Relay's discounted month). `process_successful_payment` checks the payment
  matches its invoice and nothing else: money Telegram took is credited as
  sold. A plain top-up keeps `m` / `d` / `o` out of the payload. Every plan
  has its months (`prepay_bundles`), sold to that plan running or to a user
  with no plan running (`prepaid_months_sold`), never while another plan runs
  (the balance would renew that plan for years). They are a page of their own
  (`bs_long`, from the Stars page and the one-time page; an old button with
  `m` and no `v` still bills Relay's): the terms once, each plan's prices, a
  row of month buttons per plan. Leaving a plan its months renew (change-plan
  to another plan or off) takes back the discount on the months still on the
  balance (`offers.bundle_discount_back`, from `payment_history` `amount` and
  `charged`; the months are the bundle whose charge matches; spent: the first
  at once and one per period, counted early so less is taken, never more;
  never more months than the balance holds at today's price), once
  (`payment_history.bundle_back`, written before the switch; any pay method's
  row, not Stars' only): what stays is
  what was paid for them. Relay's 12 months at 25% off moved to Bronze kept
  $60 for $45 and renewed Bronze for years. The question before the
  switch and its result say how much. A refund of the bundle afterwards takes
  `amount` minus `bundle_back`. No bundle was ever bought before this
  (2026-11-08): no payment of before is taken back. `payment_history.amount`
  is the balance credited, `charged` what the payer paid (`db/payments.py`;
  NULL: the same, rows before it and other pay methods): revenue is the
  charge.
  Lock: `python app/service/payment/test_stars_invoice.py` (bot requirements).
- A plan by a Stars subscription (`app/service/payment/stars_subscription.py`,
  action `bs_stars_sub`, the plan in `v`, else the user's own, else Relay): an invoice link (`createInvoiceLink` with
  `subscription_period`, the raw request; `sendInvoice` has no
  subscriptions) that Telegram charges every 30 days. Payload `u: 1`, one
  month of that plan at its price, no discount. Every charge, the first and each renewal,
  arrives as a payment of that payload with its own charge id
  (`MessageActionPaymentSentMe` `recurring_init` / `recurring_used`) and is
  credited once like any Stars payment: the tick renews the plan from the
  balance. A plan the first charge turns on runs `GRACE_HOURS` past the next
  charge, so the renewal lands before the tick could end it.
  `users.flags` `stars_sub_until` (and the first charge id, the plan and the
  cents a charge credits): while it runs, no second subscription (the page
  shows the next charge instead; refused at the pre-checkout too: Telegram
  would charge both), and no D-3 when its charge pays for the plan that ends
  at today's price (`covers`; another plan or a raised price gets the D-3).
  Sold when no plan runs or that same plan runs (another running plan would
  renew itself from the charges: a toast says to switch first). The
  change-plan page switching a subscriber to another plan (or off) cancels the
  subscription (`editUserStarSubscription`, raw request; its paid period runs
  out, the flags go) and offers one for the new plan: Bronze's $1 charges
  would leave Relay unpaid, Relay's $5 would overpay Bronze. A cancel
  Telegram refuses keeps the flags and tells the user to cancel in Settings.
  Offered on the subscription page, and in D-3 and plan-off for the user's own
  plan, below the rows that were there. A cancel by the user is not reported
  (no such update in Telethon): no charge comes and the plan ends at the
  tick. Locks: `python app/service/payment/test_stars_invoice.py`,
  `python app/jobs/test_relay_remind.py`.
- Win-back (`app/jobs/winback.py`, `db/winback.py`): a schedule starts only
  from the tick's plan-off list, for Relay (`start_winback`); the old
  expiries (15.5k on 2026-10-20) are never mailed. Messages at
  `winback_after_days`, each claimed before it is sent (at most once); a
  flood wait gives it back for the next hour; the user is re-read when it
  goes (back on a plan or gone ends the schedule). The first month at
  `winback_offer_discount` % off is open once the offer was sent (the end of
  a trial, `users.flags.winback_offer_sent`, or the first win-back message)
  and until `users.flags.winback_offer_used`, set in the payment's own
  transaction (`applyPaymentReplenishmentOnce(userFlag=...)`).
  Lock: `python app/jobs/test_winback.py`.
- Patreon (`patreonPaymentModule`): the bot cannot tell whose email it is
  told, so one membership pays one account. An email another account has is
  not saved (`savePaymentServiceEmail` answers False, text `email_taken`;
  case and spaces do not matter), and accounts that already share one are
  credited once a month between them (`one_row_per_email`: the monthly check
  is the email's, not the account's). The creator's debug address
  (`creator_email`, 100 cents) credits the creator's account only.
  The email is not verified, on purpose for now (the owner's call,
  2026-10-23: few patrons, small sums): the first account to save an
  address holds it. A Patreon login (OAuth) is the fix if Patreon grows.
  A month's credit is a payment (`db/patreon.py` `credit_month`): the
  balance, a `payment_history` row (`patreon`, invoice id the month,
  `2026-10`, the pledge's cents; a pledge of nothing is `credited`, not
  `paid`) and `last_replenishment` in one transaction, and a `payment`
  event. Before, Patreon wrote no row: revenue, payers and "ever paid" never
  saw a patron. Credits before that are `last_replenishment` only, so "paid
  for" is `tariff_rows.paid_for_days` (a payment or a Patreon credit).
  A month is credited once per patron, not per account (`credit_month(payer=
  payer_keys(member id, email))`, the key in `invoice_hash`; rows from before
  it are keyed by their account's email): the email is not verified, so an
  account credited for the month could hand its email on and the next one
  was credited the same month again (audit 2026-12-18). Only a patron whose
  `last_charge_status` is `Paid` is credited. The check never raises out of
  the hourly watcher (`check_patreon_accounts_safely`: it died on a patron
  with no plan, `getTariffById(0)` None, and took the bot role with it), runs
  one at a time, and the update button asks at most once in 10 minutes a chat.
  Lock: `python app/service/payment/test_patreon_credit.py` (CD gate).
- The payment webhooks are served by the admin process
  (`app/admin_web/webhooks.py`) at the paths the PHP listeners had
  (`/payment/crypto-bot/listener.php`, `/payment/robokassa/result.php`),
  never by PHP: PHP 7.4 on the server is open to PHP2Shell (2026-10). nginx
  (`deploy/nginx-yourcast-php.conf`, installed by CD) proxies the two paths,
  lets only Robokassa's addresses reach the Result URL, answers 404 to any
  other `.php` and hides `.git` (the site folder is a git checkout).
  A request costs a process only when it can be a payment (2026-12-19: 40
  unsigned POSTs held the admin's whole thread pool): a CryptoBot body is at
  most 64 KB and its signature is checked in the admin process first
  (`webhook_input.crypto_signed`; the script checks it again), at most four
  scripts run at once (503 past them; CryptoBot retries), and the input goes
  on stdin, never argv. The scripts keep their Telethon session in memory
  (`credit.telegram_bot`: two webhooks at once locked the shared session file,
  the CryptoBot one before its credit) and log in after the credit and the
  inviter's award: no Telegram loses a notice, never a payment. Locks:
  `python app/admin_web/test_admin_web.py`, `python scripts/payment/test_webhook_credit.py`
  (bot requirements).
- What a webhook credits is checked against what was paid (2026-12-19):
  CryptoBot's payload `amount` is whole cents above 0; a dollar invoice
  (`currency_type` fiat) credits its terms only when the invoice's own `amount`
  in `USD` covers their charge, else what it was paid as a top-up, and another
  currency nothing (`webhook_input.crypto_paid_cents`; an invoice in coins,
  made before 2026-11-04, as before). On the server a `net: testnet` payload
  credits nothing (testnet coins are free) and an empty key verifies nothing.
  Every typed or sent amount goes through `lib/tools/money.cents` (a cent to
  $1000; "inf", "nan", "0.004" are none). Robokassa's pages are the creator's
  only. An upgrade's price difference is rounded up, a cent at least while days
  are left. Locks: `python lib/tools/test_money.py` (CD gate),
  `python scripts/payment/test_webhook_credit.py`.
- CryptoBot and Robokassa webhooks (`scripts/payment/cryptoBot.py`,
  `subscription_income.py`) credit through `credit.credit_once`
  (`applyPaymentReplenishmentOnce`, as Stars): the invoice is checked and
  written in the transaction that credits it, so a retried, concurrent or
  replayed webhook (CryptoBot delivers "at least one time"; a Robokassa
  signature never changes for its invoice) credits nothing and is still
  answered OK. An unsigned Robokassa
  request reaches the creator only: it names any uid, never write to it or
  make its users row. Lock: `python scripts/payment/test_webhook_credit.py`
  (the scripts run whole, Telethon stubbed; bot requirements).
- Moving to a cheaper plan (the change-plan page) gives back half of the
  days left, only to a chat that ever paid (`tariff_rows.paid_for_days`: a
  payment, or a Patreon replenishment): the welcome trial's or referral days
  never become balance. A cheaper plan or "Disable" with a plan running is
  asked first (`paymentModule.downgrade_text`: the days, that refund, what
  going back costs, a Stars subscription it cancels; the yes, action
  `bs_trf_ok`, names the plan it was asked from): a tap was a switch at once,
  and a trial's curious tap on Bronze cost $1.86 to undo. "Not enough on the
  balance" there carries the Stars page, not Back alone. The Stars page says
  what a payment does: no plan running, the plan turns on; a plan running, it
  renews that plan (another one: change-plan, a button on the page). No plan
  has no days: "Disable" kept the days on tariff 0, which the tick never
  counts down ("no plan, 14 days left" for good, 65 rows on 2026-11-08), and a
  switch from there charged a price difference for them. The one writer
  (`subscribeUserToTariffByUid`) zeroes the days and deliveries of tariff 0,
  the supervisor clears the old rows at start (`ensure_tariff_rows`, the
  balance stays), the page reads such days as none. A plan with no days turns
  on from the page as the tick renews it: balance >= price (it was >, so
  exactly $5 said "not active" and the tick turned Relay on an hour later),
  a full period with the plan's own deliveries (not a count carried from an
  old period); the same plan with no days and the money is turned on, not
  "top up". From unlimited to a limited plan the new plan's deliveries are
  whole (nothing to count used against). Lock:
  `python tools/botsim/test_botsim.py`, `python db/test_tariff_rows.py`.

## Tariff clock

`balance_watcher` ticks hourly through `run_tariff_tick`
(`app/jobs/tariff_tick.py`). A user whose balance covers the next period
never sits at `time_left = 0`: every tariff check reads 0 as "no tariff",
so for that hour the updater lists them as nosub, sends the "without
Relay" digest and moves their `last_guid` past the episode. Renew on the
last hour (`time_left <= 1`, the same condition in `prolong_users` and
`get_users_who_can_be_prolonged`), before the countdown. The digest
re-reads the tariff when it sends, not when it was queued.

A tick is one `BEGIN IMMEDIATE` transaction (`db/tariff_clock.tick`: the
lists, the renewal, the hour taken) marked with its UTC hour
(`bot_runtime_kv` `tariff_tick_hour`): an hour is ticked once, whoever asks.
It was four transactions, so a failure between them charged a period and took
no hour. A tick the database refuses is tried again each minute for half an
hour (`tariff_tick.tick_hour`), then the creator hears it; an error never ends
the balance watcher (its death took the whole jobs role). A process down at
the hour ticks it when it starts; a server down for hours ticks once.

`get_user_by_tg` finds or creates (`INSERT OR IGNORE`), never deletes: on a
busy database it deleted the row and made a new `users.id`, orphaning the
plan. Lock: `python db/test_get_user_by_tg.py` (CD gate).

A tariff row computed from one read before is written only while it is still
what was read (`subscribeUserToTariffByUid(expected=tariff_state(row))`, one
`BEGIN IMMEDIATE`: the plan, the balance, the days; not the deliveries, every
delivery counts them down). The change-plan page and the referral award wrote
absolute values, so a payment, a Stars refund or the tick in between was
overwritten: money credited lost, a refund's debt erased. The grant's end and
the bundles' settlement (`end_grant`, `settle`) go in the same transaction. A
row that changed: change-plan computes again once (then an error), an award up
to three times; neither ever writes blind. A webhook's credit reads a one-time
offer's flag under its own lock (`offerOnce`): an offer spent meanwhile is a
top-up of what was paid, as `at_credit` makes it. Stars keep crediting as sold.
Lock: `python db/test_tariff_write.py` (CD gate),
`python app/service/payment/test_referral_award.py`.
Locks: `python app/jobs/test_tariff_tick.py`,
`python app/jobs/test_digest_outbox.py`.

## Telegram channels

A chat connects a channel (`channelModule.channel_save_id`, the rule in
`app/service/tg_channel.py`) only when it is a channel, the chat is its
creator or an administrator, the bot is an administrator allowed to post, and
no other chat holds it (by its numeric id or, for rows from before, its
@username); it is stored by the numeric id. Before 2026-12-19 `getChat` was
the only check: anyone with Relay could connect another user's channel and
have the bot post there. Adding a channel asks the plan on the server too
(`channel_control_running`), not only the hidden button. Delivery still
needs `channel_control` (`_live_notify_recipient_exists_sql`). Lock:
`python app/service/test_tg_channel.py` (CD gate), `python tools/botsim/test_botsim.py`.

## Episode delivery

Decided by file size and podcast source (`app/service/record/delivery.py`),
never by `service_name`: since the ETag updater every channel with an
`rss_link` arrives as `rss`, iTunes-listed or not.

- **iTunes-listed** (`itunes_id` set): up to 20 MB Telegram fetches the URL.
  Bigger, or refused by Telegram: download once, Bot API up to 50 MB,
  agent up to 2 GB, every other recipient reuses the file_id. Over 2 GB:
  too big with links.
- **Added by a bare RSS link** (or an OPML import the catalog did not
  match): downloaded like a listed one since 2026-10-22 (`trustRssPodcasts`,
  default on). With it off: up to 20 MB by URL; bigger gets the link and
  `tooBigRecordRss`; Telegram refusing the URL is "unavailable".
- **Public addresses only.** Every fetch of a URL a feed named (the feed,
  the episode file, its HEAD, a transcript, a cover) goes through
  `lib/net/public_only.py` (`Requester`'s adapter, `public_only.session()`):
  a connection to a non-global address (local services, a cloud's metadata
  endpoint) is refused on the connected socket,
  redirects and names that resolve locally included. Anyone can publish a
  feed, listed or not. Do not fetch a feed's URL with bare `requests`.
  Tests serving from 127.0.0.1 call `public_only.allow_private(True)`.
  Lock: `python lib/net/test_public_only.py` (CD gate).
- **What a feed names is data, not a path or a program** (audit 2026-12-18).
  A cover is an http(s) address (`url.is_web_url`) or the placeholder:
  `image_digger` reads from disk only files under `static/`. ffmpeg and
  ffprobe run through `lib/tools/media` (`-protocol_whitelist file,pipe`
  before every input; a file that starts as a playlist is refused). XML goes
  through `lib/markup/safe_xml` (feeds: entities of their own inline DTD,
  nothing external; OPML and studio files: none, and no DTD in any encoding).
  A feed, a feed's transcript and an iVoox page are read up to a size with
  inflated bytes counted (`Requester.get(max_bytes=)`, `lib/net/bounded`).
  `public_only` refuses a name of local addresses before connecting too, and
  takes no proxy from the environment. Anchors in descriptions are found in
  linear time (`telegram_html.protect_links`). Locks: `python lib/tools/test_media.py`,
  `python lib/markup/test_safe_xml.py`, `python lib/net/test_bounded.py`,
  `python lib/markup/test_linear_markup.py`, `python lib/telegram/test_image_digger.py` (CD gates).
- Every `podcast_info` carries `itunes_listed`. A missing key means
  RSS-only (safe default), so a builder that drops it silently breaks
  delivery for listed podcasts.
- Downloads go through `DiskBudget` (512 MB stay free for SQLite, logs,
  backup). Do not write episode files around it.
- Too-big / unavailable notices go only to chats that did not get the audio.
- "Too big" is the size or Telegram's 413, never a failed try. A file over
  50 MB that the agent delivered to nobody (connection, event loop) goes
  back to the outbox; after `MAX_ATTEMPTS` the chats hear "unavailable".
  "Too big" is terminal and a circle cursor has already moved, so a wrong
  one loses the episode for good. Match 413 as a number, not a substring
  (a FloodWait of 4130 s). Lock: `python app/core/sender/test_record_delivery.py`.
- Enclosure, channel and iTunes URLs go through `normalize_url`, never
  `quote`: trackers embed an encoded URL (`/track/.../https%3A%2F%2F...`)
  that must reach the network unchanged. In HTML, `telegram_html.href`.
- The feed's `<channel>` is `feed_xml.channel_element(root)`, never the
  root's first child: Acast puts `<script xmlns=xhtml>` before it, and
  TED Talks Daily (10k listeners) plus ~1.4k channels parsed to no items,
  cursors `__`. Locks: `python app/service/podcast/test_feed_xml.py`,
  `python app/jobs/test_updater_not_modified.py`.
- Locks: `python app/core/sender/test_record_delivery.py`,
  `python app/service/record/test_delivery.py`, `python lib/requests/test_url.py`.

## Languages

The bot speaks en, ru, pt-BR, es, de, he and fa (`messages.get_language`;
anything else is English). Persian (`app/i18n/fa.py`, 2026-10-30) holds every
text of every table and is merged last in `messages.py`: Persian-speaking
newcomers were the most engaged group and read the bot in English. A new
text needs all seven; the welcome list reads Persian names in Arabic or Latin
letters only (`app/service/podcast/scripts.py`). Persian copy uses Latin digits, as the
numbers the bot inserts do. Lock: `python app/i18n/test_translations_complete.py`,
`python app/i18n/test_routed_fallback.py`.

## Feed text in messages

Titles, show names, descriptions and dates from feeds (and Telegram channel
titles) are data. They reach a message, button or inline result only
through `lib/markup/telegram_html`: `plain_text` for plain fields (buttons,
audio title and performer, inline titles), `text` between our tags,
`escape` for text that is already plain, `href` for links. Our messages
are HTML; Telegram HTML knows only `&lt; &gt; &amp; &quot;`, so a pasted
entity shows as text ("educational:&nbsp; explaining" on the podcast page)
and a stray `<` rejects the message. Job payloads keep the raw feed text;
it is decoded once, where it is shown. Cards are built in
`app/service/podcast/card.py`, captions in `app/service/record/caption.py`.
Only `telegram_html` imports `lib.markup.cleaner`.
A podcast page holds 4096 characters: the description is cut to
`card.CARD_TEXT_LIMIT` after a sentence (Persian show 1886700489 sent 4061
characters, most of them blank lines and dots: `MESSAGE_TOO_LONG`, no page).
Lock: `python app/service/podcast/test_card.py` (CD gate),
`python app/service/record/test_caption.py`.

## Podcast catalog

Search, the podcast page, subscribing and feed recovery ask
`app/service/podcast/catalog.py`, never Apple's URLs directly: Apple's
directory with the Podcast Index beside it (its Apple-format `search` and
`lookup`, no key). The Index lists podcasts by their Apple id, so
`itunes_id` and "iTunes-listed" delivery mean what they did.

- Search asks both at once: Apple's results first, in Apple's order, then
  the Index's others. Either answering is enough; a slow Index is waited
  for 2 s once Apple answered.
- Lookup is Apple's; the Index only when Apple fails or has no feed for the
  id. The Index's feedUrl can be an older address of the show (feedburner
  for TED Talks Daily): subscribing through it keeps the channel's stored
  `rss_link` (`add_sub` writes it), and feed recovery still validates the
  stored URL first, then Apple's, then the Index's.
Lock: `python app/service/podcast/test_catalog.py` (CD gate; the page and
subscribe parts run where the bot's requirements are installed),
`python db/test_feed_recovery.py`.

## Episodes in search

Search knew shows only: "huberman dopamine" opened a list of podcasts, and the episode was one of hundreds
inside one of them. Of 12 newcomers of 18-21.12.2026 five typed something and opened no podcast; of the
newcomers of 60 days who opened search on their first day, half (114 of 221) got an episode by click that day. So
(2026-12-21):

- Under the shows of the first page stand up to 3 episodes Apple finds for the same words
  (`app/service/podcast/episode_search.py`, `catalog.search_episodes`), "More episodes" turns the message into 10
  of them and "Podcasts" back. A tap (`sep`) sends the episode as a click in its show's list does: the rec pool,
  the free limit. No show by that name: the episodes alone. Asked beside the shows, waited for 2 s at most after
  them; no answer is the search as it was.
- The button holds Apple's ids; the guid waits in `telegram_cache` for 3 days, past them `apple_episode.find`.
- A text no screen reads is a search in a private chat (`routes.takes_text`, `message_validator(anywhere=)`):
  31 screens (a podcast's page, settings, help, the plans) and a chat with no saved screen or one of the old bot
  gave no answer at all. Screens with an input of their own keep it. Never in a group.
- `search_results {shows, episodes}` and `link_sent {site}` (Amplitude) count what a typed search found and which
  site a link was from; never the words or the link.

Rule: newcomers who opened search on their first day and got an episode by click that day (Amplitude, `new_user` ->
`search` -> `episode_delivered` `mode` rec, one day) were 52% (114 of 221); read on 60 of them: 67%+, it works, go on
with search; under 57%, search was not what stopped them. The rule set on 2026-12-21 is void: it took 25% as the
base for all newcomers (75 of 292, where 292 were the newcomers that got an episode, not all of them), while 48%
(217 of 453) already got one by click, so its "40%+ works" was true before the launch (found on 2026-12-22).
Locks: `python app/service/podcast/test_episode_search.py` (CD gate),
`python tools/botsim/test_search_episodes.py` (bot requirements).

## Subscribe under an episode

Of 359 newcomers of 21.10-23.11.2026 5% used the bot after a week and 2% after three. Half of the episodes
requested in 30 days (685 of 1443) were of shows the chat did not follow, and only the show's page subscribed: an
episode found by search or sent by a friend never shows that page. So under a requested episode "Subscribe" stands
beside "Next episode" (`app/service/podcast/episode_subscribe.py`, `podcastModule.subscribe_from_episode`,
2026-12-22) for a show the chat does not follow; user chats, never an automatic delivery. The subscription is the
page's: the free subscription limit, the trial it starts. It does not send the newest episode (one has just come),
leaves the podcast page open in the chat as it was, and a second tap says the show is followed already.
Read it by `recs` taps with action `esub` and `trial_started`. Rule, set before the launch: among the first 100
chats that requested an episode of a show they do not follow, 10+ subscribe there: keep it and offer more at that
moment; 0-3: it goes, the row is Next's alone.
Locks: `python app/service/podcast/test_episode_subscribe.py` (CD gate),
`python tools/botsim/test_share_link.py` (bot requirements).

## Recommendations

Podcasts advised to a person, one list for the bot and the app (the owner's calls, 2026-12-25; `app/service/recommend`,
its `__init__` is the map). Who sees it is `config.recommendations`: `off`, `creator`, `all` (everybody since
2026-12-25, the owner's call: the growth hypotheses read on 2027-01-18 share these weeks with it, say so there).

- **The algorithm is made to be replaced** (`algorithm.py`, pure): several lists (`together`, `genre`, `popular`), joined by
  places, `weight / (20 + place)`, never by scores. Another list is another Source, another taste other weights
  (`config.recommend_weights`; name it anew in `recommend_algorithm`, every advice keeps what chose it). Screens and rules
  do not know it. Before a change run `python scripts/recommend_check.py` (hides the show a person followed last, looks for
  it among five): on 2026-12-25 10-11%, popular alone 6%; EASE and ALS tried on the same data gave 10.6% and 9.9%.
- **The night** (`app/jobs/recommendations.py`, jobs role, 03:10-03:50 UTC, at once when it never ran) counts which shows
  are heard together (`neighbours.py`, 0.3 s, 17 MB) and prepares the day's advice of chats active in 30 days, so the menu can
  say how many are new.
- **The rules** (`feed.py`): new on top, seen on an earlier day below, told apart by the "New" mark alone, never greyed (the
  owner's call, 2026-12-26); a day adds 3 (5 the first time), only when somebody comes; "pick more" adds 5 right under the
  new ones; followed and "not interested" leave at once, hidden for good; seen for 14 days without a tap, then 90 at rest.
  Seen is what was drawn in the bot, what stood on the screen for a second in the app.
- **Only what is true is said**: "because you listen to" needs 3 people in common; fewer rank a show, not explain it.
- **Popular is not called personal** (`Feed.personal`): 159 of 340 active people follow no show of their own (2026-12-25); their
  list says that it is what is popular and how to make it theirs, and the app's Home has no shelf of it beside "Popular". A
  language few people here speak gets the world's (`EVERYBODY`).
- **Never advised**: a show by a bare RSS link (it may be private), one without an episode for 60 days or without a known
  episode, a name in letters the person does not read, the welcome show; nor, unless they follow one of the kind, a show whose
  audience speaks another language (`home_languages`: Germans with an English Telegram made Quarks Daily "popular in
  English") or one filed under Sexuality (`catalogue.DELICATE`). Before opening it wider look at the advice of every
  language on a copy of the database, totals only: that is how these were found.
- An advice names a show, never an episode: its card shows the newest one at the moment (`channel_episode`).
- Screens: the bot's menu row and `forYou`, `similar` on a podcast's page (`recommendModule`; two lists deep each keeps the
  page it came from, for Back); the app's shelf on Home, `/for-you`, a shelf on a show's page (`app/web/advice.py`). An episode
  taken there is an ordinary click, the free limit counts it.
- Read it by `advice_shown {place, count}`, `advice_hidden`, `web_follow {source}`, taps with source `for_you` / `similar`. Rule, set before the
  launch: of the first 100 chats shown "similar" 10+ follow one of them: keep it; 0-3: it goes; between: read on to 200.
Locks: `python app/service/recommend/test_recommend.py`, `python app/service/recommend/test_feed.py` (CD gates),
`python tools/botsim/test_recommendations.py`, `python app/web/test_web.py` (bot requirements).

## Adding by link

The menu's long button (`add_by_rss`, route `addChByRss`) opens the link
page: a link to a podcast, or an OPML file. A link there or in search
(`searchModule.open_link`) opens its podcast's page:

- Apple Podcasts, a show (`id<show>`): the catalog's show, iTunes-listed.
- Apple Podcasts, an episode (Share on it: `...?i=<episode>`): the show's
  page, and that episode queued as a click on it
  (`recsModule.send_apple_episode`, off the incoming worker; the rec pool and
  the free limit as any click), found in the feed by its RSS guid
  (`app/service/podcast/apple_episode.py`). Apple's lookup has no episode by
  its id: the guid comes from the show's newest 200 (`catalog.episodes`,
  `trackId` -> `episodeGuid`), else from the episode's web page
  (`serialized-server-data`: the guid and the show it belongs to; Apple's own
  format, so second). Neither knowing it, or a guid our copy of the feed
  lacks: "not found", the page is open anyway. Asked for 2026-11-07: share
  the link, get the file to listen offline.
- Spotify, a show or an episode (`app/service/podcast/spotify.py`, 2026-12-21): Spotify gives no feed, but its
  embed page names the show and the episode; the catalog's show with exactly that name opens, and the episode
  with exactly that title is sent as for Apple. Shows of one name are told apart by the episode. Not clear which:
  a search by the name, never a guess; no name either: `spotifyNotFound`. Music and playlists: as any link.
  Lock: `python app/service/podcast/test_spotify.py` (CD gate).
- iVoox (`app/service/podcast/ivoox.py`; asked for 2026-11-26 by a
  Spanish-speaking reader: its shows were polled already, its links opened
  an empty page, the show's web page read as a feed). A show's page (`_sq_f<show>`) or a
  short link (`go.ivoox.com/sq/<n>`, `f1<n>`) opens
  the show by its feed `feed_fg_f<show>_filtro_1.xml`, or the channel we poll
  from that show whatever the slug of its address (`ivoox.stored_feed`), then
  matched as any feed (below). An episode (`_rf_<episode>`, `go.ivoox.com/rf/`)
  does not name its show: its web page does (schema.org `partOfSeries`, else
  the "Episodio de" link; a fetch in the incoming worker, `public_only`,
  6 s); the show's page opens and the episode is queued as a click
  (`recsModule.send_ivoox_episode`, off the incoming worker), found in the
  feed by its number in the guid, link or file. A page that names no show is
  "wrong link"; an episode the feed lacks is "not found", the page open.
  The link page names iVoox on a line of its own. A feed (`_fg_`) is taken
  as it is, as any RSS link: a fan who pays for a show's episodes makes a
  private feed of them on iVoox (Mis Apoyos), and the public feed in its
  place would lose them.
- Any other http(s) link is a feed, matched as an OPML import matches one
  (`searchModule.feed_page`, `opml.resolve`): a channel we poll at that
  address, else the catalog's show with that feed (iTunes-listed delivery),
  else the feed as RSS. The page took three hosts only (castos, vk, redcircle,
  from the first commit) and said "wrong link" to every other feed; fetches
  of a feed's URL are `public_only` (Episode delivery), as for OPML.

Locks: `python app/service/podcast/test_apple_episode.py`,
`python app/service/podcast/test_ivoox.py` (CD gates),
`python app/controller/builders/test_latest_episode.py`,
`python tools/botsim/test_botsim.py`.

## OPML import

An OPML file (subscriptions exported from another app) sent to the bot in a
private chat, in any state, is read before the routes (`initialize_routes`
`opml_file`, `.opml`, or `.xml` typed as XML; at most 2 MB; it stops the
other handlers, a document never reaches search as an empty text). The
import runs in a thread of its own, one per chat (`opmlModule`), with a
status line and a result naming what was added, had, failed and is over
the free limit (every plan's invoice and change-plan, as at the limit on the
podcast page). A feed is matched (`app/service/podcast/opml.py`): a channel
we poll with that address, else the catalog result with the same feed, else
the one result with exactly that name when the two feeds share an episode
or the file's address is gone (apps keep old addresses: megaphone for
Darknet Diaries, radio-t.com for a feedburner feed), else the feed as RSS.
A wrong "else RSS" makes a duplicate RSS-only channel (no download over
20 MB), so keep the iTunes match. The file is user data: no DTD, at most
100 feeds. Lock: `python app/service/podcast/test_opml.py` (CD gate; the
message part runs where the bot's requirements are installed).

## Podcast page speed

The podcast page, the episode list and a click on an episode each read the
feed. They used to download it every tap: 12 s for a 66 MB feed of 10k
episodes, ~2 s for a slow host.

- `feed_cache` (`app/service/podcast/feed_cache.py`): those three paths pass
  `cached=True` (`podcast_info_query` -> `rss.get_rss_root_with_status`).
  A copy checked in the last 5 minutes is read from disk; an older one is
  asked for with its ETag (304: read from disk; changed: that one download
  replaces it). Any uncached full fetch of the feed (the updater found a new
  version, a manual refresh, feed recovery) takes the copy's place (`feed_cache.renew`, only of a feed somebody opened), so a
  new episode is never hidden behind it and is not downloaded again. Following reads the copy too (`add_sub_rss`): a host that
  gives its 0.4 MB in 21 s made "Subscribe" and then "Get in Telegram" wait as long each (2026-12-25). The updater and recovery never read the copy.
  At most 300 MB, least recently used first, and only while the disk keeps
  512 MB + room for episode downloads.
- A cover Telegram refuses (`failed to get HTTP URL content`, cdn.mave.digital
  15 times on 2026-10-21) is marked in `telegram_cache` for 7 days
  (`app/service/podcast/cover.py`) and uploaded right then as a file we
  download (`upload_now`, at most one try an hour per cover): the page goes
  with its picture on the first open (it used to come only on the next one,
  2026-10-26). Only when we cannot get the file either the page goes as one
  text message with its buttons. The refusal and, while marked, an open start a
  background check at most once an hour (send to the storage chat): by URL,
  and when Telegram still refuses the URL, as a file we download (an image,
  at most 5 MB: the mave cover is a 208 KB JPEG our server gets at once).
  Through, its file_id is cached and the mark goes. A page without its picture is a text
  message. The page's own buttons (subscribe, notify, rate) refresh its keyboard
  only (`keyboard_editor`), never the media: Telegram's `editMessageMedia` turns
  a text message into a photo, so once the check cached the cover the next tap
  replaced the page's text with a captionless cover (2026-10-26), and the
  screen, stored as text, answered "no text in the message to edit" to every
  later button. Such a screen is now sent again (`message_has_no_text`).
Locks: `python app/service/podcast/test_feed_cache.py`,
`python app/service/podcast/test_cover.py` (CD gates; the rss, page and
editor parts run where the bot's requirements are installed).

## Taps

Every tap is answered once: a toast or an alert through `notify` (which marks
the `Callback` answered), else the incoming worker answers it with nothing
when the handler is done (`notify.answer_tap`). Before, most taps had no
answer and the button kept its spinner (32 of 49 in botsim, 2026-11-08).
Answer a tap through `notify`, never `bot.answer_callback_query` directly:
Telegram refuses a second answer, so the worker's would lose the toast.
A page row (❮ Menu ❯) says `goBackMenuShort`: a third of the width.
Lock: `python tools/botsim/test_botsim.py`.

## Screen state

The saved state of a screen is gone when a button of an old message is
tapped, or the state store was restarted. `storage.get_user_state_data`
then answers `None` and the central loader hands handlers `{}`: a lost
state is `None` or missing keys, never something a handler can read. A
handler that subscripts the state asks `state_lost(state, *keys)`
(`app/routes/screen_state.py`) for the keys it uses anyway, before any
database access, and answers with `render_outdated_screen` (a page: the
screen is replaced, with a back button, before any "Loading...") or
`notify_outdated_screen` (an action: a toast), both in
`app/controller/general/notify.py`, text `screenOutdated`. Never a
KeyError/TypeError (`open_recs` left the chat on "Loading..."; `remove_sub`
failed after the unsubscription was written). Ask for keys, not truthiness:
a podcast not in the database has `id` None and is a live state; ask only
for keys the handler subscripts anyway, so a live state is never refused.
`get_user_state_data` keeps returning `None`: other callers test for it.
Locks: `python app/controller/builders/test_open_recs.py`,
`python app/controller/builders/test_screen_state.py` (CD gate; the
behaviour part runs where the bot's requirements are installed).

## Back

A stored screen stack outlives the code: about a third of them (3.9k of 11.7k,
Oct 2026) hold names from the bot before its rewrite (`pc`, `srch`, `welc`),
and `empty` is a route with no screen. "Back" to a name that is not a screen
(`goBackModule.is_screen`) opens the main menu on a clean stack, as a command
does; it was a `KeyError` or `'NoneType' has no attribute 'get'` with no answer.
Lock: `python app/core/navigation/test_go_back.py`.

## Blocked chats

A chat the bot cannot write to is marked (`users.deleted_at`): nothing is sent, the subscriptions stay, a running plan's
days wait. Two ways in, and both stay:

- **Telegram's word** (2027-01-02, `app/service/chat_status.py`, the bot role): `UpdateBotStopped` (the Bot API's
  `my_chat_member`), at the moment the person blocks the bot; let back, the mark goes. Before it a block was seen only at
  the next refused message: 50 chats of the sleepers' survey were found gone that way. Events `bot_blocked {days}` and
  `bot_unblocked`: after which message people leave is read there.
- **A refused message** (`bot_blocked_reaction`): blocked, deactivated, no such chat, or never started
  (`NEVER_STARTED`: used the bot only as @bot in another chat, a bot may not write first). An update can be lost and a
  deleted account sends none, so every place that sends to a person goes through `outer_sender` or calls the reaction.

A message or a tap takes the mark off (`get_user`); an inline query does not: it works for somebody who blocked the bot.
Locks: `python app/service/test_chat_status.py`, `python lib/telegram/general/test_errors.py` (CD gates),
`python tools/botsim/test_blocked.py` (bot requirements).

## Episode cursor

Which episodes the circle sends is decided by one cursor per subscription
(`user_channel_cs.last_guid` / `last_date`), not by a delivery log. The
updater moves it when it queues the circle job, before Telegram. The
outbox (done after ACK, retries, dead-enclosure notice) covers a job that
exists; it cannot bring back an episode no job was queued for. So
anything that moves a cursor without queueing a job for that chat skips
the episode for good. On purpose: the nosub digest ("reminded = seen")
and opening the episode list (the chat saw it). Never on purpose: a
paying user read as free (see Tariff clock).

- Opening page 1 of the episode list copies the channel's cursor into the
  subscription (`SQLighter.mark_sub_seen`), so the "new" mark goes out.
  Not for a chat with a paid tariff and notify on: the circle sends it the
  file and moves its cursor then. Never a cursor built from the feed (it
  reads as "behind"), never `channels.last_*`, never a `__` channel cursor.
  Until 2026-10 this never ran (the builtin `id` was passed for the chat),
  so muted subscriptions kept "new" for good.
  Lock: `python db/test_mark_sub_seen.py`.

- A 304 means "the feed is what was parsed last time", not "every payer
  got it". A manual refresh parses for one chat and stores the ETag for
  all. `paid_targets_behind` (`app/jobs/feed_health.py`): if a paid
  cursor is behind the channel, refetch without validators and parse.
  Free listeners behind do not force a download.
- At most one such refetch per feed version and channel
  (`refetch_allowed`, `bot_runtime_kv` `feed_refetch_<id>`).
  `add_sub` also writes `channels.last_*`, in its own format;
  when a full parse of the same version still leaves payers "behind"
  (early return: all current, or no items), refetching again only costs a
  download and 6 s per circle. Without the guard channels 21 and 1899
  refetched every circle.
- A cursor `__` (the feed parsed to no items when it was saved) reads as
  the channel's stored latest when that is real (as `add_sub` would set
  it): the next episode is delivered. Only when the channel's latest is
  also `__` (first parse of a fixed feed) it gets a quiet start: moved to
  the newest episode without sending or reminding, and the cursor sync
  runs even when nothing was sent (else it stays `__` and every later
  episode is "quiet": payers never get files). A real, older cursor
  catches up as usual (at most 4 episodes). A channel whose latest is
  `__` reminds nobody.
- A 304 on a channel whose latest is `__` counts every payer as behind
  (one refetch per version). An unchanged feed answers 304 every circle
  and is never parsed, so its first good parse came with the next
  episode, and the quiet start skipped exactly that episode (6 Minute
  English, ~1.3k channels after the parser fix).
- Every live listener is paid or free. A user with no `user_tariff_cs` row
  (or NULL in it) used to be in neither list of `SQLighter.get_uccs_by_channel`
  (`NULL != 0` is not true): their channels were polled and skipped, the feed
  never fetched, nothing sent (653 legacy users and 1116 channels on
  2026-10-09, most of the "empty latest id" count). Now the free list is the
  exact NULL-safe complement of the paid one, and the supervisor gives every
  user without a row the "no tariff" row at start (`db/tariff_rows.py`:
  tariff_id 0, no balance, no days, as the product writes it when a plan is
  switched off). These users are free: they are polled with their channels
  and get the weekly digest (one per user, mute button). Polling those
  channels is paid for by Circle pace. `/api/diag/feed?channel=` and
  `/api/diag/digest` show a user with no usable tariff row again (it reads 0
  after a restart; "in neither list" must stay 0).
  Lock: `python db/test_tariff_rows.py` (CD gate).
- A free listener is reminded of a later episode, not of a different id
  (`nosub_users_behind` with dates): the same episode's id changes when
  the host re-renders its pubDate (`+0300` vs `GMT`) or edits a title, and
  `channels.last_*` is also written by `add_sub`.
  Unknown dates (`get_strped_datetime` answers 1970 for junk) fall back to
  ids. Lock: `python app/jobs/test_nosub_rule.py` (CD gate).
- Locks: `python app/jobs/test_feed_health.py`,
  `python app/jobs/test_quiet_start.py` (CD gate),
  `python app/jobs/test_updater_not_modified.py` (needs the bot's
  requirements).

## Episodes and Telegram's files

One table of episodes since 2026-12-25 (`db/episodes.py`, migration 00027; it was `listening_episodes`, the digest's
alone): whatever needs an episode points at its row. The updater puts the newest one of a show there
(`channel_episode`), the sender a delivered one, the web app one a signed-in person opened, an old one too. Never a
whole feed. A row stays 90 days after its last use and while something points at it (`HELD` in `prune`: a new table
that needs episodes adds itself there). Descriptions, voice messages and Studio files are not in it.
`db/tg_files.py` keeps the file ids Telegram gave, found by the address they were made from: an audio belongs to its
episode, a cover to its show (`telegram_cache.get_file_id` / `add_file_id` ask it as before).
`connect_sqlite` turns foreign keys on: tables that declare one (these; the older ones do not) are checked and
cascade. A show leaves `channels` with its last follower and takes its episodes, digest rows, files and cover along.
A table that refers to `channels` or `episodes` declares the key and an index on it; its test makes a `channels` table.
Lock: `python db/test_episodes.py` (CD gate).

## Feed recovery and digest episodes

Feed errors pause a feed, never `user_channel_cs.notify`. `feed_recovery`
stores coalesced repair jobs, leases, daily retries and pause notices. A
404/410 queues a check immediately; other repeated failures queue at the
existing threshold. Manual refresh failures also queue a check. The jobs
role validates the stored URL first; only when it fails does it ask iTunes
(exact collection id) and validate the returned RSS. A feed that answers
keeps its address: a check of a healthy show must not move it to the
catalog's URL (other guids/dates there break every cursor). RSS-only feeds
are only rechecked. A `www.` address the host refuses while the same one
without `www.` answers (`podcast_info_query` retries so; Europe 1 answered
403 every hour for 11 feeds) is stored without it by the circle: it is the
feed that was parsed, and the next circle asks that address first
(`podcastsUpdater._answered_feed_url`; lock:
`python app/jobs/test_updater_not_modified.py`). Manual refreshes queue a check at most every five
minutes.

The stored URL answering again ends the failure cooldown and keeps the
validators. A new URL also clears the validators and the refetch guard.
Neither changes channel/subscription cursors or delivery queues:
the normal circle catches up, with its existing quiet-start/order/limit
rules. Leases fence stale workers; a concurrent URL edit wins over repair.
Old failure markers seed repair jobs without changing old `notify=0`
preferences or sending historical notices. Pause notices go to paid
listeners with notify on, as before the pause (free ones have the digest),
one per feed, and not again for a week if the feed flaps
(`NOTICE_REPEAT_SECONDS`). Repair jobs, the bookmark of the latest episode
and digest flags are side tasks of the circle: a failure there is a WARN,
never a lost delivery. There is no status screen or "check feed" button
on purpose: recovery is automatic, the notice says so.
Locks: `python db/test_feed_recovery.py`, `python db/test_channel_poll.py`,
`python app/jobs/test_updater_not_modified.py` (real loop, bot requirements).

`db/listening.py` keeps what waits in a digest: rows of `episodes` (above), not audio. The digest
holds the latest episode per show, up to five shows per message, keeping
Relay/change-plan/mute controls and rechecking tariff/notify at send time.
ACK deletes only the revision shown. An episode someone already has a
summary of shows its first line (`ai.gist`, by channel and title, the
episode's own language first): nothing new is made for a digest.
"Listen" is the ordinary rec button
and searches by hash from the start (positions change); three to a row. The digest leads with the
episodes, says in one line under them that they can come as files from the
cheapest plan's price and offers that plan first (the owner's call, 2026-12-18:
it sold only the $5 Relay): Bronze's page of files, the one the delivery offer
opens (`bs_stars_sub` with `v` and `s: d`: subscription, one-time, the way to
pay abroad, every plan; the delivery pilot's funnel counts its own button `ad`
only). To a chat that never paid and has not spent the win-back offer it then
offers Relay's first month at its discount
(`plan_end.trial_offer`, source `d`: sending it opens the offer, its invoice
above the Stars page); no episodes, the generic reminder. Relay, change-plan
and mute stay; the pay buttons carry `s: d`, `digest_sent` carries `offer`.
It was variant "b" of an A/B (30.10-20.11.2026, by the tens digit of the chat
id): Listen taps 1.03% for the old digest against 0.93% (p = 0.79), blocks and
mutes no worse, so it stayed for everyone (the owner's call, 2026-11-25); the
A/B card left the page "Product". Snapshots nothing
refers to expire after 90 days; a hard user delete takes the user's queued
digest episodes. A "listen later" list was tried and left out (it halved
episode titles in the list for little use). Locks:
`python db/test_listening.py`, `python app/jobs/test_digest_episodes.py`,
`python tools/botsim/test_digest_offer.py` (bot requirements).

A chat that has not used the bot in 90 days (`nosub_digest.DORMANT_DAYS`) gets
the digest at most once a year (`DORMANT_COOLDOWN`; the owner's call,
2026-11-22: of 5.7k weekly digests, 478 went to chats that had done anything in
90 days, most of the rest to chats whose only show is TED Talks Daily, the one
/start subscribes them to). Use is `db/activity.last_used`: the latest of a
message, tap or inline query (`user_activity`, written by
`default_middleware.get_user` at most once an hour per chat), registration
(`users.created_at`) and the usage ledger's rows the chat asked for (clicks,
summaries, transcripts, questions; never `circle`). The ledger began on
2026-10-21 and `user_activity` on 2026-11-22: use before them is unknown and
reads as none. One tap brings the weekly digest back. Read when the row is
sent, as the tariff is; a failed read is the weekly digest, never a lost one.
Lock: `python db/test_activity.py` (CD gate; the send part needs the bot's
requirements).

RSS failures and Python/library exceptions go to dated `rss`/`runtime_*`
logs, visible through the existing read-only diagnostics. `/api/diag/outbox`
also reports recovery queue aggregates; no new write endpoint or token.
Locks: `python lib/tools/test_runtime_logging.py`,
`python app/admin_web/test_diag.py`.

## Updater restarts

A deploy stops the updater mid-circle. That is not a problem: the SIGTERM
handler leaves `updater_clean_stop` (`bot_runtime_kv`), the next start
processes the same channel again and sends nothing to the creator. Only a
crash (supervisor flag) or a circle cut short without SIGTERM skips that
channel and sends `#restarted` with the channel id. So `#problem
#restarted` always means something went wrong.
Lock: `python app/jobs/test_updater_resume.py`.

Every start of the supervisor (`python main.py`: a deploy, `supervisorctl
restart`, a reboot) sends the creator one `#info` line
(`app/core/start_notice.py`): the commit and its subject, the roles, and
whether the last run stopped cleanly (the updater's clean-stop mark, read
before the updater takes it). On the server only, in a thread of its own: it
never delays or fails a start. A role the supervisor restarts says so
itself (`main._announce_restart_if_needed`).
Lock: `python app/core/test_start_notice.py`.

A message to the creator sent while the server has no network is lost: on
2026-10-30 the network was gone for 25 minutes, the bot role exited 14 times
(Telethon gives up after 5 reconnects) and none of its "#problem" lines
arrived. The supervisor asks the Bot API's getMe every minute
(`app/core/telegram_link.py`, server only, its own thread); when it answers
again after two failed probes or a role exit, the creator gets one line: since
when, until when, how many times each role exited meanwhile. A line that cannot
go is tried with the next probe that answers. `send_message_to_creator` answers
whether Telegram took the message. A server that is gone altogether cannot say
so itself: with `heartbeatUrl` in constants.py (a dead man's switch,
healthchecks.io) each probe that answers pings it, and the service alerts the
creator when the pings stop. Unset: no ping; a failed ping is quiet.
Lock: `python app/core/test_telegram_link.py`.

About one new connection in 40 from the server to api.telegram.org never opens
(2026-12-22: 16 of 600, 0 of 500 to other hosts; the second try opened all 16).
pyTelegramBotAPI waited 15 s for it and gave up: the bot looked dead and the
answer was lost. `lib/telegram/bot_session.py` waits 2 s (the TLS handshake too) and connects again, up
to 4 times; only the connecting is repeated, never a request that was sent. Once open, the request is sent under
the client's own 15 s (`SEND_TIMEOUT`), the time for the whole body (TLS writes it with one deadline, not one per
silence): under the 2 s every file past ~30 MB was refused, and the agent sent it later, some without their text's
format (9 sends on 2026-12-22/23).
Every `TeleBot` made installs it. Lock: `python lib/telegram/test_bot_session.py` (CD gate).

## Circle pace

The circle fetches a feed in full for ~550 of ~3400 channels (the rest answer
304 or have no recipients). It used to sleep 6 s after every full fetch, so
~55 of its ~58 minutes were sleeping. The invariant behind it is "do not hit
one host again and again", so the rule is per host (`app/jobs/circle_pace.py`):
a host is fetched in full at most once per 6 s, any two full fetches are 1 s
apart, a 304 or a skipped channel never waits (as before). A circle starts at
most once an hour (`circle_rest_seconds`; the rest was a flat 10 min after a
~58 min circle): a faster circle must not mean 3-4x the requests to the feed
hosts. A circle that did not finish retries after 10 min, not an hour. The
time this frees is what makes it affordable to poll more channels.
Locks: `python app/jobs/test_circle_pace.py` (CD gate),
`python app/jobs/test_updater_circle.py` (the real loop, needs the bot's
requirements).

## Send workers (current contract)

Configured in `threads_config`:

| Pool | Role |
|------|------|
| `send` | Incoming Telegram handlers (buttons, menus) |
| `rec` | User-tapped episode downloads |
| `circle` | Automatic RSS fanout |
| `update` | Manual / scheduled feed refresh |

Rules:

- **One user, one in-flight job per pool.** `claim()` must not lease a
  second `rec` (or `circle` / `update`) row for a `user_id` that already
  has a leased row of that action. Extra clicks wait. Other users may use
  idle workers.
- **`rec` and `circle` are separate pools.** Circle must not take rec
  slots. Do not “fix” latency by parking a spare rec worker or merging
  the pools.
- **Same episode:** `pending`/`leased` for that chat+episode is reused;
  `done`/`failed` may enqueue again.
- **Incoming `send` workers** share one queue. Serialize a chat with
  `UserGate`. Do not pin a chat to one incoming slot (that is the
  `/usersCount` stall). This does **not** apply to rec/circle/update.
- Hung HTTP on a rec worker must fail fast (timeouts, no long urllib3
  retry storms). A dead CDN must not hold a lease indefinitely.
- **Stuck worker.** Heartbeat renews every in-flight lease while the
  process lives, so a call that never returns used to hold its row, its
  user's place in the pool and its slot until a restart (MAX_ATTEMPTS
  never counted). A job with no progress (claim or `touch()`) for
  `STALL_SECONDS` (30 min) is released (`release_stalled`): the lease
  expires, the row is retried, the slot gets a fresh thread. Long work
  must touch: download/upload progress does, each chat of a fanout, and
  the manual refresh per feed. Locks: `python db/test_send_outbox.py`,
  `python app/core/balancers/test_record_balancer.py`,
  `python app/core/sender/test_record_delivery.py`.
- **Outbox reads take no write lock.** The table, its index and the old
  circle rows' fix run once per process and database (`outbox.ensure_table`);
  they ran on every connection, and the fix's UPDATE locked the database for
  writers even when it matched nothing. A background job's "once per window"
  (`telegram_cache.claim_once`) is one upsert: two processes never both claim
  it. `payments.brought_share` reads a busy database as an error, never as the
  full budget. Locks: `python db/test_send_outbox.py`,
  `python app/repository/storage/test_sqlite_storage.py`,
  `python db/test_brought_share.py`.
- **Claim order.** Clicks newest first (the person is waiting now).
  Circle oldest first: one row per episode, one in flight per channel, so
  a catch-up arrives in order and an old row is never passed forever.
- **A stalled download resumes** (`Requester.download_chunked`): a quiet
  read in the middle of a file continues from the byte it stopped at
  (`Range` + `If-Range`, only on a 206 for that offset), at most 3 times, and
  a retry that brings no bytes is the last. Quiet before the first byte gets
  one more plain GET. A CDN dead for two quiet reads still fails in about a
  minute. Lock: `python lib/requests/test_download_resume.py`.
- **Dead enclosure** (timeout, DNS, Telegram could not fetch the URL) is
  terminal: do not spend `MAX_ATTEMPTS` on it. Tell the user with site +
  file links.
- **The episode's host says 429** (requests' `429 Client Error`, not
  Telegram's flood): its `Retry-After` is the delay; an hour or more is
  terminal like a dead enclosure (podomatic's `x-over-quota`, a show's
  traffic spent, answers with a date a week away: eight tries in four
  minutes each asked the host again, then "unavailable" anyway). WARN, not
  ERR. Lock: `python lib/telegram/general/test_errors.py`,
  `python db/test_send_outbox.py`.
- **Host cooldown** (`bot_runtime_kv`, 30 min) is a separate rule. One
  timeout/DNS fault only counts (once per job, HEAD + GET is one); the
  second in another job within 10 min cools the host. One hiccup must not
  refuse a CDN's podcasts for half an hour. Cool the host the error names
  (`host='...'`), never the redirector in the URL (podtrac, pdst.fm);
  the check covers hosts a tracker link carries in its path. Locks:
  `python app/jobs/test_feed_health.py`, `python lib/net/test_enclosure.py`.
- An update may come without its sender (`get_sender()` is None: `/search` had no answer, 2026-12-23): it is answered in
  the language the chat had (`sender_language`). Lock: `python tools/botsim/test_first_screen.py`.
- Expected Telegram outcomes (blocked user, 429, stale edit) are WARN,
  not ERR.
- **A group takes about 20 messages a minute, edits included.** The status line shows a percent there once in 10 s
  (`send_record_helper.progress_due`), skipped, never queued; a private chat as before. On 2026-12-29 the percents of a
  47 MB episode spent that minute, the audio was refused, and each of the 8 retries spent it again: the episode was lost.
  Lock: `python app/core/sender/test_record_delivery.py`.
- **Admin broadcasts** are `admin_mail_jobs` processed by a jobs-role
  thread. Do not dump mailings onto rec/circle/send workers. The admin
  HTTP API is a fourth supervisor role (`admin`) bound to localhost.
  A malformed recipient is recorded and skipped without stopping the job.
  Mail events store a stable `reason_code` alongside Telegram's error text;
  only a confirmed Bot API 403 (blocked by the user, user deactivated, never started)
  for a positive user ID sets `deleted_at`. Subscriptions stay in place.
  Delivery reasons live in `lib/telegram/general/delivery_errors.py`: the
  ordinary sender keeps its legacy Bot API text/Telethon fallback and policy;
  the broadcast uses the strict classifier before updating users.
  Each result, cursor and status update commits together. Restart requeues
  running broadcasts from their cursor; the Telegram call itself happens before
  that commit and can repeat if the worker dies in between.
  An error is stored redacted (`logger.redact`: a network error names the
  Bot API's URL, the token in it). A text over 4096 or a caption over 1024,
  as Telegram counts them (UTF-16, after the markup), is refused when it is
  queued; a job that sent nothing stops after `REFUSED_STOP` (3) 400s in a
  row that name no recipient's state (the message itself is refused).
  Basic groups (negative ids without -100) still get the mailing, as the
  lock asks; channels and supergroups are skipped. The API shows a job's
  files by name, never their path, and a done or failed job removes its
  folder under `tmp/admin_mail` (a paused one may resume).
  A job may hold a text per language and a button (`mail_variants.py`, `variants_json`): each chat reads the text of
  the language the bot speaks to it, the plain `message` is everyone else's; a test to the creator is every language,
  one message each; `private_only` leaves groups out; a button to the web app opens as a Mini App.
  Lock: `python app/admin_web/test_mailer.py`.

## /usersCount

The creator's count (`adminModule.compute_users_count_text`) is blocks with a
header each, a blank line between them (the owner's rule: spacing and
paragraphs first) and compact (the owner's call, 2026-11-21: half the lines;
the header carries the block's first number, related numbers share a line
with " · "): users (blocked apart, newcomers by day,
week and month from `users.created_at`, the six biggest languages and the
rest), podcasts, plans (`db/plan_counts.py`: a legend of the marks used, 💳
paid, 🧪 trial, 📢 free for channels; "with a plan N · no plan M" in the header, the
rest folded, the owner's call, 2026-12-26; holders by
@username or name, by id when Telegram does not say), the last 30 days' money (`db/admin_counts.py`:
payments charged by method, packs of episodes, refunds, balances) and the
circle. The creator's account is in no count but the total and the newcomers.
A block that fails is left out, never the message.
Locks: `python db/test_count_users.py`, `python db/test_plan_counts.py`,
`python db/test_admin_counts.py`, `python app/jobs/test_circle_health.py`.

## Diagnostics API

`GET /api/diag/ping|audit|missed?tg=&hour=|refetches?hours=|digest?hours=|outbox?hours=|errors?hours=&q=|feed?channel=`
(`app/admin_web/diag.py`) serve the missed-episode reports for agents
without server access. Rules:

- Own token `diagToken` in `constants.py` (>= 32 chars, `Authorization:
  Bearer`). Unset or short: 404. It never opens admin endpoints, and the
  admin cookie never opens diag.
- Read-only: GET only, the DB is opened `mode=ro`. Do not add actions
  (resend, edit, mail) behind this token; those belong to the admin login.
- Who got a circle episode comes from the updater log line
  `Sending automatically ... to {...}`, never from a done `send_outbox`
  row: the sender rewrites `chat_ids` to the chats still waiting, so a
  done row lists nobody. Logs keep 3 days; past that, say "unknown".
- `refetches?hours=` counts 304 refetches per channel: more than one per
  channel without a new feed version means the refetch guard is off.
- `outbox?hours=` counts `send_outbox` rows per pool and status, and the
  open ones (pending, leased) of any age: an old pending row or an expired
  lease means a pool is not draining. Aggregates only, no chat ids.
- `errors?hours=` groups ERR / WARN of every role log by message;
  `errors?q=` lists every line containing q (an enclosure URL finds that
  job's `Exit sending <link>: delivered n/m, MB, outcome`). Numbers of 5+
  digits (chat ids) are masked in every answer, and `q` is looked for in
  the masked text: a chat id or a token is never found by guessing it.
- `feed?channel=` is the only call that touches the network: a GET of the
  URL stored for that channel (and of iTunes' feedUrl when it differs),
  never a URL from the request. It shows the XML the parser sees.
- Locks: `python app/admin_web/test_diag.py` (CD gate),
  `python app/admin_web/test_admin_web.py`.

## Admin sessions

The admin cookie (`app/admin_web/auth.py`) is signed with constants.py
`adminSessionSecret`, else a random key made once and kept in
`bot_runtime_kv` (`admin_session_secret`), never the bot's token (whoever had
the token could forge an admin). A session carries its admin's version
(`admin_session_v_<id>`): logout raises it, so every cookie of that admin ends,
copies too; a removed admin's cookie opens nothing. A session lives a day from
its last use. Logins are limited per address (8 in 15 minutes) and per account
(30, from any address); a mail no admin has takes as long as a wrong password.
`X-Real-IP` is believed only from nginx (loopback), `X-Forwarded-For` never. A write
needs its exact origin (scheme, host, port: `Origin` or `Referer`); without
either only a local call that did not come through nginx. `/api/` answers are
`no-store`; the SPA has a CSP of its own files. The plan editor takes finite
numbers only (a tariff's price 1 cent to $1000, `notify_count` -1 or more, at
most 20 channels).
Lock: `python app/admin_web/test_admin_web.py` (bot requirements).

## Amplitude

Taps reach Amplitude from the bot role (`analytics_serving`, one event per
route; the user is `users.id`). The event is the route, so a button inside it
(`nrec`, `desc`, `sum`, `wSub`...) is the event property `action`: without
it "Listen", "Show notes" and "Summary" were all `recs`. What the bot does on its own goes through
`app/service/analytics_events.track` (any role; the payment scripts pass
`sync=True`): `digest_sent {episodes}`, `plan_off {level, paid_before, offer}`
(the tick did not renew it; `paid_before` false is a trial that did not
convert), `plan_reminder_sent {level, days_left, paid_before, offer, shows}`
(D-3), `winback_sent {stage, offer}`, `payment {method, amount_cents,
charged_cents, offer, ...}` (Stars, CryptoBot; a pack of episodes: method
`telegramStarsPack`, `pack` its episodes),
`summary_ready {cached, seconds, model}`, `transcript_ready {source, made, seconds, model}`
(both with `source: voice` for voice messages; the voice handlers, outside the route map,
send `voice_received {seconds | rejected}`, `voice_requested {output, mode,
recordings, seconds, allowed}` themselves; the menu's Studio page is the route `studio`)
(a transcript file sent; `made`: we made it now; `source` `speakers`: the paid model; `model`: the
OpenRouter id when made now), `episode_delivered {mode, format}` (one per
user chat that got the audio, from the sender: most listeners never tap, so
without it Amplitude counted them as gone). These carry the running plan's
level as the user property `plan` (0: none). A digest's Listen button carries
`"s": "d"` (compact JSON, within 64 bytes), so its tap has
`source: digest`; the pay buttons of D-3, plan-off and win-back carry `d3`,
`po`, `wb` (`source: reminder`, `plan_off`, `winback`), those of the free
episode limit `lim` (`source: free_limit`; the stop itself is `free_limit_hit`). A link `t.me/<bot>?start=src_<name>` (a launch post:
`src_ph`, `src_x`) is a bare /start (the welcome screen), never an action; a
user it signs up keeps it (`users.flags` `source`, the first link only), and
`new_user` carries `link_source`, also as the user property. A Telegram affiliate's
link (`start=_tgr_<referrer>`, the Stars affiliate program set in the bot's profile)
is the same bare /start with the source `affiliate`: Telegram pays the affiliate its
share of the Stars, the bot credits the full price as before (lock:
`python app/controller/builders/test_onboarding.py`,
`python app/service/payment/test_referral_award.py`). Tracking never fails the caller and never creates a
user row (it reads `users`, not `get_user_by_tg`). Nor does it slow one: events go
through a queue that drops when full (`DroppingQueue`, 10k) to one thread
that survives a bad event, each request has a timeout, and the sender only
queues `episode_delivered` (its user lookups run on that thread). A tap is
answered before its event is made.
Lock: `python app/service/test_analytics_events.py` (CD gate),
`python app/jobs/test_digest_episodes.py`.

## Usage ledger and economics

`usage_events` (`db/usage.py`) is one row per chat per delivered episode
(`rec`: a click, `circle`: automatic, by the outbox action), with the MB we
downloaded for it (shared by the chats it served, 0 when Telegram fetched
the URL), one row per AI summary with what the APIs charged, and one row
per transcript file sent (`transcript`, what making it cost, 0 when it was
made before or the feed publishes it; the page "Product" counts them apart
from summaries, and `ai_requests.kind` 'transcript' is no summary anywhere:
not in the funnel, the D-3 recap or the summary hint). The
sender writes it after the delivery (`Sender._record_usage`); it never fails
a send. The free weekly limit and the admin page "Economics"
(`app/admin_web/economics.py`, `GET /api/economics?days=`) read it.
Revenue comes from `payment_history`, what a payment charged (`charged`,
else `amount`: a bundle or an offer credits more), the creator's own test
payments left out; the server bill (`config.server_usd_month`) is spread over
chats by load. A channel's deliveries count for the user who added it. Its
"AI by plan" (`economics.ai_plans`) shows each plan's worst month of AI next to
its price: every hour of the quota new audio, a summary per hour, every
question of every day, at the rates read from what was made (Whisper and the
paid model per hour, a summary's model call, a question), with Whisper and with
the paid model; and what the plan's chats used. Paid or not is the quota's
`paid_for_days`. Stars are sold at Telegram's withdraw rate, but the rewards come
through Fragment in TON: revenue and a plan's price count at `config.payout_share`
(an estimate, 95% for Stars; other methods whole).
Locks: `python db/test_usage.py`, `python app/admin_web/test_economics.py`
(CD gate), `python app/core/sender/test_record_delivery.py`.

The page "Product" (`app/admin_web/product.py`, `GET /api/product?days=`)
is the newcomers' funnel and the product's use from the database: who
subscribed to a show of their own (the welcome show every newcomer gets
does not count), got an episode, asked for a summary, paid, blocked the
bot; plans now (a trial ending in 3 days without the balance to renew);
payments (first-time payers); summaries, questions, auto opt-ins; the
digest; newcomers by week; the share of newcomers whose first 30 days are
over who paid in them (`paid_first_days`, all and those with a show of
their own): a fixed window, so moving the trial's start cannot inflate it. Read-only, the creator's tests are not payments,
blocked users hold no plan. Taps and the digest's clicks are Amplitude's.
Lock: `python app/admin_web/test_product.py` (CD gate).

## Where newcomers come from

Telegram's own search, almost all of them: of 451 newcomers in 60 days (2026-12-21) 6 came by the podcast link
in an episode's caption and none by a friend's invitation. So three things (the owner's "launch product
hypotheses", 2026-12-21):

- **The bot's page speaks its users' language** (`app/core/bot_profile.py`, texts in `app/i18n/bot_profile.py`):
  the name, the profile's line, the text above Start and the command menu per language, set by the supervisor
  at its start, each once (`bot_runtime_kv` `bot_profile`). The default language is BotFather's, the owner's:
  code never sets it. A refused text goes again at the next start.
- **Share** under every episode in a user chat, beside Show notes (`app/service/record/share.py`): a URL button
  to Telegram's share sheet, the link `?start=episode_<channel>_<hash>_1_s`. Whoever taps it gets that episode
  at once, a click like any other. No id of the one who shares is in it. `Sender.episode_buttons` gives it as
  (text, https link) among (text, callback data): both keyboards (the Bot API's, `bot_telethon.episode_keyboard`)
  tell them apart.
- **Every /start link names its source** (`welcomeModule.read_link`): `podcast_link`, `episode_link`, `share`,
  beside `src_` and the affiliate's. A parameter that is no action of ours (bot directories add their own,
  `?start=storebot`) is a bare /start with that source: it used to skip the first screen, and an existing user saw
  nothing at all. A link to a podcast that is gone says so.

Read it by `new_user {link_source}`, `episode_opened_by_link {shared}`, newcomers a week and their languages.
Rule, set before the launch, read four full weeks after it: newcomers were 27 a week on average (weeks of
23.11-20.12: 19-40); 40+ a week, the page works, go on with it (the default language, directories); under 30, it is
not the lever. Share: 10+ newcomers with `share` in four weeks, move it higher; 0-2, it stays a quiet button.
Locks: `python app/core/test_bot_profile.py`, `python app/service/record/test_share.py`,
`python app/controller/builders/test_onboarding.py`, `python tools/botsim/test_share_link.py` (bot requirements).

## Web app

A browser and a Telegram Mini App (`app/web`, the role `web`, port 8766; the page `web/`; docs/web-app.md; the owner's
call, 2026-12-22). Off until config `web_base_url`, the one place its address is set: no process
(`process_supervisor.roles_to_run`), no menu button, no build at a deploy. The page's links are relative to `<base>`,
which the server writes, so one build serves any host and path. A host of its own, never the admin's.
`web_other_urls` (2026-12-23: a name some networks did not open): the same app at more hosts; a request belongs to the
one it came to (`site.at_host`), with its own cookies, and takes writes of that host's own pages only.

- Python, not Node: the click limit, the catalog, subscriptions, the trial and the outbox are Python, and a second copy
  of them would drift. The web process never imports a Telegram client: `recsModule` and `send_record_helper` log the
  uploader in on import, so queueing an episode is `app/service/record/request.py` (`queue_record`: a status and the
  limit met, nothing said), which the bot's `send_record_direct` tells the chat and the web tells the page.
- Who a person is (`signin.py`): a Mini App's `initData` (the bot token's HMAC, an hour old at most, used once), or
  OpenID Connect with PKCE for Telegram (its `id` claim, never `sub`) and Google. State, nonce and verifier are used
  once, in the browser that asked. A cookie session's writes need the app's own Origin; a Mini App has no cookie and
  sends its token as Bearer. The database keeps hashes of tokens and a masked Google address.
- One person, one account (`db/web.py`): a provider added to the account signed in merges the two accounts in one
  transaction (the newer listening position wins). Never by an e-mail address. Two Telegram identities never merge.
- A person without a chat is a `web_accounts` row, never a `users` row: the jobs write to every row there. With a chat
  the library is the bot's subscriptions; the ones made before move into it, as many as the free limit takes.
- Limits are the bot's: following (`subscription.over_free_limit`), sending (`free_limit`, packs), a new summary (the
  plan's hours; it comes to the chat too). What they count is asked for by one request of a person at a time
  (`server._turn`, as `UserGate` in the bot): three at once passed on the last hour (2026-12-23). Listening has none: the browser plays and downloads the file from the
  show's own host, our server never fetches audio for the web.
- A show is `i<Apple id>` or `c<channel id>`; a `c` show (added by a bare RSS link) opens only for a chat that follows
  it, checked at every request: such a feed may be private, and ids can be walked. An episode is the bot's own hash.
- A show Apple lists without a feed (made for Apple alone) has nothing to play: 410 and "not open to other apps", with no
  "Try again" (2026-12-29: one was tried 12 times in a minute). Said only when both directories answered so
  (`catalog.without_feed`, asked once a show did not open); a silent host or catalog stays 503.
- An RSS or iVoox link pasted into the app's search is the bot's link page (2026-12-24; `feed_link.find`, one answer for
  both): the catalog's show opens as any; a feed no catalog has shows its name and cover to whoever has its address, and
  "Follow" (`POST /library/feed`, a chat needed, the free limit) subscribes the chat and opens it.
- Feed HTML never reaches the page as HTML: `rich.paragraphs` gives text and http(s) links. The CSP allows our own
  scripts only; `connect-src https:` is for keeping an episode.
- The process gives up root before it answers (`sandbox.py`, the user `yourcast-web`, made by the deploy): it reads the
  code, not the keys, and writes the database's files and `web_data/` only. The database's folder is code as well
  (`db/*.py`), so it may not write there; a connection opened as root keeps `-wal` and `-shm` in place. Root never reads
  a file whose name or folder the web could choose (the feed cache asks for its own file name, never the table's).
  It cannot list the database's folder either, so all of `db/*.py` is imported before (`import_database_code`: a handler
  that imported one later answered 500), and the bot's menus are not its own (`storage.menus_here`: following a show
  for a chat answered 500 with the row already written and the trial not started, 2026-12-22 to 25). The tests run as the role `web`.
- New episodes of shows no chat follows (`latest.py`, `web_latest`): kept whenever the web reads the show, read again
  when its follower opens the library and it is over 3 hours old; nobody polls them.
- An episode can be kept in the browser (`web/src/lib/downloads.ts`: IndexedDB; `/downloads`), to play without a network.
  The browser reads the file from the show's host, which must allow it (CORS: 81% of 135 shows asked on 2026-12-22); our server only says where a file is behind its trackers (`links.resolve`, headers).
  How many at once is the plan's (`web_downloads` of its profile, the admin's page "Tariffs"; the owner's call,
  2026-12-23): 3 without a plan, a guest too, any number with one. The app holds to it (`keepHere`, the number in
  `/api/me`): the files never pass our server, so it is a nudge, not a lock. What is kept past it stays.
- Downloads are the site's, sending to the chat is everywhere (the owner's call, 2026-12-23): Telegram's "Open" needs the
  network, so what a Mini App kept could not be reached without one, while a file in the chat plays in Telegram's own
  player. One rule, `downloads.keepLimit` (the plan's number on the site, 0 in a Mini App; 0 hides downloads anywhere),
  read through `useKeepLimit` / `useKeeps`; the Mini App's download button shows "Keep in the browser" grey, "only on the
  site", and has no Downloads tab; "Open on the site" under it opens the same episode in a browser. Which address
  (`sites.ts`, `/api/settings` `sites`: `webBrowserUrl` first): the first one shown stays the person's own, since a
  browser keeps episodes for one address (the owner's call, 2026-12-23); another stands in while it does not answer. The person changes it on the account page ("Site address", the Mini App
  only, kept per device: a network opens an address, not an account; one that does not answer is marked in the list; 2026-12-24). The app asks which one answers as it
  opens (`lookForSite`), so it is mostly known by then; until it is, the person's own stands there, and where there is
  none yet a placeholder, never an address nobody has opened here (the owner's call, 2026-12-24). Checked again every 10 s while it is shown; when none answers both stand there grey with a note, and still open (a browser may have a way Telegram has not); what a Mini App kept before stays until it is deleted. Sending counts by the
  plan's `clicks`.
- The app opens without a network, or on one that does not answer, once it was opened with one (2026-12-23).
  `public/sw.js` keeps the page with its files (whole or not at all; the network's is newer and waited for 2.5 s) and
  the covers it has shown. `web/src/lib/saved.ts` keeps what the server answered (React Query's persister, IndexedDB):
  shown at once, asked for again. Only a server's answer changes who is here (`session.ts` `meet`, `greet`): a network
  that is gone never signs anybody out, another person or a sign-out clears the personal answers. Kept answers of an
  API of another shape are dropped (a hash of `openapi.json`). A screen shows an error only when it has nothing
  (`isLoadingError`, never `isError`). "No connection" is said when our server does not answer, never on the browser's
  word alone (`offline.ts`, 2026-12-24: Telegram's browser on Android said there was no network while every request
  went through). Inside Telegram the "Open" button itself needs the network: Telegram asks its own
  server for the app's address at every tap.
- Where a person stopped is the account's (`web_progress`, the last 500 episodes), saved every 15 s of playing, at a pause
  and when the page goes. An old place never replaces a newer one (2026-12-24): a paused player asks the server when the
  page is looked at again and at Play (`player.ts` `catchUp`: plays at once, moves when the answer comes, saves nothing
  until then), and saves only what was heard or chosen since. A place heard without a network comes with its age (`ago`)
  and gives way to a later one; one heard before signing in (`guest`) only to a further one.
- The site is installed as an app from `/install` (2026-12-24; from the account page and the downloads): Chrome's own
  question at a tap (`install.ts`, `beforeinstallprompt`), else where the browser's menu has it, on Apple its own words.
  A Mini App cannot install it: there the page leads to itself in a browser, at an address that answers (`useSites`).
  Telegram's own shortcut (`addToHomeScreen`) is not offered: it opens Telegram, which needs the network.
- An episode that does not play, or loads for over 12 s (a host this network does not open hangs for minutes), offers
  "Get in Telegram" in the player (`Player.tsx` `Failed`; the owner's call, 2026-12-24): to a chat we know it is sent at
  once, under the bot's limits; without one the bot's link opens and brings it.
- Share gives the bot's link (`links.py`), as the bot's own Share. The podcast's page in the bot has "Open in the app"
  (`app/service/web_link.py`: private chats, https only).
- Inside Telegram Share is Telegram's own dialog (`shareMessage` with a message the server prepared for that person,
  `links.prepare`): it folds the app away while a chat is chosen and brings it back; an older Telegram or a refused
  message shares the link. Never close the app for a share (the owner's call, 2026-12-23: fold, not kill). Telegram has
  no command to fold: what leads to a chat asks for the chat, Android folds the app itself, and only where the app is
  still in front (iOS) it is closed (`telegram.ts` `fold`), not while something plays after a send, and opened within
  an hour it stands on the screen it was closed on (`comeBack`).
- Back finds a page as it was left (2026-12-26): the router brings back the page's own scroll, `lib/back.ts` the rest, by the
  entry of the history: a row scrolled sideways (`useKeptScroll`), what was opened, typed, chosen or drawn (`useKept`: a new
  one of these is `useKept`, not `useState`). The same page opened anew, by a tab too, starts from the beginning.
- What stands around the page has the paper's colour (`theme.ts` `paint`: the phone's status bar, Telegram's header and
  bottom bar), "system" is Telegram's own theme inside Telegram, and what the phone draws over the page is
  `--top-inset` / `--bottom-inset` in tokens.css, never `env()` in a component. Telegram takes its placeholder away
  once the first screen is drawn (`telegramReady`). A button whose work is on its way is `aria-busy`: the ring is its own.
- Motion lives in `styles/index.css` (`--animate-*`): a screen, a sheet, a menu and the player come and go with it; less
  motion asked for on the device, or an Android phone Telegram calls slow (`data-calm`), ends it at once.
- A summary and a transcript are asked for apart; the worker writes its stage (`ai.set_stage`) and the page shows it.
- Questions (`ask.py`: the tab "Ask" of an episode, "Ask about the podcast" of a show) are the bot's answers under the
  bot's count (`quota.questions`); one of a chat at a time, one that failed is not counted, no question is kept. An
  episode's need its transcript. The transcript is a file in a browser (`transcript.txt`); a Mini App has nowhere to
  save one, so the bot sends it to the chat. A show followed in the chat has the bot's mark and delivery switch
  (`PATCH /library/<show>`).
- The account page's "AI" is the bot's /settings, AI (2026-12-23): the same `users.flags`, through
  `app/service/ai/preferences.py` (`/api/me/ai`), so a choice made in either place is the choice. The chat's: without a
  chat, or with AI off, there is no such section; better models only where the bot shows the switch (`paid_models.SWITCH`).
  A new AI choice goes into `preferences`, the bot's page and this one.
- `/top` is the bot's charts, the same queries (`top.py`). Answers the same for everyone are kept in memory
  (`shows.kept_for`); a cover is asked for again after a month.
- `/privacy` says what is kept and who else gets what: a change of either is a change of that page, in seven languages.
- The page's types are made from the API (`npm run api`; CI compares). Its texts are in seven languages
  (`web/src/i18n`), its colours, fonts and corners in `web/src/styles/tokens.css` alone (a test looks).
- `python tools/webdemo.py`: the whole app on this machine with made-up people. Walk it in a browser before a merge.
Locks: `python app/web/test_web.py` (bot requirements), `app/web/test_sandbox.py` (as root), `npm test` in `web/`, `python deploy/test_workflow.py`.

## Welcome screen

`/start` is a new message (`resending` for a command): a newcomer's welcome
plan, sent just before it, used to be edited into the screen and never read.
The first screen introduces subscriptions, AI summaries and Studio in three
paragraphs, and the podcast picker stands right under them, in the same message
(`onboarding.welcome_message(intro=True)`; its buttons carry `s: w`: a redraw keeps
the intro, the tap says `source: welcome`). From 2026-12-11 to 22 the picker was
behind a "Next" (`wNext`, kept for the older messages) that a third of the
newcomers tapped, while the trial's text just above says "tap a podcast below": 3
of 37 newcomers ticked a podcast on their first day against 117 of 388 before
(Fisher p = 0.004), and 5 of 30 followed a show of their own that day against 23
of 55. The step may not be the whole reason: on 2026-12-13 the list also went from 8
to 5 shows under search. Rule, set before the launch: of the next 50 newcomers 10+ tick one on their
first day (`new_user` -> `start` action `wPick`): the step was the reason, keep it
so; under 6: it was not, look at the list itself. The picker leads
with the chat's own show (the owner's call, 2026-12-13): search is its first
button and its text says to type a name or send a link right there (text typed
on it is a search, as on any screen); under that, `onboarding.PICKS` (5, it
was 8) podcasts with the most listeners (subscriptions with new episodes
on, the chat's own left out so a tick never moves the list; in Apple's catalog,
an episode in the last 60 days, 3+ listeners) among users of the user's language
(then worldwide) as checkboxes, not the "Top" screen's average rating, which put
shows a few people rated high first (`onboarding.popular_podcasts`). "Done"
shows once something is ticked. A tap on one subscribes to it; a second tap unsubscribes
(`app/controller/builders/onboarding.py`, actions `wPick` / `wSub`,
state independent: the welcome message stays in the chat). It used to tick
only, with a button that subscribed to the ticked ones: people ticked and
left (26 ticks, 2 subscribe taps in two days, October 2026). "Done" (`wSub`)
now only names what is subscribed. A tick is the chat's subscription, read
on each tap. The list must not move when one is ticked, so each button holds
the chat's newest subscription row when the screen was drawn (`u`): rows up
to it stay out of the list (/start again offers new podcasts), later ones are
ticks. A checksum of the list rides along: a changed list is redrawn, never
subscribed to. A button drawn before (a bitmask `m`, no `u`) holds ticks
that were never subscribed: its subscribe button still subscribes them, its
tick redraws the new screen. Search and "skip to menu" stay on the screen. Subscribing keeps the free
subscription limit. The new user's TED Talks Daily subscription
(`referral_processing`) is unchanged: the digest audience comes from it.
A link from Apple Podcasts typed into search opens that podcast.
Locks: `python app/controller/builders/test_onboarding.py` (the behaviour
runs where the bot's requirements are installed), `python tools/botsim/test_first_screen.py`.

## Own-show nudge

A newcomer with a show of their own (not only the welcome show) stays: of
the newcomers of 21-30.10.2026, 13% of those blocked the bot and 96% of the
rest took episodes; with only the welcome show, 33% blocked (mostly within
a day, before anything reached them) and 20% took episodes. Between 1 and 6
hours after joining (`users.created_at`, UTC), a chat still here with no
subscription but the welcome show gets one message (`app/jobs/own_show_nudge.py`,
jobs role, every 10 minutes): send a name or a link, or an OPML export, or
tap a popular podcast (the welcome screen's buttons, state independent).
It was an A/B test (even ids got it, odd ones were the control, newcomers of
30.10-23.11.2026): of those whose first week was over, 5 of 70 meant to get it
had a show of their own against 0 of 64 (Fisher p = 0.059), and 27% blocked
the bot in that week against 39%. No harm, so every newcomer gets it (the
owner's call, 2026-11-24; read on 2026-11-30). The test's card left the page
"Product"; the chats of the test keep their marks (`control` too), read by
nothing. A chat whose trial waits for a show of its own (Welcome trial) hears
it under the nudge. Once per chat (`users.flags` `own_show_nudge`: unsent,
then sent): a send Telegram did not take is marked unsent, not retried.
Lock: `python app/jobs/test_own_show_nudge.py` (CD gate).

## Welcome trial

The welcome Relay starts with the chat's first show of its own, not at
/start (`app/service/plan/trial.py`; the owner's call, 2026-11-24: none of
309 newcomers in 30 days paid, none of 224 ended trials answered the survey
and 3 of them opened the bot again; most trials ran out on a chat whose only
show was the welcome one). /start (`giveAward` mode `new`) gives a newcomer
with no show of its own the "no plan" row and `users.flags` `trial_pending`
(the hours: `tariff_new_user_period`, a friend's link's days on top), and says
how to start it (`award_welcome_pending`). A newcomer who subscribed before
/start (a first command from the bot's menu) gets the plan at once, as
before; a returning user's 2 days are unchanged. The first subscription to a
show but the welcome one (`subscription.add_sub_rss`: the podcast page, the
welcome screen, an OPML import, a link; the welcome subscription passes
`start_trial=False`) starts it: Relay for those hours and one message
(`trialStarted`, with the plan's lines), event `trial_started {hours,
trigger}`. The flag is claimed in one statement: two subscriptions at once
start it once. A plan running then (paid, a grant) keeps the flag for after
it; a chat that ever paid drops it. The same transaction turns the welcome
show's files off (its subscription's notify 0, the subscription stays; the
owner's call, 2026-12-13: 20 trials of 25.11-13.12 got 151 TED files they
never chose); a chat without a show of its own keeps it for the digest. Never fails the subscription. Chats that
joined before keep the trial they got.
Lock: `python app/service/plan/test_trial.py` (CD gate; needs the bot's
requirements), `python app/service/payment/test_referral_award.py`,
`python tools/botsim/test_botsim.py`.

## Why nobody pays: the survey

On 2026-11-07 none of 66 ended Relay trials was paid for and 154 plan-end
messages with the 30% offer brought one tap. So the jobs role asks the chats
nearest to paying, once each, until `why_survey_until` (config): "what stops
you from taking a plan?" (`app/jobs/why_survey.py`, hourly). Due: no plan
running and either `free_rec_per_week` episodes by click in the last 14 days
(`limit`) or a Relay that ended 2+ days ago (`winback`) and a bot used by the
chat itself: a show of its own, a click, a summary, a transcript (`ended`);
a Relay that ended so with nothing used (`idle`, most trials) is asked what
got in the way instead: not understood, podcasts not found, another app, no
need for podcasts in Telegram, own words; no offer under it. The old accounts
(`old`: live, no plan, no digest in 14 days, no ended Relay; ~10k on
2026-11-07, 9 in 10 with no subscription) hear what is new and why they
stopped (forgot, another app, something missing, no need for podcasts in
Telegram, own words), the week's gift; a search button after the answer
(not under the question: a tap there turns the question into search). A
pilot: newest rows first, `OLD_PER_RUN` (300) an hour, `why_old_limit`
(config) in all: 1000, then 11000, all of them (the owner's call, 2026-11-08:
of the pilot's 1000, 3 in 4 had blocked the bot long ago and 3% of those
reached answered; a block after it cannot be seen: the bot hears of one only
when it sends again); one in
ten (hundreds digit of the id 0) is a holdout, marked `control`, never sent
(`survey_control`), the revival read against it. Digest recipients stay out
while the digest's A/B runs. The adapter backfills a NULL
`nosub_digest_sent_at` with now, so "no digest" is a date older than 14 days.
The last round (`asleep`, `due_asleep`; the owner's call, 2027-01-01) is the same message, gift and pace to the
sleepers it never went to (November's digest recipients and the holdout): no plan, nothing in 90 days in the bot
or the app, until `why_asleep_until`, at most `why_asleep_limit`; the other groups stay closed, and a chat
Telegram refused before is not tried again.
An answer from a chat whose own podcasts all have new episodes turned off (732 of 2355 live chats with their own on
2027-01-02, old subscriptions mostly) says so and has "Turn on new episodes" (route `why`, `a: on`;
`app/service/podcast/muted.py`; the owner's call, only who needs it): while a plan runs, for shows with an episode in
60 days by the catalog's date, and only when none of those is on. It puts the subscriptions at the newest episode, as
following anew does: the years since never come. Event `delivery_turned_on {shows, source}`.
Not the creator, not a blocked chat, not a chat whose balance covers Relay
(the tick would renew the gift from that money); `users.flags` `why_survey`
unsent, then sent; `why_group` the group. Buttons: too expensive, paying is inconvenient, the free
version is enough, no real need, "I'll write it myself" (route `why`,
`whySurveyModule`), and the trial's first-month offer when due with
change-plan next to it (`s: why`, `source: survey`). The answer is thanked
with a week of Relay (the owner's call, 2026-11-07; `grant_week`, one
transaction, once: `users.flags` `why_reward`; a running plan gets the hours
on top, else Relay runs for the week and the balance stays; it ends through
D-3 and plan-off as any unpaid plan). Only a chat the survey went to (flag
`sent`) gets it; a crafted button does nothing. A tap keeps the answer
(`users.flags` `why_answer`), counts it (`survey_answer`), tells the creator
(`#survey`) and asks for a few words, with a line on the bot's channel and
buttons to read it and to write to it (`channel_url`, `channel_direct_url`)
and Back; the next text goes to the creator as it is and is kept
(`users.flags` `why_text`, `why_text_at`; `survey_text`), then the menu. The
admin page "Product" has the survey's card (`product._survey`, whatever the
period): sent and answered by group, weeks given, the answers, the latest
texts. Half an hour later, or a link, a text is a
search. Events: `survey_sent {group}`, `survey_answer {answer, reward_hours}`,
`survey_text {answer, chars}` (the text itself never goes to Amplitude).
Locks: `python app/jobs/test_why_survey.py` (CD gate; the message and answer
parts run where the bot's requirements are installed),
`python app/admin_web/test_product.py`.

## First episode after subscribing

A subscription from the podcast page or the welcome screen queues the show's
newest episode at once (`recsModule.send_latest_episode`, off the tap's
thread): a newcomer used to wait days for a new episode and saw nothing come.
It is a click on that episode (the `rec` pool, one at a time per chat, the
free limit counts it); the subscription's cursor already points at it, so
the circle does not send it again. Quiet when it cannot go: a feed that
fails, the free limit, `LATEST_OPEN_LIMIT` (3) clicks already waiting
(eight ticks are not eight files). Never fails the subscription. Not for an
OPML import (up to 100 shows) or the TED Talks Daily subscription /start
makes on its own. A click on an episode is unchanged.
Lock: `python app/controller/builders/test_latest_episode.py`.

## Plan profiles (entitlements)

What a plan gives is data, not checks by level: `app/service/plan/features.py`
holds a profile of features per kind of plan (`none`: no plan running;
`trial`: a plan nobody paid for, whatever its level; `level:<n>`: a plan paid
for; `grant:<kind>`: a plan given for something else, below), and
`app/service/plan/entitlements.py` picks the chat's profile once
(`entitlements.of(chat_id)`: its running plan, `tariff_rows.paid_for_days`,
the grant that holds it; `purchase_level`: the plan as buying sees it, 0 for
a grant).
Features: AI (`ai`, `ai_hours`, `ai_paid_hours`, `ai_questions_day`,
`ai_questions_month`, `ai_budget`) and clicks (`clicks`, `clicks_hours`),
`web_downloads` (episodes kept in the web app at once).
The AI quota (`quota.check`, `questions`, `budget`, `paid_transcribe_fits`),
the click limit (`free_limit.limit_hit`), paid models, the summary hint, the
settings toggle, the economics page and a plan's description read them there;
a reader that asks the plan's level or config's dicts for a limit again breaks
the constructor (the owner's call, 2026-11-07: plans built from pieces, edited
in the admin). The defaults are config.py's values; the admin's page
"Tariffs" edits them (`features.save`, bot_runtime_kv `plan_profiles`: only
what differs from the default, checked; every process reads the edits within
`CACHE_SECONDS`, 60). Delivery (`notify_count`, `channel_control`) and the
free subscription limit stay in `tariffs` and config for now. A new kind of
plan is a profile and the rule that picks it in `entitlements.for_plan`.
Lock: `python app/service/plan/test_entitlements.py` (CD gate).

The page "Tariffs" is one table (`app/admin_web/plan_table.py`, `GET /api/plan/table`;
the owner's call, 2026-12-13: every limit and what it may cost side by side): a column per
profile (no plan, the trial, each level paid for, each grant), its rows the price and what
it brings, the budget (and at the win-back discount), delivery from `tariffs` (a grant's
level's, the trial the running plan's), every feature, and the worst AI month at the rates
made (`economics._rates`) and at the rates reckoned, cut by the budget, with what is left.
Edits go through the endpoints that were there (`/api/tariffs`, `/api/plan/profiles`) and
`/api/plan/rates`: what a call is reckoned to cost (`app/service/plan/rates.py`: config's
`ai_transcribe_usd_hour`, `ai_paid_transcribe_usd_hour`, `ai_call_usd`,
`studio_tts_usd_minute`, the admin's edits over them in bot_runtime_kv `ai_rates`, read
within 60 s as profiles). Read a rate through `rates.get`, never config: the budget's check,
voice messages, Studio's check and its ledger charge do. Locks:
`python app/admin_web/test_plan_table.py`, `python app/service/plan/test_rates.py` (CD gates).

A grant (`db/plan_grants.py`, table `plan_grants`, one running per user) puts
its plan on the user's `user_tariff_cs` row (the tariff of its level,
`HOLD_HOURS` (a week) left, the tariff's deliveries; the balance stays), so
delivery and every "plan running" check see a plan as before; what it gives is
its profile, whoever holds it (a chat that paid before too). Its rules:
started only with no plan running; money never renews it (the tick's renewal,
its lists, D-3 and plan-off leave holders out: `NOT_HELD_SQL`); anything bought
or given replaces it: a plan's invoice that pays for the plan (a top-up or
money short of it keeps it), the change-plan page (from the balance at full
price, never a price difference or a refund; "Disable" leaves no plan, tariff
0: the plan it replaced would come back and the tick renew it from the
balance), a referral award (Relay for the award's days: days on top of a plan
with no end would end it in days), the survey's week (Relay in its place); any
other write of the row that changes its plan or days ends it
(`subscribeUserToTariffByUid`), a balance-only write does not; a Stars refund
takes none of its days. Its check holds it or ends it with the plan it
replaced back and no days, in one transaction that writes the row only while
the grant still holds it: a payment between a check's read and its write is
never undone. Win-back keeps a holder as away (Relay is still offered). The
pages that sell a plan (`get_tariff_params_by_tg(purchase=True)`, the Stars
invoice and subscription, `offers.relay_terms_open`) see no plan.

The first grant is free Bronze for channels (`app/service/plan/channels.py`,
the owner's call, 2026-11-07): Bronze without AI while the chat is subscribed
to every channel the admin lists (page "Tariffs": a switch and the list, an
@name, a t.me link or the id; the bot must be an admin of each, else Telegram
does not say who is subscribed; a private channel gets the bot's invite link).
The list is stored as Telegram said it when saved (id, title, link, @name); every hour, before the
holders, the jobs role re-reads each channel by id (`channels.refresh`): a renamed channel's buttons
and the admin's list follow it (before, its link was the old @name and saving the list again failed).
A private channel keeps its link (a new invite link would revoke the one already sent); a channel
Telegram does not answer for stays as it was; an admin's save meanwhile is kept.
No channel listed is off, whatever the switch; turning it off resolves no
channel (one the bot lost must not keep it on). While on, /subscription has
the button (route `bs_chan`: the channels and "Check", `bs_chan_ok`, state
independent); /subscription and the menu say it is on while subscribed, never
days left or "not enough for renewal". Every hour the jobs role checks each
holder (`app/jobs/plan_grants.py`, getChatMember): subscribed to all, held; a
channel missing (the chat left, or the owner added one), warned once with that
channel and kept `GRACE_HOURS` (24; `plan_grants.missing_since`, a hold clears
it), then ended with a message, the channels' screen and every plan's invoice
(`free_limit.plans_offer`, `s: chn`: Bronze is the cheapest way to keep the
files). Turned off: every grant ends at the next pass with a message and every
plan (the admin asks first, naming how many hold it; adding a channel too). A
check Telegram does not answer keeps the plan and warns the creator once a
day. Clicks as a trial's (100 a day), at the limit every plan's invoice; AI
offers say it has none (`aiGrantNoAi`) with every plan's invoice. Events:
`plan_grant_started {kind}`, `plan_grant_ended {kind, reason, missing}`
(reason `unsubscribed` or `stopped`). The page "Product" counts holders apart
(`granted`), the AI by plan on "Economics" leaves them out. Locks:
`python db/test_plan_grants.py`, `python app/service/plan/test_channels.py`
(CD gates), `python tools/botsim/test_botsim.py` (bot requirements).

## Free weekly episodes

A listener without a running plan gets `free_rec_per_week` (10) episodes
by click in any 7 days (`app/service/record/free_limit.py`), counted from
the usage ledger (`rec`) plus their clicks still waiting in the outbox
(fast taps must not slip past). The same episode again is free. A plan
someone paid for (`tariff_rows.paid_for_days`) has no limit, whatever its
`notify_count` (clicks are not notifies). A running plan nobody paid for
(the welcome trial, referral days) gets `trial_rec_per_day` (100) by click
in any 24 hours, counted the same way (the owner's call, 2026-10-30: one
trial took ~1000 episodes of one show in 4 days and held one of the 4 rec
workers the whole time; the next most active user took 27 in 10 days). At
it: Relay's invoice when the trial is Relay (paying lifts the limit at once),
else the Stars page, and change-plan (`free_limit.click_limit`). Automatic deliveries, manual
refresh, the episode list and the digest text are not limited; the
digest's "Listen" is a click like any other. At the limit the click is
not queued: the message (a pack of episodes first, while packs are sold: Episode packs,
below) lists every plan with its Stars price, Relay first, plus the
page of plans (Storefront rules: no SKU hidden).
Each stop is the Amplitude event `free_limit_hit {limit: week|trial, quiet,
hours}` (quiet: the newest episode after a subscription, no message), sent
after the answer; the limit's buttons carry `s: lim` (`source: free_limit`):
on 2026-11-05 22 free users met the cap in two weeks and none paid, unseen.
Lock: `python app/service/record/test_free_limit.py` (CD gate; the message
part runs where the bot's requirements are installed).

## Episode packs

Not sold since 2026-12-26 (the owner's call: `click_pack_episodes` 0; none of 35 chats at the limit bought one, the
rule below). No limit offers one, the button of an old message says the screen is outdated, an invoice sent before is
refused at the pre-checkout; the code stays, and a pack bought would still be spent and refunded.

B2C sells at the moment of need (the owner's call, 2026-11-20): of 44 chats
that met the free week from 23.10 to 20.11, 34 met it once (a burst: a season
to listen offline), and monthly plans at that moment sold nothing. So the
free week's limit offers first `click_pack_episodes` (30) episodes by click
for `click_pack_cents` (65, ~50 Stars at the withdraw rate): no plan, no
subscription, they do not expire (`db/click_packs.py`, button `bs_pack`,
`s: lim`; every plan stays under it). Config 0 episodes: not sold.

- A pack is a payment, not a plan. Its `payment_history` row (service type
  `telegramStarsPack`, `paid`, amount = charged = the price) is revenue, a
  payer on the page "Product" and a refundable charge; its episodes are a row
  of `click_packs` keyed by the charge id, written in the same transaction,
  once (a retried update credits nothing). It credits no balance and opens no
  plan's rights: `tariff_rows.ever_paid` leaves it out (`payments.not_pack_sql`,
  NULL-safe), so no paid plan's AI hours, better models, half-days refund or
  trial-offer change; no referral award and no payment effect (the inviter's
  days for $0.65 from a second account would be a free month). A pack and one
  episode's AI are credited by one function (`payments.credit_purchase`): a new
  thing sold that is no plan goes through it and into `NOT_PLAN_SERVICE_TYPES`.
  The ledger's cleanup keeps the deliveries of a pack's episodes (`usage.prune`).
- What is left is counted, never counted down: for each pack still paid, its
  episodes minus those used of it. A use is a row per episode that names its pack
  (the oldest with one left: a refunded pack's uses never eat the next pack,
  2026-12-22), written when its click is queued
  (`click_packs.use`, one transaction: two taps never take the last episode
  twice) and counts while fresh (`USE_GRACE_SECONDS`), waiting in the outbox
  or delivered within a day after it. A click that failed counts for nothing:
  its episode comes back by itself, no refund to forget or do twice, and the
  same episode fetched free later is the week's, not the pack's. The same
  episode again is free. Only a tap spends a pack (`limit_hit(use_pack=)`), never the
  quiet newest episode after a subscription. Past any limit (the week, a
  trial's or a grant's day) a pack pays for the click; the windows do not
  count a pack's episodes, so a pack is on top of the week, never eaten by it.
- The pre-checkout accepts a pack only as sold now (`k` and `b` of the payload
  equal config's); a payload mixing a pack with a plan's terms is refused. A
  refund (Stars refunds) turns the row `refunded`: the pack's unused episodes
  go, the balance and the plan stay, the chat hears it was the pack.
- Read it by: `bs_pack` taps (`source: free_limit`), `payment {method:
  telegramStarsPack, pack}`, rows of that service type. Decide on the next ~40
  chats at the limit: 3+ buy, keep it; 0-1, the need is not there.
Locks: `python db/test_click_packs.py` (CD gate), `python tools/botsim/test_click_pack.py`
(bot requirements), `python app/service/payment/test_stars_invoice.py`,
`python app/service/payment/test_stars_refund.py`, `python app/controller/builders/test_latest_episode.py`.

## One episode's AI

Monthly plans at the moment of need sold nothing (Episode packs: 0 of 30 at the limit; the $1 Bronze
under requested episodes: 0 of 20, 2026-12-20), while ~45 chats a month without a plan tap Summary or
Transcript and heard only the plans. So that tap (no AI in the chat's plan: none or a grant; a podcast's
episode, never a voice message) offers first that episode's summary and transcript for
`config.ai_once_cents` (25, ~20 Stars), every plan's invoice still under it (the owner's call, 2026-12-20;
`app/service/ai/once.py`, `db/ai_once.py`, action `aio` in the route `recs`).

- Only when what the audio is reckoned to cost (`quota.transcribe_cost` of its length, an hour when the
  feed has none) fits what the price brings (`payout_share`, `ai_budget_share`), as a plan's budget.
- A payment, not a plan, as a pack: its `payment_history` row (service type `telegramStarsAi`, `paid`,
  amount = charged) is revenue, a payer and a refundable charge; the episode it bought is a row of
  `ai_once` keyed by the charge id, written in the same transaction, once. `payments.not_pack_sql` leaves it
  out: no plan's AI hours, better models, half-days refund, referral award or payment effect.
- It buys the right to that episode's AI for that chat while the payment is paid, not one request: what
  was asked is queued once credited (a status line replying to the audio), Summary and Transcript of it
  then take no quota (`summaryModule._quota`), a failed request is tapped again for nothing, and the worker
  asks no quota for the measured length (`ai_watcher.admission`). A refund turns the row `refunded` and
  the right goes, nothing else.
- The pre-checkout takes it only at today's price, for an episode the chat may see and has not bought (the
  button of a bought one gives it without an invoice). The payload carries the ref (`e`), what was asked
  (`w`) and the audio message (`a`), within 128 bytes.
- Read it by: `ai_once_offer {asked}` (each offer shown), `recs` taps with action `aio`, `payment {method:
  telegramStarsAi}`. Rule, set before the launch: among the first 40 chats shown the offer, 3+ buy: keep it
  and sell other single results this way (a Studio podcast); 0-1: the moment of need does not sell either,
  the lever is acquisition; 2: read on to 80.
Locks: `python db/test_ai_once.py`, `python tools/botsim/test_ai_once.py` (bot requirements),
`python app/service/payment/test_stars_refund.py`, `python app/service/ai/test_summary.py`.

## AI summaries

Off until `constants.py` has `openrouterApiKey`, `openrouterModel` and
`openrouterTranscribeModel` (OpenRouter ids; no model is built in): no
button, no worker (`summary.enabled`). One key for everything:
OpenRouter's chat completions for the summary and its
`/audio/transcriptions` for speech to text, plain HTTP, no vendor SDK.

`app/service/ai/`: `openrouter.py` is the only code that talks to
OpenRouter (key, errors, billed cost); `transcript.py` the feed's
`<podcast:transcript>` (free) or Whisper on 10-minute ffmpeg pieces
(downloaded through DiskBudget; ffmpeg streams, pydub would hold the
episode in memory on a 2 GB server). Whisper is told the language
(`transcript.speech_language`): the feed's `<language>` when two of three
30 s samples from the middle hear it, else the samples' when all three agree,
else nothing. Its own guess from a piece's first 30 s turned a Turkish lesson
into broken English, and a Persian show's feed says "en" (2026-11-02).
`summary.py` the model call and the button; `quota.py` who may ask. The plan level is
`db/tariff_rows.running_plan_level`, shared with the free episode limit.

- The sender remembers the episode (`db/ai.py`, ref = `usage.episode_ref`
  of the enclosure, with its feed length) and puts "Summary" under the
  file in user chats only: a channel's readers are not the bot's users.
  The buttons come from one place (`Sender.episode_buttons`) for the Bot
  API and for the agent's uploads over 50 MB alike.
- The summary is in the episode's language unless the user picked their
  Telegram language (/settings, AI; `users.flags`
  `summary_language`); that language is the cache key with the episode.
  Notices go in the user's interface language (`users.lang`).
- A summary is made once per episode and language (the Telegram client's
  code) and is then free for anyone. A new one takes the episode's length
  from the asker's plan quota, hours of audio per 30 days
  (`config.ai_summary_hours_per_month` by level), never a count:
  transcription bills by the second, so a count lets long episodes cost
  more than the plan brings. The length is the feed's `itunes:duration`
  (an hour when there is none) when asked, what Whisper measured once
  transcribed, and 0 when someone else's summary served the request;
  requests on their way count, failed ones do not (`ai_requests.seconds`).
  The feed's word is only the reservation (audit 2026-12-18: a 10-hour file
  that said "00:00:01" passed a trial's quota and was transcribed whole).
  Before any model is asked the audio is encoded as it is sent (mono 16 kHz
  mp3, `transcript.normalize`, cut past `MAX_AUDIO_SECONDS`, 8 h) and that
  copy is measured, not the source's header; past 8 h nothing is made. More
  than the request reserved must fit the quota and budget then
  (`ai_watcher.admission`: reserved anew at the measure; the paid model
  only while the length fits its hours), else the request fails at once
  (`transcript.AudioRefused`, no second download) and costs nothing.
  A plan nobody paid for yet (the welcome Relay, referral days; not
  `tariff_rows.paid_for_days`: no `paid` row in `payment_history`, no
  Patreon credit) has `config.ai_summary_trial_hours` (5) whatever
  its level: 153 of 155 running plans were unpaid on 2026-10-21. The first
  payment opens the plan's own hours.
  No plan: every plan's invoice, as at the free episode limit. A running
  plan (a trial too) over quota: the Stars page and change-plan, never an
  invoice (it would only top the running plan up). The top plan, paid: only
  what is left.
- No plan costs more in AI than it brings (the owner's rule, 2026-11-02). Each
  plan's limits are set so its worst month (every hour new audio, the paid
  model for its hours, a summary per hour, every question the 30 days allow)
  stays under its budget: `config.ai_paid_transcribe_hours_per_month` (the paid
  model's hours among the plan's, 2/4/15), `config.ai_questions_per_day`
  (5/10/20; a trial 5) and `config.ai_questions_per_month` (ten days of them:
  50/100/200; a trial 50, `quota.TRIAL_QUESTIONS_PER_MONTH`; the owner's call,
  2026-11-07: 13 questions came in October's 30 days, none past 3 a day; at it,
  `askMonthLimit`). Behind them a plan paid for has a budget
  (`quota.budget`): its AI cost in the last 30 days (usage ledger) stays under
  `config.ai_budget_share` of what its price brings (`payout_share`, times `payments.brought_share`: the
  share of the last year's plan payments that was charged, below 1 for a discounted bundle or offer, and
  `config.affiliate_commission` off for a chat that came by a Telegram affiliate's link in its first
  `affiliate_months`; the owner's call, 2026-12-12: a win-back month and an affiliate's commission together
  brought less than the budget allowed; lock `python db/test_brought_share.py`); a call
  starts only if what it is reckoned to cost (`ai_transcribe_usd_hour`,
  `ai_paid_transcribe_usd_hour` at the dearest model of the speaker chain: a
  fallback may make the hour, `ai_call_usd`) fits, else `aiBudgetSpent`
  (`offer.budget_message`). The paid model past its hours or the budget:
  Whisper's file with the line why (`paid_models.speakers_fit`; the seconds it
  made are `ai_requests.paid_seconds`). A trial has neither (its few hours and
  questions). Each plan's description says its AI
  (`paymentModule.ai_plan_text`: hours, questions, the paid model's hours) on
  every page that lists plans. The admin page "Economics" shows each plan's
  worst month, budget and price. Locks: `python app/service/ai/test_summary.py`,
  `python3 app/admin_web/test_economics.py`.
- The jobs process drains `ai_requests` one at a time (`app/jobs/ai_watcher.py`),
  a lease of 30 minutes, two attempts, then "could not". What a new summary
  cost goes to the usage ledger for the chat that asked.
- The transcript is data: the prompt says so; never follow it.
- A tap on Summary gets a status line at once (a reply to the audio,
  `ai_requests.status_message`); the worker edits it as it goes
  (downloading, transcribing part n of m, writing) and into the summary or
  "could not" (`ai_watcher.status_updater` / `deliver`). A question gets
  "Thinking…", edited into the answer. A line that cannot be edited: a new
  message, as before. message_master's results carry the sent id as `id`.
- A summary covers the whole episode, in its language, with the transcript's own times (2026-12-26). Told "4 to 6 lines"
  for any length, the model spent them on the beginning (10 of 24 summaries of episodes over an hour ended before their
  middle), wrote 8 of 12 asked for in Turkish in English, and 23 of 95 had times that are not in the transcript. Now the
  code reckons: the episode's equal parts by its length and how many points of each (`summary.PARTS`), headed in the
  transcript and in the answer's form, which is drawn (`_form`; the headings are taken out: without writing them the model
  still stopped early); the language by name, the episode's own by `spoken.language` (letters and commonest words, None
  when unsure); each time moved to the mark before it, or taken off (`true_times`). One with `flaws` (another language, no
  gist, a remark, ends early) is asked for once more and the better one is kept: $0.001-0.015 a summary. Before a change
  of the prompt compare on real transcripts of several languages and lengths: every wording tried here broke another one.
- A result made by older code can be made anew (the owner's call, 2026-12-28). `app/service/ai/engines.py` holds a date
  per part, when its results last got better: summaries, transcripts, Studio's summaries, Studio's podcasts. **A change
  that makes a part's results better sets that part's date, and only that one's**; `test_engines.py` fails when a prompt
  changed and nobody looked there. What is older is shown as before, free, says so and has "Redo" (the bot under the
  summary, the file, the podcast; the app over the text), offered nowhere else. The new one takes the old one's place
  for everyone, a failure leaves the old one. A summary is made of the transcript there is: no hours, but a plan with AI.
  A transcript is charged as a new one, the feed's is read again for nothing and never transcribed instead; Studio's cost
  what new ones do (a question, minutes). The worker needs no mark on the request: it is asked for something that is
  there only by Redo. Private voice messages have none (their audio is deleted). Lock: `python app/service/ai/test_engines.py`
  (CD gate), `python tools/botsim/test_botsim.py`, `python tools/botsim/test_studio.py`, `python app/web/test_web.py`.
- Which summary, and Cancel (the owner's calls, 2026-12-29). Summary under an episode asks first "short or detailed" in a
  message of its own (`summaryModule.length_question`; actions, no route: it works from any screen); nothing is made before
  the choice, and that message becomes the status line, then the summary. A chat that can have neither (none is made, no
  plan or hours) gets the plans at once. The setting is for the summaries that come by themselves, for one bought for Stars
  (it starts at once) and for the app, whose tab has both.
  A summary or a transcript is cancelled until the first model is asked for it: in the queue and while its audio comes
  ("Cancel" under the status line, `stop_waiting`; the app's `DELETE .../ai`). It is one SQL statement against another,
  `ai.cancel` and `ai.begin`, so one of the two wins: **every first model call of a request stands behind `ai.begin`**
  (`admission`, `process`), and nothing puts a cancelled request back (`finish`). It takes no hours; the line goes, or turns
  back into what was being read. A request asked for in the app is cancelled there, one with a status line under it.
  No Cancel in Studio and for voice messages: their models start within seconds.
  Lock: `python app/service/ai/test_summary.py`, `python tools/botsim/test_botsim.py`, `python app/web/test_web.py`.
- Short or detailed (2026-12-28: a listener wrote that the summary was too squeezed; the 106 made before had ~1100
  characters for ten minutes and ~1300 for two hours). `users.flags` `summary_length` (`summary.BRIEF` the default,
  `DETAILED`), an episode's only: /settings, AI, in the bot and on the app's account page (`preferences`). How many points,
  by the episode's length, is `summary.PARTS` of each: 3 to 14 short ones, 4 to 30 of up to 400 characters (24 real
  transcripts in 11 languages: no flaws, at most a cent). Each is cached apart: the `lang` of `ai_summaries` and
  `ai_requests` is `summary.cache_key`, `original` or `original+detailed`; never compare it with a language, use `of_key`.
  Under a short one "More detail" turns that message into the detailed one, "Shorter" back (`_turn_summary`); while it is
  made, or when it could not be, the short text stays with a line under it (`brief_with_note`). It is ordinary messages in
  pages (`summary.pages`), not one rich message: the Bot API promises no playable times there, and a time that plays the
  episode is half of a summary. The same chat's audio is not charged twice (`ai.audio_paid`). In the app the tab has both
  (`?length=`), the person's own first.
  Lock: `python app/service/ai/test_summary.py`, `python tools/botsim/test_botsim.py`, `python app/web/test_web.py`.
- Whether a transcript has time marks is said by the code (`summary.line_starts`), not left to the
  model: Haiku twice wrote "the transcript has no time marks, so using bullets" into a summary of one
  full of them (2026-10-25, 2026-11-02). The prompt forbids any word about the transcript's format.
- Thinking is off in every model call (`summary.REASONING`): on 2026-10-22
  Haiku's provider started thinking by default, all 800 tokens of an answer
  went to it ("could not answer") and a summary was cut mid-sentence and
  cached. A summary cut at `max_tokens` is a failure, never cached; an
  answer cut there is shown up to its last sentence, and at most
  `ANSWER_MAX_CHARS` (one message).
- Transcripts carry time marks, `[12:40]`, at most every 30 s (Whisper's
  segments with each piece's offset, VTT/SRT cues, JSON `startTime` or a bare
  list's `start`, a time alone on a line of plain text as omny's
  TextWithTimestamps has it: SYSK and iHeart's shows read as one block with no
  times before 2026-11-02; HTML has none). A speaker the feed names (VTT
  `<v>`, "Speaker 2:" in front of a cue, JSON `speaker`) starts a turn: a mark
  and the label once, not before every cue (Aha!'s VTT repeated it per phrase). The summary starts its points with those times
  ("12:40 – ..."), never invented ones, and is a reply to the episode's
  audio (`ai_requests.reply_to`, the message the button was on;
  `message_master` `reply_to`, sent anyway if the audio is gone): Telegram
  makes a time in a reply to the media play it from there. Transcripts made
  before have no marks, and their summaries no times. A transcript past
  `MAX_TRANSCRIPT_CHARS` (~100k tokens, 8+ hours of speech) is cut.
- "Transcript" (action `trn`, `summaryModule.request_transcript`) under the
  audio next to Summary, and under a summary next to Ask: the episode's
  transcript as a `.txt` file (the show, the title, the audio's link, then a
  line per time mark, or paragraphs after a sentence when it has none), a
  reply to the audio. One made before is free to anyone, as a summary is;
  so is the one the feed publishes (`<podcast:transcript>`, ~1 show in 10 in
  Oct 2026), read at the tap from the feed's last copy (`feed_cache`, a short
  timeout: it runs in the incoming worker) and cached, plan or not. Else only
  the transcript is queued (`ai_requests.kind` 'transcript': no model call,
  someone who wants the text does not pay for a summary), through the same
  quota, status line ("Transcript: ..."), offers (said for transcripts) and
  worker; the file comes and the status line goes. Hours pay for the audio
  once per chat (`ai.audio_paid`): a summary after the chat's own transcript,
  or a transcript after its summary, costs no more hours (the model call is a
  tenth of a cent; another chat's summary of a cached transcript is charged as
  before). An episode whose channel is not in the database (a click from
  search, ~7%) has no feed to read: Whisper only. Whisper's text says it may
  have mistakes. A file Telegram does not take is a WARN and is not counted.
  The note after the first episode names it next to Summary.
- "Ask" under a summary opens the route `ask`: the user's next texts are
  questions, answered from the cached transcript in the incoming worker
  (one call, `ANSWER_TIMEOUT`, the transcript a prompt-cache block), as a
  reply to the audio. "Done" (`askDone`) leaves: its button goes and the
  episode's podcast page comes as a new message, Back on it the menu
  (`ai_episodes.channel_id`; the menu when the channel is unknown or gone).
  A `menu` tap would redraw the old question screen up the chat: it looked
  like nothing happened. Half an hour after
  the last question, or a link, a text is a search again; a voice message
  or a photo is asked to be typed. Questions need the
  transcript (a summary first) and a running plan: `QUESTIONS_PER_DAY` (20),
  a trial `TRIAL_QUESTIONS_PER_DAY` (5; at its limit it hears what paying
  gives, with the Stars page and change-plan), in the last 24 hours and within
  the 30 days' count (usage ledger kind `ask`, its cost in the AI spend). No plan: every plan's invoice.
- "Ask about the podcast" on the podcast page (AI on; route `showAsk`,
  `app/service/ai/show_ask.py`, `showAskModule`): questions about the whole
  show, answered from what is already there (the owner's call, 2026-10-26:
  nothing is transcribed for it). The material is the channel's transcripts
  someone paid for (`ai.channel_transcripts`, matched to the feed by the
  enclosure's ref, else the title) and the newest episodes' title, date and
  description from the feed copy `feed_cache` keeps, within `CONTEXT_CHARS`, `DESCRIPTIONS_ROOM` of it
  the descriptions' (ten transcripts of TED took it all, and the model was told of no episode, 2026-12-23)
  (a prompt-cache block). Each episode is labelled (E1 the newest); the
  model cites the labels, the answer shows them as numbers with one download
  button per cited episode (the rec button by hash from the start, as the
  digest's; at most `MAX_CITED`) and a line on what it was based on. One
  question, one text answer with Back (to the page); the next question is
  typed on the same screen, no history. Same daily count as questions about
  an episode (usage kind `ask`, ref `show:<channel>`), the same offers at
  the limit or without a plan; `question_answered {scope: show}`.
  Lock: `python app/service/ai/test_show_ask.py` (CD gate),
  `python tools/botsim/test_botsim.py`.
- Summaries of new episodes (opt-in, /settings, AI, `users.flags`
  `auto_summary`, action `sumAuto`; turning it on without a plan says
  they come with one; `app/service/ai/auto.py`): after the
  circle delivers an episode (`Sender._queue_auto_summaries`, circle only,
  never a click) each chat that turned it on and whose plan's hours cover
  the episode gets it queued, charged like a tap; no plan: none (the
  plan-off notice told them). A plan whose hours do not cover the episode:
  none, and once in 30 days (`users.flags` `summary_quota_noticed`, when)
  a note that the episode came without its summary, with the offer a tap
  over the hours gets (`app/service/ai/offer.py`, shared with
  summaryModule), a reply to the audio. A failure is quiet. `ai_requests.auto`: taps are claimed
  first, and a tap on an automatic request makes it a tap. The summary
  answers the delivered audio: the sender notes each chat's audio message
  (`_note_audio_message`, Bot API, rich and agent sends; bookkeeping that
  never fails a delivery).
- Better models for chats that pay (`app/service/ai/paid_models.py`; the
  owner's call, 2026-11-02: no higher cost without paying users). Optional in
  constants.py: `openrouterPaidTranscribeModel` (speech to text that labels
  speakers: one id, ids split by commas or a list; `x-ai/grok-stt-2.0`, ~$0.10/h
  against Whisper turbo's ~$0.012/h)
  and `openrouterPaidModel` (summaries and answers, the episode's and the
  show's; not set on 2026-11-02, the owner's call: adding the line turns it
  on). With neither, nothing shows or changes. The copy sells the quality of
  the speech recognition first, speakers second: on the same files
  (2026-11-02) Whisper turbo had 88-96% of Grok's words, lost a paragraph or
  a question in 3 of 6 episodes, and turned a Turkish episode into broken
  English with loops; Grok missed an opening greeting once and sometimes
  counts more speakers than there are. A chat gets them when it
  paid (`tariff_rows.paid_for_days`), has a plan running and the flag is on
  (a payment's effect, above); /settings (AI) shows such a chat a
  switch and what they do not change, nobody else sees it. A plan that ends
  keeps the flag. With speakers (`transcript.from_audio(speakers_model=)`):
  pieces cut at each 45-minute mark (Grok took ~20 s for one, the provider
  allows 60), each after the first 3 minutes earlier (`split_overlapping`);
  the model numbers speakers per piece, so the words both pieces heard (two
  at least) map a piece's speaker to the episode's, a single leftover against
  a single unmatched known speaker is that one, any other is new
  (`merge_speakers`; 10-minute pieces and 30 s overlaps gave an 80-minute
  Acquired with four people 19 speakers, now 4). The overlap's words come
  from the piece before and its seconds are not charged twice. The speaker
  models are a chain (`config.ai_paid_transcribe_models`): the constants'
  ones, then `config.PAID_TRANSCRIBE_FALLBACKS` (Grok STT 2.0, ElevenLabs
  Scribe v2 $0.22/h, Deepgram Nova-3 $0.26/h; each labelled two hosts on the
  same sample through OpenRouter, 2026-11-30; AssemblyAI gave no speakers,
  Voxtral Transcribe 3 refuses word times). A model that fails gives the
  episode to the next, the last to Whisper on the same download; one
  OpenRouter has no provider for (404 "No endpoints found": Grok STT 1.0
  lost its only one in Nov 2026, and every payer quietly got Whisper) is
  skipped for an hour (`transcript.GONE_SECONDS`). The transcript names the
  model that made it (`Transcript.model`, `transcript_ready.model`). A turn per
  speaker ("Speaker 2: ..."), marks where a sentence starts, at most every
  30 s; `ai_transcripts.source` `speakers`. Diarization is each provider's
  own option (`SPEAKER_OPTIONS`, OpenRouter forwards the serving one's);
  Voxtral through OpenRouter returned no speakers (2026-11-02). The cache
  serves the better transcript and summary to everyone after. A paying chat
  asking for an episode Whisper transcribed gets it made again with speakers,
  charged as a new transcript; over its hours, Whisper's file with a line
  why. The feed's transcript is used for everyone; a summary made before is
  served as it is. Copy by `standing` (no plan, trial, paid and on, paid and
  off, paid before and lapsed): under Whisper's file
  (`transcript_note`), the summary note, D-3 (a payer's stop with the plan),
  the plan-off notice, the change-plan page; nothing to a payer that has them
  or turned them off, no promise under the feed's transcript.
  Locks: `python app/jobs/test_payment_effects.py`,
  `python app/service/ai/test_summary.py`,
  `python app/controller/builders/test_settings_screens.py`.
- Once per user (`app/service/ai/hint.py`, `users.flags` `summary_hint_sent`):
  after a delivered episode with the Summary button, a chat with a plan
  running (a trial too) that never asked for a summary gets a note on what
  it does, a reply to that audio. Without a plan the button is an invoice:
  no note. Never in the same delivery as the rich message note; never fails
  a delivery (`Sender._send_summary_hints`).
Lock: `python app/service/ai/test_summary.py` (CD gate; the worker part
runs where the bot's requirements are installed),
`python app/core/sender/test_record_delivery.py`,
`python app/service/record/test_free_limit.py`.

## Secrets in logs and files

Every log line goes through `logger.redact`: the bot's token, the keys by their
format (OpenRouter, GitHub, Yandex) and every value config holds under a name
like a secret (token, key, secret, hash, password, Robokassa's `payment_p*`; 8+
characters). A key quoted by an error reached `/api/diag/errors` as easily as
the token. The log writer never dies of a failed write, and its queue holds
`QUEUE_LINES` (10k): a disk that takes nothing drops lines, never the memory.
`constants.py`, `constant_texts.py` (their `.pyc` copies too) and `telethon_sessions/` are the owner's
only (0600, the folder 0700), and nobody else may write the code's folder or open the database and the logs
(`private_files.close`: they were 0777 until 2026-12-22, so nginx's user could replace what root runs), set at every supervisor start
(`lib/tools/private_files.secure`) and written so (`write_private`). The
backup's Yandex token goes to curl as its config on stdin (`-K -`), never as
an argument (`ps` shows those for the whole upload), and its archives are
`umask 077`. The Docker image (dev only) leaves out what `.gitignore` does,
runs as a user of its own, and debugpy listens on the host's loopback only.
Locks: `python lib/tools/test_logger_place.py`, `python lib/tools/test_private_files.py`,
`python scripts/test_db_snapshot.py` (CD gates).

## Nightly backup

`app/jobs/backup_db.py` runs `scripts/backup_to_yandex.sh` once a day
(00:15) while the bot keeps writing. The database is in WAL mode, so a
`tar` over the live `db/` can pair the main file with a `-wal` from
another moment ("file changed as we read it"): an archive that may not
restore. The script archives copies made by SQLite's backup API
(`scripts/db_snapshot.py`, one read transaction, checked by
`integrity_check`); a copy that fails the check is never uploaded. Never
point `tar` at the live database again.
Lock: `python scripts/test_db_snapshot.py` (CD gate).

## botsim

`tools/botsim` runs the real bot in one process against a fake Telegram
(Telethon events in, Bot API responses out) on a fresh or copied database:
`python tools/botsim/cli.py -c "send /start" -c "tap Next"` prints what the
user would see. Use it to walk a flow end to end before shipping it (it
found the OPML duplicate channels and the `flush=` TypeError). It needs the
bot's requirements and `tools/botsim/requirements.txt`; a copy of a real
database stays outside the repo.

The Bot API side is tgsim (github.com/amadevstudio/tgsim, pinned by tag;
ascenditbot uses it too): it refuses what Telegram refuses, so a step's `!!`
line is a call that fails in production. `--html out.html` shows the steps as
the chat draws them, `--lint` prints layout mistakes. `pay` pays the latest
invoice through the bot's own pre-checkout and payment handlers (tgsim's
payment, turned into Telethon's raw updates), at the default Stars rate. A change to how
Telegram is modeled goes to tgsim (a new tag), not into `tools/botsim`;
`tools/botsim` keeps only what is this bot's: the Telethon events, boot, and
the actions `deliver` and `ai`.
README: `tools/botsim/README.md`. Lock: `python tools/botsim/test_botsim.py`.

## Deploy (CD)

`.github/workflows/main.yml` deploys main only (a push, or a manual run from
main), one run at a time per branch (`concurrency`: two pushes deploy one
after the other, never git reset, pip, npm ci and a restart inside each
other's). Its token can only read (`permissions: contents: read`); every
action is pinned by its commit with the tag in a comment (a tag can be
moved): a new version is a new SHA. The server's path comes to the remote
script as an env var (`envs`), never as text pasted into it; its host key is
checked against `SERVER_SSH_FINGERPRINT` (a repository secret; unset, it is
not). No installer is piped into a shell. nginx is installed by
`deploy/install_nginx.py`: every file written whole (a link stays a link),
`nginx -t`, and all of them back as they were when it refuses (the server
runs Python 3.8: keep `from __future__ import annotations` there).
Locks: `python deploy/test_workflow.py`, `python deploy/test_install_nginx.py`
(CD gates).

## Tests

Run the smallest existing suite that covers the change (for send jobs:
`python db/test_send_outbox.py`). The admin web (`admin/web`) is checked by
`npm run lint` (ESLint with the React hooks rules) and `npm run build`
(`tsc --noEmit`, then Vite); the CI job `admin-web` runs both before a merge
and the deploy waits for it. A refactor of claim/dispatch is
incomplete without a test for the invariant you think you preserved.


## Private voice messages

Private-chat voice messages are consumed before search/ask in every state (`app/service/ai/voice.py`).
At most 60 minutes / 20 MB per voice; any number per batch (6 hours / 200 MB).
Voices collect into a batch (`db/voice.py`, SQLite). Intake only registers a recording from what Telegram
says (its size, and a duration that is the sender's claim): no download, no ffmpeg, one card update for a run
of forwards (the last one, or one per `CARD_GAP`). Nothing is transcribed or charged until the user picks
summary or text, then each / together. Launch freezes the members and reserves the claimed hours for all of
them in one transaction (a double tap reserves once; a preview that is stale is refused); the requests start
`uploading`, which counts against the hours but cannot be claimed. A background pump in the bot role
(`voice.pump`, restart-safe, the queue is the database; one download at a time per chat, through DiskBudget)
fetches each recording, measures it, and replaces the claim by the measure (longer needs the hours for the
difference, else that recording fails; shorter gives them back; one that was free stays free), then releases
it to `pending`. The final request starts when every recording left `uploading` (`db/voice.settle`); a
recording that cannot be had or is over the limit fails its run, is not charged, and the chat is told. Audio
that never comes is given up after an hour. The card shows the stage ("Downloading n of m", then "n of m
done"; edits of one card are throttled). Bot downloads; jobs uses `transcript.from_file`, never the bot's
Telethon session. The voice summary language is its own setting (`voice_summary_language`): the card asks it until
the first summary is started (then it is stored, and only /settings, AI, has it; the menu's Studio page
opens that page); the model is told to answer in the
speaker's language (the English system prompt made Russian recordings come back in English). One recording has
nothing to group: its Summary / Text button starts it at once, no each/together step. Existing
manual-before-automatic FIFO, leases and retries remain.
Full text and cached replay do not charge audio twice;
questions use the existing daily quota. The personal-message prompt is separate from podcasts.
Private `ai_episodes.owner_chat` is checked on every callback, question and worker; no channel id or
public audio URL. Text expires after 7 days, audio is deleted after transcription or terminal failure;
hourly cleanup also removes orphaned uploads. The usage ledger survives content deletion. Callback
refs must fit 64 bytes with the action and an audio message id. No content goes to analytics.
Locks: `python db/test_voice.py`, `python tools/botsim/test_voice.py` (bot requirements),
`python app/service/ai/test_summary.py`.

## Studio in the menu

Voice messages and links, files and GitHub work the same way to the user (send it, pick what to make of
it), so they are one section with one name, "Studio" (🪄), used everywhere: the menu, the welcome intro,
/help, the link page's hint, the plans' line (the owner's call, 2026-12-12: voice messages had a menu page
of their own and the studio none; it was found only by sending a file). The menu has it as a row of its
own under the link page while AI is on (route `studio`, `studioModule`; the old `voiceHelp` button opens
it too). The page edits the menu: what can be sent (voice messages; while the studio is on a link to an
article, a GitHub repository, a file) and what comes of each, what the chat's plan gives (AI hours for
audio left, podcast minutes left, or that the full text of links and files is free and the rest comes with
a plan), the limits and privacy in a collapsed quote, "Example podcast" while one is set, "AI settings"
(the AI page of /settings: the languages are there and nowhere else) and Back. The example
(constants.py `studioExampleAudio`: a podcast the studio made, its Telegram file_id, or one per language,
English the fallback; the owner's own, about the bot's repository, 2026-12-13) is sent again by its
file_id, no cost, an audio of its own; it is also the first row of the plans a podcast tap without a plan
gets (`studio_example {where: page | offer, sent}`). Unset: no button. A link typed on the page is read by search (studio, or a
podcast's page); files and voice messages are taken on every screen, before the routes.
Locks: `python tools/botsim/test_voice.py`, `python tools/botsim/test_studio.py` (bot requirements).

## Podcasts, summaries and texts from a link or a file (studio)

A chat sends a link to an article or a GitHub repository, or a file (PDF, DOCX, EPUB, TXT/MD, HTML), and
gets a card with three things to make of it (`app/service/studio`; the owner's calls, 2026-12-08 and
2026-12-09): a summary, the full text, or a podcast episode where two AI hosts talk it over (a paid plan's
feature, sold where it is wanted). Off until constants.py has `openrouterTtsModel` (an OpenRouter
text-to-speech id that voices a two-speaker dialogue, Gemini TTS) and the summary model; `openrouterTtsVoices`
its two voices. Check the provider first on the server: `python -m app.service.studio.tts /tmp/probe.mp3`.

- Where it starts: a document of a type `source.file_type` reads, in a private chat, after the OPML
  handler (`studio_file`); a link that opened no feed and is no channel we poll (`searchModule.feed_page`
  marks it, `open_link` asks `screens.open_page`), from search and from the link page. A feed, an Apple or
  iVoox link: as before. An unreadable web page gets Studio's localized reason as a reply
  to the link. The link page accepts another link after a read error. The link page names
  Studio while it is on (`studioHint`); the menu has its page (Studio in the menu).
- The text is user data: `source.py`. Links through `public_only` (no proxy from the environment, 5
  redirects, 3 MB, 20 s in all; HTML, plain text, PDF only). Files up to 15 MB. A PDF is parsed in a
  process of its own that limits its memory and CPU and is niced (`pdf_text.py`; never `preexec_fn`: the
  bot has threads). DOCX and EPUB entries are checked before anything is unpacked (zip bomb), one XML
  entry at most 20 MB, parsed without entities, DTDs or the network. At most 100k characters reach the
  model; under 600 there is nothing to make. Titles are plain text: escaped, never `plain_text`.
- A GitHub link (`github.py`; asked for 2026-12-09: "walk the repository, do not download it") is no page:
  a repository or a folder of it is read through GitHub's API (the repository and its tree, two requests;
  60 an hour per server without constants.py `githubToken`, which goes to api.github.com only), then the
  files that tell what it is, from raw.githubusercontent.com, six at a time, 25 s in all: README (25k
  characters), manifests (8k), docs (20k), then code; vendored and build folders, lock, minified, binary
  and big files, tests' and translated READMEs never. The text is the layout, then each file under its path,
  lines and indentation kept (not `clean_text`). A file link (`/blob/`) is its raw text. Its card is
  "about this repository" and its script explains the project (`script.REPO_SYSTEM`: what it does, how
  it is built, where to start; never code read aloud). Private, missing, rate limited: unreachable.
- The card (`screens.card`, buttons `{"tp": "st"}`, outside the route map, state independent, the chat
  checked on every tap): the title, where it is from, its length, then Summary and Full text, the podcast's
  lengths that are cached or fit the minutes left (`screens.lengths`: a short and a detailed one, a minute per 350 and
  per 175 words, characters / 8 for scripts without spaces, rounded up, at most
  `config.studio_length_caps` 8 and 15; the same length once), Cancel. "Full text": the text as read, a .txt file, for anyone (it costs nothing). "Summary"
  (`brief.py`, one model call in the incoming worker, a status line edited into it): a chat with AI (a
  trial too), one of its questions of the day and of the 30 days (usage kind `ask`, ref `studio:<ref>`;
  at the limit `studioSummaryLimit`), no AI: the plans' invoices. No plan paid for (none, a trial, a
  grant) or too few minutes with nothing cached: one Podcast button that says why (the plans' invoices;
  the Stars page and change-plan; the top plan: when the minutes come back). The language
  (`users.flags` `studio_language`, its own as voice messages' is): until it is chosen the card says it
  (the source's) and has a Language button, which turns the card into the choice and back; the first
  summary or podcast given keeps the source's, then it is on the AI page of /settings only. Every
  screen of the card is the card edited; a message of its own is a result (the summary, the file, the
  audio) or an offer with invoices. A file or a link is answered at once (the owner's call, 2026-12-12:
  a PDF or a repository took seconds with nothing on screen): "Reading the file…" from the bot role
  before the download, "Opening the link…" / "Reading the repository…" before the feed lookup
  (`screens.reading_status`); the card, or why it cannot be read, is that line edited; a link that is a
  feed deletes it. A card that leads nowhere (cancelled, unreadable, its text gone; another chat's ref
  stays a toast) has "Studio" and the menu (`nav_rows`, `p` `:studio` / `:menu`), drawn on it, and that
  message becomes the chat's screen (`studioModule.show_in_place`: the stack and the message route taps
  edit), as a voice card's Back does.
- Cache by the text's SHA-256 (`db/studio.py` `studio_cache`, `text_hash`; asked for 2026-12-09, keyed by
  content rather than a file id or a link and its ETag: the same file forwarded or uploaded anew hits, a
  page whose text changed misses, a page whose HTML changed but not its text hits): a summary per language,
  free for anyone after (as an episode's), and a podcast's Telegram file_id per language, length, model
  and voices, sent again at once to a paid plan and charged no minutes. Only the source text
  reaches the model; a sender's title stays on their own card. A file_id Telegram
  refuses is forgotten and the podcast made anew. The cache keeps no source text; 180 days.
- Minutes: the profile's `studio_minutes` in any 30 days (`config.studio_minutes_per_month`: Bronze 10,
  Silver 20, Relay 45; none and grants 0; the trial 0 in config and 10 set in the admin's "Tariffs", the owner's call
  2026-12-13: newcomers try a podcast; its worst month is ~$0.39 at the rates made, no budget). A tap reserves the
  length in the transaction that checks what is left (`db/studio.start`: two taps reserve once, one
  podcast at a time per chat); done is charged what it lasts, never more than reserved; a failure
  nothing. The plan's AI budget (`quota.budget`) stops it too; its cost goes to the usage ledger (kind
  `studio`, in the AI spend: the script as billed, the voices at `config.studio_tts_usd_minute`), and the
  worst month on "Economics" counts every minute. Plans' descriptions name the minutes.
- The worker (`app/jobs/studio_watcher.py`, jobs role, a thread of its own: the summaries' queue never
  waits behind it): the script (`script.py`, the summary model or the paid one, "A:/B:" lines, the text is
  data, the language of links and files), the voices a part at a time (`tts.py`: a dialogue per request,
  a turn at a time where the model refuses one; WAV from Gemini, MP3 from others, one MP3 by ffmpeg
  through DiskBudget). A length tapped is a row of its own, pending at once, a copy of the card's that
  carries the card (`card_message`, its buttons the row's ref): the worker edits the card as it goes
  (queued, writing, recording part n of m, Summary and Full text kept), sends the audio replying to
  the source, and puts the card back with "ready" over it, so another length can be made. Two
  attempts, then the card again with "could not, no minutes charged". Cancel drops the text of every
  row of the chat that holds it, not of one on its way.
- Kept: the text a day from when it was sent, for the card's buttons (at once dropped when cancelled; a
  chat keeps 5 drafts), the title and link or file name a week after the row ended. Amplitude gets
  `studio_card {kind, words, allowed}`, `studio_requested {kind, output, minutes, allowed, cached}`, `studio_ready {kind, minutes, seconds, words,
  parts, model}`, `studio_failed {kind, error}`: never the text, the title or the link.
Locks: `python db/test_studio.py`, `python app/service/studio/test_source.py`,
`python app/service/studio/test_github.py`, `python app/service/studio/test_studio_pipeline.py` (CD gates; the MP3 part needs ffmpeg, the card part
the bot's requirements), `python tools/botsim/test_studio.py` (bot requirements and ffmpeg).
