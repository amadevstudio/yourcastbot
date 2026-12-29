# -*- coding: utf-8 -*-
"""The web app's API and page (role `web`, localhost; nginx in front: deploy/nginx-yourcast-web.conf.example).

Everything is under config.web_base_url: `<base>/api/...`, the page for the rest. A browser holds its session in an
HttpOnly cookie, and its writes must come from the app's own origin; a Mini App (an iframe on web.telegram.org, where
such a cookie is third-party) holds the token itself and sends it as Bearer.
Lock: python app/web/test_web.py
"""
from __future__ import annotations

import html
import os
import secrets
import threading
from contextlib import contextmanager
from typing import Annotated, Literal, Optional
from urllib.parse import quote
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.middleware.gzip import GZipMiddleware

import config
from app.controller.types_helpers.recs import rec_callback_data_identifier
from app.i18n.messages import get_language
from app.service import analytics_events
from app.service.ai import preferences, summary
from app.service.plan import entitlements, features
from app.web import advice, ask, latest, library, links, rich, shows, signin, top
from app.web.site import Site, at_host, for_browser, local_path, parse_all
from app.web.throttle import Throttle, address_key
from db import episodes, recommendations
from db import web as storage
from lib.tools.logger import logger

HOST = '127.0.0.1'
PORT = int(os.environ.get('YOURCAST_WEB_PORT') or '8766')
DIST = os.path.join(config.BASE_DIR, 'web', 'dist')
LANGUAGES = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
Language = Literal['en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa']
INIT_DATA_GRACE = 30  # the same initData again this soon is an answer lost on the way, not a replay
MAX_SECONDS = 7 * 86400
MAX_AGO = 10 * 366 * 86400
TURN_SECONDS = 15
TELEGRAM_FRAMES = 'https://web.telegram.org https://*.web.telegram.org'
CHAT_COMMAND = 'src_web'  # /start's source (welcomeModule): who came from the web app


# --- what the API says (web/src/lib/api-schema.d.ts is made from these) -------------------------------

class Settings(BaseModel):
    bot: str
    providers: list[Literal['telegram', 'google']]
    ai: bool
    free_shows: int
    contact: str
    sites: list[str]  # the addresses of the app for a browser, the first is preferred


class Me(BaseModel):
    signed_in: bool
    name: str = ''
    lang: Optional[Language] = None
    identities: dict[str, str] = {}
    chat: bool = False  # the bot can write to the person
    downloads: Optional[int] = None  # episodes the person's plan lets the app keep at once; None: no limit


class Session(BaseModel):
    token: str
    me: Me


class Address(BaseModel):
    url: str


class ShowCard(BaseModel):
    show_key: str
    title: str
    author: str = ''
    image: str = ''


class FoundShow(ShowCard):
    episodes: int = 0


class FoundEpisode(BaseModel):
    show_key: str
    episode: str
    title: str
    show_title: str
    image: str = ''


class LinkTarget(BaseModel):
    show: str
    episode: Optional[str] = None


class FoundFeed(BaseModel):
    title: str
    author: str = ''
    image: str = ''


class SearchResult(BaseModel):
    open: Optional[LinkTarget] = None
    feed: Optional[FoundFeed] = None  # what a pasted RSS link is, when no catalog has it: opens once followed
    shows: list[FoundShow]
    episodes: list[FoundEpisode]


class Span(BaseModel):
    text: str
    href: Optional[str] = None


class Advised(BaseModel):
    """A show advised to the person, by its newest episode."""
    show: ShowCard
    episode: str
    title: str
    published: str
    seconds: int
    audio: str  # '' while it is not known: the episode's page plays it
    image: str
    reason: Literal['because', 'genre', 'similar', 'popular', '']
    because: str  # the person's own show the reason speaks of


class ForYou(BaseModel):
    open: bool  # the section is there for this person
    personal: bool = False  # chosen by the person's own shows; else it is what is popular
    new: list[Advised] = []
    seen: list[Advised] = []


class Picked(BaseModel):
    added: int


class SeenShows(BaseModel):
    shows: list[Annotated[str, Field(pattern=r'^i[1-9][0-9]{0,14}$')]] = Field(max_length=50)


class InChat(BaseModel):
    files: bool  # new episodes come to the chat
    mark: Optional[int] = None


class ShowChoice(BaseModel):
    files: Optional[bool] = None
    mark: Optional[int] = Field(None, ge=0, le=5)  # 0 takes it back


class ShowPage(ShowCard):
    site: str
    genres: list[str]
    description: list[list[Span]]
    count: int
    followed: bool
    share: str  # the link to give a friend: the bot opens it
    in_chat: Optional[InChat] = None  # followed in the chat with the bot


class Position(BaseModel):
    position: float
    duration: float
    done: bool


class EpisodeCard(BaseModel):
    id: str
    title: str
    published: str
    seconds: int
    audio: str
    image: str
    progress: Optional[Position] = None


