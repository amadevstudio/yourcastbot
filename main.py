# -*- coding: utf-8 -*-
"""Yourcast bot.

Start with one command:

    python main.py

That process is a supervisor. It runs three children (bot, updater, jobs)
and restarts a crashed role without taking the others down.

Production deploy is still one command: supervisorctl restart yourcast

Debug a single role: python main.py --role bot|updater|jobs|admin|web
(web: the web app, app/web; started only when config.web_base_url is set)
"""

import argparse
import os
import queue
import signal
import sys
import threading
import time

from app.core.process_supervisor import (
    ROLES, WEB_ROLE, consume_updater_crash_flag, roles_to_run, run_supervisor)
from lib.tools.logger import logger


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Yourcast bot (one command starts everything)")
    parser.add_argument(
        "--role", choices=ROLES + (WEB_ROLE,), default=None,
        help="Run a single role. Default: supervise all roles.")
    return parser.parse_args(argv)


def _close_open_storage():
    from app.repository.storage import storage as storage_module
    from app.repository.storage import telegram_cache
    storage_module.close_storage()
    telegram_cache.close_storage()


_shutting_down = False


def _install_shutdown():
    from lib.tools.runtime_logging import install_runtime_logging
    install_runtime_logging(os.environ.get('YOURCAST_ROLE') or 'main')

    def shutdown(signum, _frame):
        # Supervisor sends SIGTERM to the whole group, then again while
        # atexit (urllib3) is already running. A second sys.exit from
        # inside that callback is the "Exception ignored in atexit" noise.
        global _shutting_down
        if _shutting_down:
            return
        _shutting_down = True
        logger.log(f"Received signal {signum}, shutting down...")
        if os.environ.get("YOURCAST_ROLE") == "updater":
            try:
                from app.jobs.updater_resume import mark_clean_stop
                mark_clean_stop()
            except Exception as e:
                logger.err("Shutdown mark clean stop:", e)
        try:
            _close_open_storage()
        except Exception as e:
            logger.err("Shutdown close storage:", e)
        logger.log("Shutdown complete")
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)


def _announce_restart_if_needed():
    role = os.environ.get("YOURCAST_ROLE")
    try:
        count = int(os.environ.get("YOURCAST_RESTART_COUNT") or "0")
    except ValueError:
        count = 0
    from app.core.process_supervisor import restart_worth_announcing
    if not role or not restart_worth_announcing(count):
        return
    try:
        from app.controller.builders.adminModule import send_message_to_creator
        send_message_to_creator(
            f"Процесс {role} перезапущен (#{count})", level="warning")
    except Exception as e:
        logger.err("Could not announce role restart:", e)


def run_bot():
    _install_shutdown()
    _announce_restart_if_needed()

    import config
    import app.jobs.payment_watcher
    from lib.analytics import analytics
    from agent.bot_telethon import thonbot
    from app.controller.builders import recsModule
    from app.core.balancers import telebotAnswerer
    from app.routes.initialize_routes import initialize_routes

    amplitude_analytics = analytics.AmplitudeAnalytics(
        config.amplitude_analytics_api_key)
    analytics.Analytics(
        amplitude_analytics, test_mode=(not config.server))

    threads_to_watch = []
    recsModule.start_record_balancer()
    threads_to_watch.append(recsModule.t_podcast_sender)

    t_patreon_watcher = threading.Thread(
        target=app.jobs.payment_watcher.patreon_watcher,
        args=(config.payment_service_watcher_period,))
    t_patreon_watcher.daemon = True
    t_patreon_watcher.name = "Patreon payment watcher"
    t_patreon_watcher.start()
    threads_to_watch.append(t_patreon_watcher)

    answer_sender_queue: queue.Queue = queue.Queue()
    t_answer_sender = telebotAnswerer.TelebotBalancer(
        answer_sender_queue, threads_to_watch)
    t_answer_sender.start()

    initialize_routes(t_answer_sender, answer_sender_queue, threads_to_watch)
    thonbot.run_until_disconnected()


