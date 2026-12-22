# -*- coding: utf-8 -*-
"""The app's address, from one setting (config.web_base_url), and all that follows from it: the path it is
served under, its cookies, the origin its writes must come from, the redirect address of a sign-in."""
from typing import NamedTuple
from urllib.parse import urlsplit


class Site(NamedTuple):
    origin: str  # https://listen.example.com
    path: str  # '' or '/listen'

    @property
    def base(self) -> str:
        """The address with its last slash: every relative link of the page starts here."""
        return self.origin + self.path + '/'

    @property
    def secure(self) -> bool:
        return self.origin.startswith('https://')

    def cookie(self, name) -> str:
        """__Secure- : a browser takes it over https only. The path keeps two apps of one host apart."""
        return ('__Secure-' if self.secure else '') + 'yc_' + name


def parse(url) -> Site:
    """The setting read; ValueError says what is wrong with it (the role does not start half configured)."""
    parts = urlsplit(str(url).strip())
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('webBaseUrl is not an http(s) address')
    if parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError('webBaseUrl is an address and an optional path, nothing after it')
    if parts.scheme == 'http' and parts.hostname not in ('localhost', '127.0.0.1'):
        raise ValueError('webBaseUrl must be https (http is for localhost)')
    default = {'http': 80, 'https': 443}[parts.scheme]
    host = parts.hostname + ('' if parts.port in (None, default) else ':%d' % parts.port)
    return Site('%s://%s' % (parts.scheme, host), parts.path.rstrip('/'))


def local_path(value) -> str:
    """Where to go back to after a sign-in: a path inside the app, never another site."""
    value = str(value or '')
    if (len(value) > 300 or not value.startswith('/') or value.startswith('//') or '\\' in value
            or any(ord(char) < 32 for char in value)):
        return '/'
    return value