class EpisodeList(BaseModel):
    episodes: list[EpisodeCard]
    count: int
    pages: int


class EpisodePage(EpisodeCard):
    show: ShowCard
    followed: bool
    description: list[list[Span]]
    next: Optional[str] = None
    share: str


class LatestEpisode(BaseModel):
    show_key: str
    episode: str
    title: str
    show_title: str
    image: str = ''
    published: str = ''


class Library(BaseModel):
    shows: list[ShowCard]
    latest: list[LatestEpisode]
    refreshing: bool = False  # some of `latest` is being read now: worth asking again in a few seconds


class Listening(BaseModel):
    show_key: str
    episode: str
    title: str
    show_title: str
    image: str
    audio: str
    position: float
    duration: float


class FollowResult(BaseModel):
    result: Literal['added', 'limit', 'failed']


class FeedAddress(BaseModel):
    url: str = Field(max_length=600, pattern=r'^https?://\S+$')


class FollowedFeed(BaseModel):
    result: Literal['added', 'limit', 'failed', 'no_chat']
    show_key: Optional[str] = None


class SendResult(BaseModel):
    result: Literal['queued', 'limit', 'not_found', 'failed', 'no_chat']
    limit: Optional[Literal['week', 'trial', 'grant']] = None
    count: Optional[int] = None
    wait_seconds: Optional[int] = None


AiStep = Literal['off', 'none', 'working', 'ready', 'no_chat', 'no_plan', 'no_hours', 'failed']


SummaryLength = Literal['brief', 'detailed']


class AiProgress(BaseModel):
    stage: Literal['queued', 'download', 'transcribe', 'write']
    done: int
    total: int  # queued: how many are before it; transcribe: the parts of the audio
    can_cancel: bool = False  # asked for here, and no model was asked yet: it costs nothing to cancel


class AiState(BaseModel):
    summary_state: AiStep
    summary: Optional[str] = None
    length: SummaryLength = 'brief'  # which summary this is
    summary_progress: Optional[AiProgress] = None
    summary_old: bool = False  # made by code that is better now: it can be made anew (progress: it is being)
    transcript_state: AiStep
    transcript_progress: Optional[AiProgress] = None
    transcript_old: bool = False
    transcript_published: bool = False  # by the show itself: made anew, it takes no hours


class Genre(BaseModel):
    id: int
    name: str


class RatedShow(ShowCard):
    rate: float
    votes: int


class Top(BaseModel):
    shows: list[RatedShow]
    more: bool


class FileAddress(BaseModel):
    url: str
    size: int
    readable: bool  # its host lets a page read it (CORS): it can be kept in the browser


class Transcript(BaseModel):
    text: str


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Questions(BaseModel):
    state: Literal['ok', 'off', 'no_chat', 'no_plan', 'limit', 'month', 'failed', 'no_transcript']
    left: int = 0
    limit: int = 0


class Cited(BaseModel):
    id: str
    title: str
    published: str


class Answer(Questions):
    text: str = ''
    cited: list[Cited] = []  # [1] in the text is the first
    transcripts: int = 0
    descriptions: int = 0


class Sent(BaseModel):
    sent: bool


class Prepared(BaseModel):
    id: Optional[str] = None  # none: the page shares the link


class InitData(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class SignInStart(BaseModel):
    return_to: str = Field('/', max_length=300)
    add: bool = False  # the provider is added to the account signed in now


class LanguageChoice(BaseModel):
    lang: Language


AiLanguage = Literal['original', 'mine']  # the source's own, or the person's Telegram's
AiKind = Literal['episodes', 'voice', 'studio']


class AiChoices(BaseModel):
    """What /settings, AI, has in the bot, the same flags (app/service/ai/preferences.py)."""
    languages: dict[AiKind, AiLanguage]
    auto: bool  # summaries of new episodes
    length: SummaryLength  # an episode's summary
    models: Optional[bool] = None  # better models; None: no such switch for this person
    plan: bool  # the plan has AI: without one `auto` waits for it


class AiChange(BaseModel):
    languages: dict[AiKind, AiLanguage] = {}
    auto: Optional[bool] = None
    models: Optional[bool] = None
    length: Optional[SummaryLength] = None


class SaveProgress(BaseModel):
    position: float = Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)
    duration: float = Field(0, ge=0, le=MAX_SECONDS, allow_inf_nan=False)
    done: bool = False
    ago: float = Field(0, ge=0, le=MAX_AGO, allow_inf_nan=False)  # seconds since it was heard: a network came later
    guest: bool = False  # heard before signing in


# --- the visitor ------------------------------------------------------------------------------------------

guests = Throttle(90, 60)
members = Throttle(240, 60)
sign_ins = Throttle(30, 600)
feeds = Throttle(40, 600)  # shows not in memory a visitor may open: each is a download and a parse
actions = Throttle(60, 600)  # follow, send, a new summary