def run_updater():
    _install_shutdown()
    _announce_restart_if_needed()

    from app.repository.storage import storage as storage_module
    if consume_updater_crash_flag():
        storage_module.set_last_channel_restarted(True)

    from app.jobs import podcastsUpdater
    podcastsUpdater.main(10)


def run_admin():
    _install_shutdown()
    _announce_restart_if_needed()
    from app.admin_web.server import serve
    serve()


def run_web():
    _install_shutdown()
    _announce_restart_if_needed()
    from app.web import sandbox, server
    sandbox.enter()  # everything is imported, the secrets are read: from here on it is a user of its own
    server.serve()


def run_jobs():
    _install_shutdown()
    _announce_restart_if_needed()

    import app.jobs.balance_watcher
    import config
    from app.jobs import backup_db, clean_old_data

    t_rec_cleaner = threading.Thread(
        target=clean_old_data.main, args=(1440,))
    t_rec_cleaner.daemon = True
    t_rec_cleaner.name = "Rec cleaner"
    t_rec_cleaner.start()

    # a cleaner that died fills the disk with records and logs: the role restarts as for any other job
    watched: list[threading.Thread] = [t_rec_cleaner]

    if config.server:
        t_db_backuper = threading.Thread(target=backup_db.main)
        t_db_backuper.daemon = True
        t_db_backuper.name = "Db backup"
        t_db_backuper.start()
        watched.append(t_db_backuper)

    t_balance_watcher = threading.Thread(
        target=app.jobs.balance_watcher.balance_watcher,
        args=(config.balance_watcher_period,))
    t_balance_watcher.daemon = True
    t_balance_watcher.name = "Balance watcher"
    t_balance_watcher.start()
    watched.append(t_balance_watcher)

    from app.jobs.digest_watcher import digest_watcher
    t_digest_watcher = threading.Thread(target=digest_watcher)
    t_digest_watcher.daemon = True
    t_digest_watcher.name = "Digest watcher"
    t_digest_watcher.start()
    watched.append(t_digest_watcher)

    # the listeners nearest to paying: one question, what stops them from taking a plan
    from app.jobs.why_survey import survey_watcher
    t_why_survey = threading.Thread(target=survey_watcher, name="Why survey", daemon=True)
    t_why_survey.start()
    watched.append(t_why_survey)

    # free Bronze for channels (db/plan_grants.py): every hour, still subscribed or the plan ends
    from app.jobs.plan_grants import grant_watcher
    t_plan_grants = threading.Thread(target=grant_watcher, name="Plan grants", daemon=True)
    t_plan_grants.start()
    watched.append(t_plan_grants)

    # a newcomer with only the welcome show: one nudge to add their own
    from app.jobs.own_show_nudge import nudge_watcher
    t_nudge_watcher = threading.Thread(target=nudge_watcher, name="Own show nudge", daemon=True)
    t_nudge_watcher.start()
    watched.append(t_nudge_watcher)

    from app.jobs.feed_recovery import recovery_watcher, notice_watcher
    t_feed_recovery = threading.Thread(
        target=recovery_watcher, name="Feed recovery", daemon=True)
    t_feed_recovery.start()
    watched.append(t_feed_recovery)
    t_feed_notices = threading.Thread(
        target=notice_watcher, name="Feed pause notices", daemon=True)
    t_feed_notices.start()
    watched.append(t_feed_notices)

    from app.service.ai.summary import enabled as ai_summaries_enabled
    if ai_summaries_enabled():
        from app.jobs.ai_watcher import ai_watcher
        t_ai_watcher = threading.Thread(target=ai_watcher, name="AI summaries", daemon=True)
        t_ai_watcher.start()
        watched.append(t_ai_watcher)

    # podcasts made from a link or a file (app/service/studio): a thread of its own, one at a time
    from app.service.studio.screens import enabled as studio_enabled
    if studio_enabled():
        from app.jobs.studio_watcher import studio_watcher
        t_studio_watcher = threading.Thread(target=studio_watcher, name="Studio", daemon=True)
        t_studio_watcher.start()
        watched.append(t_studio_watcher)

    # podcasts advised to people: what is heard together is counted once a night
    from app.jobs.recommendations import recommendations_watcher
    t_recommendations = threading.Thread(target=recommendations_watcher, name="Recommendations", daemon=True)
    t_recommendations.start()
    watched.append(t_recommendations)

    # what a payment sets off once credited (db/payment_effects.py): better AI models on...
    from app.jobs.payment_effects import effects_watcher
    t_payment_effects = threading.Thread(target=effects_watcher, name="Payment effects", daemon=True)
    t_payment_effects.start()
    watched.append(t_payment_effects)

    # Stars payments taken back, a chargeback without a service message too: the bot's transactions, daily
    from app.service.payment.stars_refund import refund_watcher
    t_stars_refunds = threading.Thread(target=refund_watcher, name="Stars refunds", daemon=True)
    t_stars_refunds.start()
    watched.append(t_stars_refunds)

    from app.admin_web.mail_jobs import ensure_table as ensure_mail_table
    from app.admin_web.mailer import mailer_loop
    ensure_mail_table()
    t_admin_mailer = threading.Thread(target=mailer_loop)
    t_admin_mailer.daemon = True
    t_admin_mailer.name = "Admin mailer"
    t_admin_mailer.start()
    watched.append(t_admin_mailer)

    while True:
        time.sleep(2)
        for t in watched:
            if not t.is_alive():
                logger.err("Job thread died:", t.name)
                _close_open_storage()
                sys.exit(1)


