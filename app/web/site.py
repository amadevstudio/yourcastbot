# -*- coding: utf-8 -*-
"""The app's address, from one setting (config.web_base_url), and all that follows from it: the path it is
served under, its cookies, the origin its writes must come from, the redirect address of a sign-in.
config.web_other_urls are more hosts of the same app: each request belongs to the one it came to."""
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


def parse_all(url, others=()) -> tuple:
    """The main address first. The others differ by the host only: one page is mounted at one path."""
    sites = [parse(url)]
    if isinstance(others, str):
        raise ValueError('webOtherUrls is a list of addresses')
    for other in map(parse, others):
        if (other.path, other.secure) != (sites[0].path, sites[0].secure):
            raise ValueError('webOtherUrls must have the scheme and the path of webBaseUrl')
        if other not in sites:
            sites.append(other)
    return tuple(sites)


def at_host(sites, host) -> Site:
    """The address a request came to, among ours; the main one for a name we do not know."""
    host = str(host or '').lower()
    return next((site for site in sites if urlsplit(site.origin).netloc == host), sites[0])


def for_browser(sites, first) -> list:
    """The addresses to open in a browser, `first` (config.web_browser_url: the sign-in is set there) before the rest."""
    return sorted((site.base for site in sites), key=lambda base: base.rstrip('/') != str(first or '').rstrip('/'))


def local_path(value) -> str:
    """Where to go back to after a sign-in: a path inside the app, never another site."""
    value = str(value or '')
    if (len(value) > 300 or not value.startswith('/') or value.startswith('//') or '\\' in value
            or any(ord(char) < 32 for char in value)):
        return '/'
    return value