class Visitor:
    """Who asks: the account (None: a guest), the token it came with, the address it came from."""

    def __init__(self, request: Request, site: Site):
        self.request = request
        peer = request.client.host if request.client else 'unknown'
        real = request.headers.get('x-real-ip', '').strip()
        self.address = address_key(real if real and peer in ('127.0.0.1', '::1') else peer)
        header = request.headers.get('authorization', '')
        self.bearer = header.startswith('Bearer ')
        self.token = header[7:].strip() if self.bearer else request.cookies.get(site.cookie('session'), '')
        account_id = storage.session_account(self.token)
        self.account = storage.account(account_id) if account_id is not None else None

    @property
    def key(self):
        return 'account:%d' % self.account['id'] if self.account else self.address

    @property
    def chat_id(self):
        return self.account['chat_id'] if self.account else None

    @property
    def language(self) -> str:
        return get_language(self.account['lang'] if self.account else None)


def _site(request: Request) -> Site:
    return at_host(request.app.state.sites, request.headers.get('host'))


def visitor(request: Request) -> Visitor:
    found = Visitor(request, _site(request))
    if request.method not in ('GET', 'HEAD') and not found.bearer:
        # a cookie is sent by any page's request: a write is believed from this app's pages only
        if request.headers.get('origin') != _site(request).origin:
            raise HTTPException(403, 'bad origin')
    if not (members if found.account else guests).allow(found.key):
        raise HTTPException(429, 'slow down')
    return found


Anyone = Annotated[Visitor, Depends(visitor)]


def member(who: Anyone) -> Visitor:
    if who.account is None:
        raise HTTPException(401, 'sign in')
    return who


Member = Annotated[Visitor, Depends(member)]
ShowKey = Annotated[str, Path(pattern=r'^[ic][1-9][0-9]{0,14}$')]
EpisodeId = Annotated[str, Path(pattern=r'^[0-9a-z-]{1,24}$')]


def _act(who: Visitor):
    if not actions.allow(who.key):
        raise HTTPException(429, 'slow down')


_turns: WeakValueDictionary = WeakValueDictionary()  # account -> its lock, while someone holds it
_turns_lock = threading.Lock()


@contextmanager
def _turn(who: Visitor):
    """What a limit counts (a click, hours of AI, a free show) is asked for by one request of a person at a time, as the
    bot takes a chat's taps one by one (UserGate): two at once would both pass on the last one."""
    with _turns_lock:
        lock = _turns.setdefault(who.key, threading.Lock())
    if not lock.acquire(timeout=TURN_SECONDS):
        raise HTTPException(429, 'slow down')
    try:
        yield
    finally:
        lock.release()


def _load(who: Visitor, key) -> shows.Show:
    if not shows.cached(key) and not feeds.allow(who.key):
        raise HTTPException(429, 'slow down')
    try:
        return shows.load(key, who.chat_id)
    except shows.NotFound:
        raise HTTPException(404, 'not found')
    except shows.Closed:
        raise HTTPException(410, 'the show has no public feed')
    except shows.Unavailable:
        raise HTTPException(503, 'the show does not answer')


def _episode(who: Visitor, key, episode_id) -> tuple[shows.Show, shows.Episode]:
    show = _load(who, key)
    try:
        return show, shows.episode(show, episode_id)
    except shows.NotFound:
        raise HTTPException(404, 'not found')
    except shows.Unavailable:
        raise HTTPException(503, 'the show does not answer')


def _downloads(chat_id) -> Optional[int]:
    rights = entitlements.of(chat_id).features if chat_id is not None else features.profile(features.NONE)
    return rights['web_downloads']


def _me(account) -> Me:
    if account is None:
        return Me(signed_in=False, downloads=_downloads(None))
    lang = get_language(account['lang']) if account['lang'] else None
    return Me(signed_in=True, name=account['name'], lang=lang, identities=account['identities'],
              chat=account['chat_id'] is not None, downloads=_downloads(account['chat_id']))


def _open_session(account_id) -> str:
    token = secrets.token_urlsafe(32)
    storage.open_session(token, account_id)
    if storage.subs(account_id):
        library.move_to_chat_later(account_id)
    return token


def _track(account, event, properties=None):
    if account and account['chat_id']:  # Amplitude knows the bot's users only
        analytics_events.track(account['chat_id'], event, properties)


api = APIRouter(prefix='/api')


@api.get('/settings')
def settings(request: Request) -> Settings:
    return Settings(bot=config.botName, ai=summary.enabled(), free_shows=config.max_subscriptions_without_tariff,
                    contact=config.channel_direct_url,
                    sites=for_browser(request.app.state.sites, config.web_browser_url),
                    providers=[name for name, item in signin.providers(config).items() if item.enabled])


# --- sign-in ----------------------------------------------------------------------------------------------------