def main(argv=None):
    args = _parse_args(argv)
    if args.role is None:
        logger.log("Supervisor starting", '---\n\n')
        # gdbm is still exclusive; copy the updater cursor before any child
        # opens shelve or sqlite WAL.
        try:
            from db.runtime_kv import migrate_updater_state_from_shelve
            migrate_updater_state_from_shelve()
        except Exception as e:
            logger.err("Updater cursor migrate skipped:", e)
        # Menu states and the Telegram cache leave gdbm for sqlite (once)
        try:
            from app.repository.storage.shelve_migration import migrate_shelves_to_sqlite
            migrate_shelves_to_sqlite()
        except Exception as e:
            logger.err("Shelve move skipped:", e)
        try:
            from db.migrate import migrate
            migrate()
        except Exception as e:
            logger.err("DB migrations skipped:", e)
        try:
            from db.hot_indexes import build_hot_path_indexes
            build_hot_path_indexes()
        except Exception as e:
            logger.err("Hot path indexes skipped:", e)
        # the keys and the bot's sessions are the owner's only
        try:
            import config
            from lib.tools.private_files import close, secure
            secure(config.work_dir)
            if config.server:
                close(config.work_dir, config.db_path)
        except Exception as e:
            logger.err("Secret file modes skipped:", e)
        # Every user has a tariff row ("no tariff" when never given one)
        try:
            from db.tariff_rows import ensure_tariff_rows
            ensure_tariff_rows()
        except Exception as e:
            logger.err("Tariff rows skipped:", e)
        # the creator sees every start: which commit, and whether the last run stopped cleanly
        from app.core.start_notice import announce_start
        announce_start(roles_to_run())
        # the bot's page in Telegram (name, descriptions, commands) in its users' languages
        from app.core.bot_profile import start_sync
        start_sync()
        # after an outage the creator hears how long Telegram was gone (the lost #problem lines)
        from app.core.telegram_link import start_watch
        run_supervisor(roles=roles_to_run(), on_child_exit=start_watch())
        return
    os.environ.setdefault("YOURCAST_ROLE", args.role)
    logger.log("The bot is starting", args.role, '---\n\n')
    if args.role == "bot":
        run_bot()
    elif args.role == "updater":
        run_updater()
    elif args.role == "jobs":
        run_jobs()
    elif args.role == "admin":
        run_admin()
    elif args.role == WEB_ROLE:
        run_web()
    else:
        raise SystemExit("unknown role %s" % args.role)


if __name__ == "__main__":
    main()
