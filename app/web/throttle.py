# -*- coding: utf-8 -*-
"""How often one visitor may ask. In memory: the role is one process, and a restart forgives."""
import ipaddress
import threading
import time


class Throttle:
    """At most `limit` calls of a key in any `seconds`."""

    def __init__(self, limit, seconds, max_keys=20_000):
        self.limit, self.seconds, self.max_keys = limit, seconds, max_keys
        self._calls: dict = {}
        self._lock = threading.Lock()

    def allow(self, key, now=None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            calls = [at for at in self._calls.pop(key, ()) if now - at < self.seconds]
            allowed = len(calls) < self.limit
            if allowed:
                calls.append(now)
            self._calls[key] = calls  # last in the dict: the first ones are the longest silent
            while len(self._calls) > self.max_keys:
                self._calls.pop(next(iter(self._calls)))
            return allowed


def address_key(address) -> str:
    """One visitor by address: an IPv6 network of /64 is one home."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return str(address)
    return str(ipaddress.ip_network('%s/64' % ip, strict=False)) if ip.version == 6 else str(ip)