@api.post('/auth/miniapp')
def sign_in_mini_app(body: InitData, who: Anyone) -> Session:
    if not sign_ins.allow(who.address):
        raise HTTPException(429, 'slow down')
    try:
        person = signin.mini_app_person(body.init_data, config.token)
    except signin.SignInError as e:
        logger.warn('web sign-in, mini app:', e)
        raise HTTPException(401, 'bad init data')
    if not storage.use_init_data(body.init_data, signin.INIT_DATA_SECONDS + signin.CLOCK_SKEW, INIT_DATA_GRACE):
        raise HTTPException(401, 'used init data')
    account_id = storage.sign_in(storage.TELEGRAM, person.subject, person.name, person.label, person.lang)
    account = storage.account(account_id)
    _track(account, 'web_sign_in', {'provider': 'miniapp'})
    return Session(token=_open_session(account_id), me=_me(account))


def _provider(name) -> signin.Provider:
    provider = signin.providers(config).get(name)
    if provider is None or not provider.enabled:
        raise HTTPException(404, 'not found')
    return provider


def _callback_address(site, name) -> str:
    return '%sapi/auth/%s/callback' % (site.base, name)


@api.post('/auth/{name}/start')
def sign_in_start(name: Literal['telegram', 'google'], body: SignInStart, who: Anyone, request: Request,
                  response: Response) -> Address:
    if not sign_ins.allow(who.address):
        raise HTTPException(429, 'slow down')
    if body.add and who.account is None:
        raise HTTPException(401, 'sign in')
    provider, site, attempt = _provider(name), _site(request), signin.new_attempt()
    storage.start_login(attempt.state, attempt.browser, name, attempt.verifier, attempt.nonce,
                        local_path(body.return_to), who.account['id'] if body.add else None)
    # Lax: it comes back with the provider's redirect, a navigation, and with nothing else from another site
    response.set_cookie(site.cookie('signin'), attempt.browser, max_age=storage.LOGIN_SECONDS, httponly=True,
                        secure=site.secure, samesite='lax', path=site.path + '/api/auth')
    return Address(url=signin.authorize_address(provider, attempt, _callback_address(site, name)))


@api.get('/auth/{name}/callback', include_in_schema=False)
def sign_in_finish(name: Literal['telegram', 'google'], who: Anyone, request: Request, state: str = '', code: str = ''):
    site = _site(request)

    def back(path='/', problem=None):
        address = site.base + path.lstrip('/')
        if problem:
            address += ('&' if '?' in address else '?') + 'signin=' + problem
        answer = RedirectResponse(address, status_code=303)
        answer.delete_cookie(site.cookie('signin'), path=site.path + '/api/auth')
        return answer

    if not sign_ins.allow('back:' + who.address):
        return back(problem='failed')
    started = storage.take_login(state, request.cookies.get(site.cookie('signin'), ''), name)
    if started is None:
        return back(problem='expired')
    if not code:  # refused at the provider
        return back(started['return_to'], 'cancelled')
    try:
        person = signin.finish(_provider(name), code, started['verifier'], started['nonce'],
                               _callback_address(site, name))
        account_id = storage.sign_in(name, person.subject, person.name, person.label, person.lang, started['account_id'])
    except signin.SignInError as e:
        logger.warn('web sign-in,', name + ':', e)
        return back(started['return_to'], 'failed')
    except storage.IdentityConflict:
        return back(started['return_to'], 'conflict')
    if who.token and not who.bearer:
        storage.close_session(who.token)  # a new session with every sign-in
    answer = back(started['return_to'])
    _keep_cookie(site, answer, _open_session(account_id))
    _track(storage.account(account_id), 'web_sign_in', {'provider': name})
    return answer


@api.post('/auth/sign-out', status_code=204)
def sign_out(who: Anyone, request: Request, everywhere: bool = False):
    if everywhere and who.account:
        storage.close_all_sessions(who.account['id'])
    elif who.token:
        storage.close_session(who.token)
    answer = Response(status_code=204)
    answer.delete_cookie(_site(request).cookie('session'), path=_site(request).path + '/')
    return answer


def _keep_cookie(site, response, token):
    response.set_cookie(site.cookie('session'), token, max_age=storage.SESSION_SECONDS, httponly=True,
                        secure=site.secure, samesite='lax', path=site.path + '/')


@api.get('/me')
def me(who: Anyone, request: Request, response: Response) -> Me:
    if who.account and not who.bearer:
        _keep_cookie(_site(request), response, who.token)  # its month starts again with a visit, as the session's
    return _me(who.account)


@api.patch('/me')
def change_me(body: LanguageChoice, who: Member) -> Me:
    storage.set_lang(who.account['id'], body.lang)
    return _me(storage.account(who.account['id']))


