import copy
from typing import Tuple

from app.repository.storage import storage
from app.service.podcast import catalog
from app.service.podcast.podcast import set_last_date
from app.service.podcast.rss import get_rss_root
from app.service.record.helpers import get_record_uniq_id
from config import db_path, max_subscriptions_without_tariff
from db.sqliteAdapter import SQLighter
from lib.tools.logger import logger


def add_sub(u_tg_id, podcast_id, service_id, service_name='itunes',
            start_trial=True) -> Tuple[str | None, int | None]:
    """start_trial: a show of the chat's own starts its pending trial (app/service/plan/trial.py); the welcome
    show /start subscribes every newcomer to does not."""
    last_date, pc_name = None, None

    if service_name == 'itunes':
        try:
            results, source = catalog.lookup(service_id)
        except catalog.CatalogUnavailable:
            return None, None

        rss_link = ""
        for result in results:
            if "feedUrl" in result:
                last_date = str(result["releaseDate"])
                rss_link = result["feedUrl"]
                pc_name = result["collectionName"]
                break
        if rss_link == "":
            return None, None
        if source == catalog.INDEX:
            # The Index may know an older address of the show: a channel we
            # already poll keeps its own (add_sub writes rss_link)
            db_channels = SQLighter(db_path)
            known = db_channels.get_channel_by_service(service_id, 'itunes')
            db_channels.close()
            if known is not None and known['rss_link']:
                rss_link = known['rss_link']

    elif service_name == 'rss':
        last_date = None
        pc_name = None
        rss_link = service_id

    else:
        logger.warn("Error! Service " + service_name + " is unknown!")
        return None, None

    return add_sub_rss(
        u_tg_id, podcast_id, service_id, service_name, rss_link,
        additional_info={"lastDate": last_date, "pcName": pc_name}, start_trial=start_trial)


def over_free_limit(chat_id) -> bool:
    """One more subscription is over the free limit (any running plan lifts it)."""
    db_users = SQLighter(db_path)
    try:
        subs_count = db_users.get_uccs_count_by_tg(chat_id)
        plan = db_users.getUserSubscriptionByTg(chat_id)
    finally:
        db_users.close()
    return not (subs_count <= max_subscriptions_without_tariff
                or plan is not None and plan['tariff_id'] > 0 and plan['time_left'] > 0)


def add_sub_off_page(chat_id, podcast_id, service_id, service_name='itunes',
                     start_trial=True) -> Tuple[str | None, int | None]:
    """add_sub from outside the podcast's page (under an episode, on the web). It writes the page's state, and
    the page open in the chat now may be another show's: that one keeps its own. The web process has no pages of the
    chat's and writes none."""
    if not storage.menus_here():
        return add_sub(chat_id, podcast_id, service_id, service_name, start_trial)
    page = copy.deepcopy(storage.get_user_state_data(chat_id, 'podcast'))
    pc_name, new_id = add_sub(chat_id, podcast_id, service_id, service_name, start_trial)
    if page is None:
        storage.del_user_state_data(chat_id, 'podcast')
    elif pc_name is None or page.get('id') != new_id and str(page.get('service_id')) != str(service_id):
        storage.set_user_state_data(chat_id, 'podcast', page)
    return pc_name, new_id


def add_sub_rss(
        u_tg_id, podcast_id, service_id, service_name, rss_link,
        additional_info: dict = None, start_trial=True) -> Tuple[str | None, int | None]:
    if additional_info is None:
        additional_info = {}

    # who follows has just had the page open: its copy (feed_cache), not the whole feed once more. A host that gives
    # its feed in 21 s made "Subscribe" wait as long (2026-12-25). An episode out since that copy comes by the circle
    root = get_rss_root(rss_link, cached=True)
    if root is False:
        logger.warn("mainf/addSub unsuccessful")
        return None, None

    if 'lastDate' in additional_info:
        last_date = additional_info['lastDate']
    else:
        last_date = None

    if 'pcName' in additional_info:
        pc_name = additional_info['pcName']
    else:
        pc_name = None

    last_guid = ""
    last_pub_date = ""
    last_record_title = ""
    # recCount = 0
    flag = False
    for channel_descr in root.getchildren():
        if channel_descr.tag == "title" and pc_name is None:
            pc_name = str(channel_descr.text)

        # получение lastDate из RSS в формате itunes
        elif channel_descr.tag in ["lastBuildDate", "pubDate"] and last_date is None:
            last_date = str(channel_descr.text)

        if channel_descr.tag == "item":
            for itemParam in channel_descr.getchildren():
                if itemParam.tag == "guid":
                    last_guid = str(itemParam.text)
                elif itemParam.tag == "pubDate":
                    last_pub_date = str(itemParam.text)
                elif itemParam.tag == "title":
                    last_record_title = str(itemParam.text)
                flag = True
        if flag:
            break

    # pgd = lastGuid + "_" + lastPubDate
    pgd = get_record_uniq_id(last_guid, last_pub_date, last_record_title)

    # не всегда в rss присутствует lastBuildDate
    last_date = set_last_date(last_date, last_pub_date)

    notify = True

    db_users = SQLighter(db_path)
    db_users.add_sub(
        u_tg_id, podcast_id, service_id, rss_link,
        pc_name, pgd, last_date, notify, service_name)
    new_channel = db_users.get_channel_by_service_tg(
        u_tg_id, service_id, service_name)
    db_users.close()

    if storage.menus_here():
        podcast_data = storage.get_user_state_data(u_tg_id, 'podcast')
        if podcast_data is None:
            podcast_data = {}
        podcast_data["id"] = new_channel["id"]
        podcast_data["subscribed"] = True
        podcast_data["notify"] = notify
        podcast_data['mark'] = None
        podcast_data["have_new_episodes"] = False
        storage.set_user_state_data(u_tg_id, 'podcast', podcast_data)

    # a newcomer's trial starts with the first show of its own (app/service/plan/trial.py); never raises
    if start_trial:
        from app.service.plan import trial
        trial.on_subscribed(u_tg_id, new_channel["id"])

    return pc_name, new_channel["id"]


def remove_sub(u_tg_id, podcast_id, service_id, service_name='itunes') -> Tuple[str, int | None]:
    db_users = SQLighter(db_path)
    pc_name = db_users.remove_sub(u_tg_id, podcast_id, service_id, service_name)
    db_users.close()

    # The state may be gone (an old message): the unsubscription is already
    # done in the database, so it must not end in a TypeError (as add_sub).
    podcast_data = storage.get_user_state_data(u_tg_id, 'podcast')
    if podcast_data is None:
        podcast_data = {}
    podcast_data["id"] = None
    podcast_data["subscribed"] = False
    podcast_data["notify"] = False
    podcast_data['mark'] = None
    podcast_data["have_new_episodes"] = False
    storage.set_user_state_data(u_tg_id, 'podcast', podcast_data)

    return pc_name, podcast_data['id']
