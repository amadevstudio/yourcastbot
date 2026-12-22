# -*- coding: utf-8 -*-
"""Who a person is, as Telegram or Google says it. No storage here (db/web.py), no cookies (server.py).

- Mini App: `initData`, signed with the bot's token (HMAC-SHA-256).
- Any browser: OpenID Connect, authorization code with PKCE, the same code for Telegram and Google. The ID token's
  signature, issuer, audience, time and nonce are checked, though it comes from the provider's own server.

Lock: python app/web/test_web.py
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from base64 import urlsafe_b64encode
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode

import jwt
import requests

INIT_DATA_SECONDS = 3600
CLOCK_SKEW = 60
TIMEOUT = (5, 15)
KEYS_SECONDS = 6 * 3600
# asymmetric only: a key published by the provider must never pass for a shared secret
ALGORITHMS = ('RS256', 'ES256', 'EdDSA')


class SignInError(Exception):
    """The proof does not hold. The message is for the log: never the token or the person."""


class Person(NamedTuple):
    subject: str
    name: str
    label: str
    lang: str | None = None


class Provider(NamedTuple):
    name: str
    issuers: tuple
    authorize_url: str
    token_url: str
    keys_url: str
    scope: str
    client_id: str
    client_secret: str
    nonce_required: bool = True

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)


def providers(config) -> dict:
    return {
        # core.telegram.org/bots/telegram-login. Its docs name no nonce for this flow: checked when there.
        # No phone and no telegram:bot_access asked: the bot writes only to a chat that has started it
        'telegram': Provider(
            'telegram', ('https://oauth.telegram.org',), 'https://oauth.telegram.org/auth',
            'https://oauth.telegram.org/token', 'https://oauth.telegram.org/.well-known/jwks.json',
            'openid profile', config.web_telegram_client_id, config.web_telegram_client_secret,
            nonce_required=False),
        # developers.google.com/identity/openid-connect
        'google': Provider(
            'google', ('https://accounts.google.com', 'accounts.google.com'),
            'https://accounts.google.com/o/oauth2/v2/auth', 'https://oauth2.googleapis.com/token',
            'https://www.googleapis.com/oauth2/v3/certs', 'openid email profile',
            config.web_google_client_id, config.web_google_client_secret),
    }


# --- Mini App -------------------------------------------------------------------------

def mini_app_person(init_data, bot_token, now=None) -> Person:
    """The person Telegram opened the Mini App for. Raises SignInError."""
    now = time.time() if now is None else now
    if not bot_token or not init_data or len(init_data) > 8192:
        raise SignInError('no init data')
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise SignInError('init data unreadable')
    fields = dict(pairs)
    if len(fields) != len(pairs):  # a key twice: which one was signed is not ours to guess
        raise SignInError('init data repeats a field')
    signature = fields.pop('hash', '')
    check = '\n'.join('%s=%s' % item for item in sorted(fields.items()))
    secret = hmac.new(b'WebAppData', bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        raise SignInError('init data signature')
    try:
        signed_at = int(fields['auth_date'])
        user = json.loads(fields['user'])
        subject = int(user['id'])
    except (KeyError, TypeError, ValueError):
        raise SignInError('init data without a user')
    if not -CLOCK_SKEW <= now - signed_at <= INIT_DATA_SECONDS:
        raise SignInError('init data too old')
    if subject <= 0 or user.get('is_bot'):
        raise SignInError('init data not of a person')
    name = ' '.join(str(user[key]) for key in ('first_name', 'last_name') if user.get(key))
    label = '@%s' % user['username'] if user.get('username') else name
    return Person(str(subject), name, label, str(user.get('language_code') or '') or None)


# --- OpenID Connect ----------------------------------------------------------------------

def _b64(data) -> str:
    return urlsafe_b64encode(data).rstrip(b'=').decode()


class Attempt(NamedTuple):
    """A sign-in's own secrets: `state` and `browser` tie the answer to the browser that asked."""
    state: str
    browser: str
    verifier: str
    nonce: str