def _ai_chat(who: Visitor) -> int:
    """The chat whose AI choices these are; 404 while there is no chat or no AI."""
    if who.chat_id is None or not summary.enabled():
        raise HTTPException(404, 'no chat')
    return who.chat_id


@api.get('/me/ai')
def ai_choices(who: Member) -> AiChoices:
    chat_id = _ai_chat(who)
    return AiChoices(**preferences.read(chat_id)._asdict(), plan=entitlements.of(chat_id).ai)


@api.patch('/me/ai')
def change_ai(body: AiChange, who: Member) -> AiChoices:
    _act(who)
    preferences.change(_ai_chat(who), body.languages, body.auto, body.models, body.length)
    return ai_choices(who)


@api.delete('/me', status_code=204)
def delete_me(who: Member, request: Request):
    storage.delete_account(who.account['id'])
    answer = Response(status_code=204)
    answer.delete_cookie(_site(request).cookie('session'), path=_site(request).path + '/')
    return answer


# --- podcasts --------------------------------------------------------------------------------------------------------

@api.get('/popular')
def popular(who: Anyone, lang: Language = 'en') -> list[ShowCard]:
    return shows.popular(lang.split('-')[0])


@api.get('/top/genres')
def genres(who: Anyone, lang: Language = 'en', own: bool = False) -> list[Genre]:
    return top.genres(lang, own)


@api.get('/top')
def top_shows(who: Anyone, lang: Language = 'en', own: bool = False, genre: Annotated[int, Query(ge=0, le=10 ** 9)] = 0,
              page: Annotated[int, Query(ge=1, le=200)] = 1) -> Top:
    """The bot's charts: by the listeners' marks, everyone's or of this language."""
    return Top(**top.shows(lang, own, genre, page))


@api.get('/search')
def search(who: Anyone, q: Annotated[str, Query(max_length=600)] = '') -> SearchResult:
    if q.strip().startswith('http') and not feeds.allow(who.key):
        raise HTTPException(429, 'slow down')
    try:
        return SearchResult.model_validate(shows.search(q, who.account['chat_id'] if who.account else None))
    except ValueError:
        raise HTTPException(422, 'too long')
    except (shows.Unavailable, shows.NotFound):
        raise HTTPException(503, 'the catalog does not answer')


def _show_card(show) -> dict:
    return {'show_key': show.key, 'title': show.title, 'author': show.author, 'image': show.image}


def _followed(who, key) -> bool:
    return who.account is not None and library.follows(who.account, key)


@api.get('/shows/{key}')
def show_page(key: ShowKey, who: Anyone) -> ShowPage:
    show = _load(who, key)
    return ShowPage(**_show_card(show), site=show.site, genres=show.genres, count=len(show.episodes),
                    description=rich.paragraphs(show.description), followed=_followed(who, key),
                    share=links.show(show), in_chat=_in_chat(library.in_chat(who.account, key) if who.account else None))


def _in_chat(row) -> Optional[InChat]:
    return InChat(files=row['files'], mark=row['mark']) if row else None


def _episode_card(show, episode, progress) -> dict:
    return {'id': episode.id, 'title': episode.title, 'published': episode.published, 'seconds': episode.seconds,
            'audio': episode.audio, 'image': episode.image or show.image, 'progress': progress.get(episode.id)}


@api.get('/shows/{key}/episodes')
def show_episodes(key: ShowKey, who: Anyone, page: Annotated[int, Query(ge=1, le=10_000)] = 1,
                  q: Annotated[str, Query(max_length=200)] = '', oldest_first: bool = False) -> EpisodeList:
    show = _load(who, key)
    progress = storage.show_progress(who.account['id'], key) if who.account else {}
    found = shows.page(show, page, q, oldest_first)
    return EpisodeList(count=found['count'], pages=found['pages'],
                       episodes=[_episode_card(show, item, progress) for item in found['episodes']])


@api.get('/shows/{key}/episodes/{episode_id}')
def episode_page(key: ShowKey, episode_id: EpisodeId, who: Anyone) -> EpisodePage:
    show, episode = _episode(who, key, episode_id)
    progress = storage.show_progress(who.account['id'], key) if who.account else {}
    after = shows.next_after(show, episode.id)
    if who.account:  # a guest's visits (and every crawler's) leave no rows
        _remember_opened(show, episode)
    return EpisodePage(**_episode_card(show, episode, progress), show=ShowCard(**_show_card(show)),
                       followed=_followed(who, key), description=rich.paragraphs(episode.description),
                       next=after.id if after else None, share=links.episode(show, episode.id))


@api.get('/shows/{key}/similar')
def similar_shows(key: ShowKey, who: Anyone, lang: Language = 'en') -> list[Advised]:
    found = advice.similar(_load(who, key), who.account, lang)
    if found:
        _track(who.account, 'advice_shown', {'place': 'similar_app', 'count': len(found)})
    return [Advised(**item) for item in found]


@api.get('/for-you')
def for_you(who: Member) -> ForYou:
    if not advice.opened(who.account):
        return ForYou(open=False)
    found = advice.look(who.account, _remember_opened)
    return ForYou(open=True, personal=found.personal, new=[Advised(**item) for item in found.new], seen=[Advised(**item) for item in found.seen])


@api.post('/for-you/more')
def pick_more(who: Member) -> Picked:
    _act(who)
    if not advice.opened(who.account):
        return Picked(added=0)
    return Picked(added=advice.feed.pick_more(advice.person(who.account), library.language(who.account)))


@api.post('/for-you/seen', status_code=204)
def advice_seen(body: SeenShows, who: Member):
    """The cards that stood on the person's screen for a second."""
    ids = recommendations.shows_of([key[1:] for key in body.shows])
    new = advice.feed.seen(advice.person(who.account), ids)
    if new:
        _track(who.account, 'advice_shown', {'place': 'home', 'count': new})


@api.put('/for-you/hidden/{key}', status_code=204)
def not_interested(key: ShowKey, who: Member):
    _act(who)
    for show in recommendations.shows_of([key[1:]]) if key[0] == 'i' else ():
        advice.feed.hide(advice.person(who.account), show)
    _track(who.account, 'advice_hidden', {'place': 'app'})


def _remember_opened(show, episode, latest=False):
    """An opened episode is one the product has to do with (db/episodes.py), an old one too. Never fails the page.
    `latest`: the newest of its show; the updater says that in production, tools/webdemo.py here."""
    if episode.id.startswith('apple-'):
        return
    try:
        channel = show.channel
        episodes.remember(
            episode.title, show.title, rec_callback_data_identifier(channel['id'], channel['itunes_id'], 'itunes', episode.id, 1),
            channel_id=channel['id'], published=episode.published or None, seconds=episode.seconds, audio=episode.audio,
            image=episode.image or None, latest_cursor=episode.guid if latest else None)
    except Exception as e:
        logger.warn('web, opened episode:', type(e).__name__, e)


@api.get('/library')
def my_library(who: Member) -> Library:
    if who.account['chat_id'] and storage.subs(who.account['id']) and feeds.allow('move:' + who.key):
        library.move_to_chat_later(who.account['id'])  # the chat with the bot was opened since
    rows = library.followed(who.account)
    names = {row['show_key']: row['name'] for row in rows}
    listed = shows.cards(names, names)
    covers = {item['show_key']: item['image'] for item in listed}
    newest, refreshing = latest.of(rows)
    return Library(shows=listed, refreshing=refreshing, latest=[
        LatestEpisode(show_key=row['show_key'], episode=row['episode'], title=rich.plain(row['title'], 300),
                      show_title=rich.plain(row['show_title'], 200), image=covers.get(row['show_key'], ''),
                      published=str(row['published'] or ''))
        for row in newest])


@api.post('/library/feed')
def follow_feed(body: FeedAddress, who: Member) -> FollowedFeed:
    _act(who)
    if not feeds.allow(who.key):
        raise HTTPException(429, 'slow down')
    try:
        with _turn(who):
            result, key = library.follow_feed(who.account, body.url)
    except (shows.Unavailable, shows.NotFound):
        raise HTTPException(503, 'the show does not answer')
    if result == library.ADDED:
        _track(who.account, 'web_follow')
    return FollowedFeed(result=result, show_key=key)


@api.put('/library/{key}')
def follow(key: ShowKey, who: Member, source: Optional[Literal['similar', 'for_you']] = None) -> FollowResult:
    """`source`: the list of advised podcasts whose button it was."""
    _act(who)
    show = _load(who, key)
    with _turn(who):
        result = library.follow(who.account, show)
    if result == library.ADDED:
        _track(who.account, 'web_follow', {'source': source} if source else None)
    return FollowResult(result=result)


@api.delete('/library/{key}', status_code=204)
def unfollow(key: ShowKey, who: Member):
    _act(who)
    library.unfollow(who.account, key)


@api.get('/progress')
def continue_listening(who: Member) -> list[Listening]:
    return [Listening(**{key: row[key] for key in Listening.model_fields})
            for row in storage.recent_progress(who.account['id'])]


@api.put('/progress/{key}/{episode_id}', status_code=204)
def save_progress(key: ShowKey, episode_id: EpisodeId, body: SaveProgress, who: Member):
    values = (body.position, body.duration, body.done, body.ago, body.guest)
    if storage.save_progress(who.account['id'], key, episode_id, None, *values):
        return
    show, episode = _episode(who, key, episode_id)
    storage.save_progress(who.account['id'], key, episode.id, {
        'title': episode.title, 'show_title': show.title, 'image': episode.image or show.image,
        'audio': episode.audio}, *values)
    _track(who.account, 'web_play')