def new_attempt() -> Attempt:
    return Attempt(*(secrets.token_urlsafe(32) for _ in range(4)))


def authorize_address(provider, attempt, redirect_uri) -> str:
    params = {
        'client_id': provider.client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
        'scope': provider.scope, 'state': attempt.state, 'nonce': attempt.nonce,
        'code_challenge': _b64(hashlib.sha256(attempt.verifier.encode()).digest()), 'code_challenge_method': 'S256'}
    if provider.name == 'google':
        params['prompt'] = 'select_account'
    return provider.authorize_url + '?' + urlencode(params)


_keys: dict = {}
_keys_lock = threading.Lock()


def _key(provider, key_id, now, get):
    """The provider's published key; asked again when it is not among those known (they rotate)."""
    with _keys_lock:
        at, known = _keys.get(provider.keys_url, (0, {}))
        if now - at > KEYS_SECONDS or key_id not in known and now - at > 60:
            answer = get(provider.keys_url, timeout=TIMEOUT)
            answer.raise_for_status()
            known = {key.get('kid'): key for key in answer.json()['keys']}
            _keys[provider.keys_url] = (now, known)
    if key_id not in known:
        raise SignInError('unknown key')
    return jwt.PyJWK(known[key_id])


def read_id_token(provider, token, nonce, now=None, get=requests.get) -> dict:
    """The claims of a token this provider signed for us, now, for this attempt. Raises SignInError."""
    now = time.time() if now is None else now
    try:
        header = jwt.get_unverified_header(token)
        if header.get('alg') not in ALGORITHMS:
            raise SignInError('algorithm')
        key = _key(provider, header.get('kid'), now, get)
        claims = jwt.decode(
            token, key.key, algorithms=[header['alg']], audience=provider.client_id, leeway=CLOCK_SKEW,
            options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']})
    except jwt.PyJWTError as e:
        raise SignInError('id token: %s' % type(e).__name__)
    if claims['iss'] not in provider.issuers:
        raise SignInError('issuer')
    if claims.get('azp') not in (None, provider.client_id):
        raise SignInError('authorized party')
    if 'nonce' in claims or provider.nonce_required:
        if not hmac.compare_digest(str(claims.get('nonce') or '').encode(), str(nonce).encode()):
            raise SignInError('nonce')
    return claims


def _masked(email) -> str:
    """k***@example.com: enough to know which account it is, not an address to leak."""
    name, _, host = str(email or '').partition('@')
    return '%s***@%s' % (name[:1], host) if name and host else ''


def person_of(provider, claims) -> Person:
    name = str(claims.get('name') or '')
    if provider.name == 'telegram':
        # `sub` is not the Telegram id: `id` is, the one the bot knows the chat by
        if not re.fullmatch(r'[1-9][0-9]{0,18}', str(claims.get('id') or '')):
            raise SignInError('no telegram id')
        username = claims.get('preferred_username')
        return Person(str(claims['id']), name, '@%s' % username if username else name)
    return Person(str(claims['sub']), name, _masked(claims.get('email')) or name, claims.get('locale'))


def finish(provider, code, verifier, nonce, redirect_uri, post=requests.post, get=requests.get) -> Person:
    """The code exchanged for the person. Raises SignInError; the provider's answer is never logged."""
    try:
        answer = post(provider.token_url, timeout=TIMEOUT, auth=(provider.client_id, provider.client_secret), data={
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': redirect_uri,
            'client_id': provider.client_id, 'code_verifier': verifier})
        token = answer.json().get('id_token') if answer.status_code == 200 else None
        if not isinstance(token, str):
            raise SignInError('token endpoint: %s' % answer.status_code)
        return person_of(provider, read_id_token(provider, token, nonce, get=get))
    except (requests.RequestException, ValueError, KeyError) as e:
        raise SignInError('provider: %s' % type(e).__name__)