@api.post('/shows/{key}/episodes/{episode_id}/send')
def send(key: ShowKey, episode_id: EpisodeId, who: Member) -> SendResult:
    if not who.chat_id:
        return SendResult(result='no_chat')
    _act(who)
    show, episode = _episode(who, key, episode_id)
    with _turn(who):
        queued = library.send(who.account, show, episode.id)
    if queued.hit is not None:
        return SendResult(result='limit', limit=queued.hit.limit, count=queued.hit.count,
                          wait_seconds=int(queued.hit.wait))
    result = {'queued': 'queued', 'not_found': 'not_found'}.get(queued.status, 'failed')
    if result == 'queued':
        _track(who.account, 'web_send')
    return SendResult(result=result)


@api.get('/shows/{key}/episodes/{episode_id}/ai')
def ai_state(key: ShowKey, episode_id: EpisodeId, who: Member, length: Optional[SummaryLength] = None) -> AiState:
    """`length`: the summary asked for; unset: the one the person chose (/me/ai)."""
    return AiState(**library.ai_state(who.account, _episode(who, key, episode_id)[1], length))


@api.post('/shows/{key}/episodes/{episode_id}/ai')
def ask_ai(key: ShowKey, episode_id: EpisodeId, who: Member, kind: Literal['summary', 'transcript'] = 'summary',
           length: Optional[SummaryLength] = None, redo: bool = False) -> AiState:
    """`redo`: an old one is made anew; it stays here until the new one is, whatever comes of it."""
    _act(who)
    show, episode = _episode(who, key, episode_id)
    with _turn(who):
        state = library.ask_ai(who.account, show, episode, kind, length, redo)
    return AiState(**{**library.ai_state(who.account, episode, length), '%s_state' % kind: state})


@api.delete('/shows/{key}/episodes/{episode_id}/ai')
def cancel_ai(key: ShowKey, episode_id: EpisodeId, who: Member, kind: Literal['summary', 'transcript'] = 'summary',
              length: Optional[SummaryLength] = None) -> AiState:
    """What is on its way is wanted no more. Too late (its progress says `can_cancel` false): it goes on."""
    _act(who)
    _, episode = _episode(who, key, episode_id)
    library.cancel_ai(who.account, episode, kind, length)
    return AiState(**library.ai_state(who.account, episode, length))


@api.get('/shows/{key}/episodes/{episode_id}/file')
def file_address(key: ShowKey, episode_id: EpisodeId, who: Anyone) -> FileAddress:
    """Where the file really is, for a browser that keeps it: trackers in front of it often forbid a page to read
    their redirect. Headers only, the audio never comes here."""
    _act(who)
    _, episode = _episode(who, key, episode_id)
    found = links.resolve(episode.audio, _site(who.request).origin, who.request.headers.get('user-agent', ''))
    if found is None:
        raise HTTPException(503, 'the file does not answer')
    return FileAddress(**found)


@api.get('/shows/{key}/episodes/{episode_id}/transcript')
def transcript(key: ShowKey, episode_id: EpisodeId, who: Member) -> Transcript:
    text = library.transcript(_episode(who, key, episode_id)[1])
    if text is None:
        raise HTTPException(404, 'not found')
    return Transcript(text=text)


@api.get('/shows/{key}/episodes/{episode_id}/transcript.txt', response_class=Response)
def transcript_file(key: ShowKey, episode_id: EpisodeId, who: Member) -> Response:
    found = library.transcript_file(*_episode(who, key, episode_id))
    if found is None:
        raise HTTPException(404, 'not found')
    return Response(found[1], media_type='text/plain; charset=utf-8', headers={
        'Content-Disposition': "attachment; filename=\"transcript.txt\"; filename*=UTF-8''" + quote(found[0], safe='')})


@api.post('/shows/{key}/episodes/{episode_id}/transcript/send')
def send_transcript(key: ShowKey, episode_id: EpisodeId, who: Member) -> Sent:
    _act(who)
    return Sent(sent=bool(who.chat_id) and library.send_transcript(who.account, *_episode(who, key, episode_id)))


@api.post('/shows/{key}/share')
def prepare_share(key: ShowKey, who: Member,
                  episode: Annotated[Optional[str], Query(pattern=r'^[0-9a-z-]{1,24}$')] = None) -> Prepared:
    """A message for Telegram's own share dialog, for this person only."""
    _act(who)
    show, record = _episode(who, key, episode) if episode else (_load(who, key), None)
    if not who.account['telegram_id']:
        return Prepared()
    return Prepared(id=links.prepare(who.account['telegram_id'], show, record, library.language(who.account)))


@api.get('/questions')
def questions(who: Member) -> Questions:
    return Questions(**ask.left(who.account))


def _answered(who, scope, answer) -> Answer:
    if answer.get('text'):
        _track(who.account, 'question_answered', {'scope': scope, 'left': answer['left'], 'where': 'web'})
    return Answer(**answer)


@api.post('/shows/{key}/episodes/{episode_id}/ask')
def ask_episode(key: ShowKey, episode_id: EpisodeId, body: Question, who: Member) -> Answer:
    _act(who)
    return _answered(who, 'episode', ask.about_episode(who.account, *_episode(who, key, episode_id), body.question))


@api.post('/shows/{key}/ask')
def ask_show(key: ShowKey, body: Question, who: Member) -> Answer:
    _act(who)
    return _answered(who, 'show', ask.about_show(who.account, _load(who, key), body.question))


@api.patch('/library/{key}')
def choose(key: ShowKey, body: ShowChoice, who: Member) -> InChat:
    _act(who)
    found = _in_chat(library.choose(who.account, key, body.files, body.mark))
    if found is None:
        raise HTTPException(404, 'not found')
    return found


@api.api_route('/{rest:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], include_in_schema=False)
def no_such_call(rest: str):
    raise HTTPException(404, 'not found')  # never the page: a wrong call must look wrong


# --- the page -------------------------------------------------------------------------------------------------------------

def policy(site: Site) -> str:
    """Our own script and style files only. Covers and audio come from the shows' hosts, anywhere on the web; a host
    still on http is asked over https. connect-src and blob: are for an episode kept in the browser (web/src/lib/
    downloads.ts): the page reads the file from its host and plays its own copy."""
    return ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; "
            "media-src https: http: blob:; connect-src 'self' https:; worker-src 'self'; font-src 'self'; manifest-src 'self'; object-src 'none'; "
            "base-uri 'self'; form-action 'none'; frame-ancestors 'self' " + TELEGRAM_FRAMES
            + ('; upgrade-insecure-requests' if site.secure else ''))


def _head(site, path) -> str:
    """<base> makes one build work at any address; a show's link shows its name and cover where it is shared."""
    title, image = 'Yourcast', ''
    parts = path.strip('/').split('/')
    if len(parts) >= 2 and parts[0] == 'show' and parts[1][:1] == 'i':  # a private show is in no such list
        known = storage.known_shows([parts[1]]).get(parts[1])
        if known:
            title, image = '%s – Yourcast' % known['title'], known['image']
    tags = ['<base href="%s/">' % html.escape(site.path), '<title>%s</title>' % html.escape(title),
            '<meta property="og:title" content="%s">' % html.escape(title)]
    if image:
        tags.append('<meta property="og:image" content="%s">' % html.escape(image))
    return ''.join(tags)


def page(request: Request, path: str = ''):
    site, folder = _site(request), request.app.state.dist
    file = os.path.realpath(os.path.join(folder, path))
    if path and file.startswith(os.path.realpath(folder) + os.sep) and os.path.isfile(file) and not path.endswith('.html'):
        hashed = path.startswith('assets/')
        return FileResponse(file, headers={
            'Cache-Control': ('public, max-age=31536000, immutable' if hashed else 'no-cache' if path == 'sw.js'
                              else 'public, max-age=3600')})
    if path.startswith('assets/'):  # an older page asks for a file of the last build: not the page in its place
        return JSONResponse({'detail': 'not found'}, status_code=404)
    index = os.path.join(folder, 'index.html')
    if not os.path.isfile(index):
        return JSONResponse({'detail': 'the page is not built: cd web && npm ci && npm run build'}, status_code=503)
    with open(index, encoding='utf-8') as source:
        text = source.read().replace('<!--head-->', _head(site, path))
    return HTMLResponse(text, headers={'Cache-Control': 'no-cache'})


def create(base_url, dist=DIST, others=()) -> FastAPI:
    """The whole app at this address, and at the others."""
    sites = parse_all(base_url, others)
    site = sites[0]  # what does not differ between them: the path, https
    inner = FastAPI(title='Yourcast web', docs_url=None, redoc_url=None, openapi_url=None)
    inner.state.sites, inner.state.dist = sites, dist
    inner.include_router(api)
    inner.add_api_route('/{path:path}', page, methods=['GET', 'HEAD'], include_in_schema=False, response_model=None)
    inner.add_middleware(GZipMiddleware, minimum_size=1024)

    @inner.middleware('http')
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Content-Security-Policy'] = policy(site)
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if site.secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        if '/api/' in request.url.path:
            response.headers['Cache-Control'] = 'no-store'
        return response

    if not site.path:
        return inner
    outer = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @outer.get(site.path, include_in_schema=False)
    def with_slash():
        return RedirectResponse(site.path + '/')

    outer.mount(site.path, inner)
    return outer


def serve():
    import uvicorn
    app = create(config.web_base_url, others=config.web_other_urls)
    logger.log('web app listening', 'http://%s:%s' % (HOST, PORT), 'for', config.web_base_url, *config.web_other_urls)
    uvicorn.run(app, host=HOST, port=PORT, log_level='warning', access_log=False)


if __name__ == '__main__':
    serve()
