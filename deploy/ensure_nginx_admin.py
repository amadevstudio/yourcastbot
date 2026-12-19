# -*- coding: utf-8 -*-
"""Insert the admin nginx snippet include into the live site config.

Idempotent. Does not touch payment PHP locations.
"""
from __future__ import annotations

import sys

MARKER = "include /etc/nginx/snippets/yourcast-admin.conf;"
NEEDLE = "root /home/yourcast/server;"
INCLUDE_LINE = "    include /etc/nginx/snippets/yourcast-admin.conf;"


def updated(text: str):
    """The site's text with the include, or None when it has it already."""
    if MARKER in text:
        return None
    if NEEDLE not in text:
        raise SystemExit("did not find %r in the site config" % NEEDLE)
    return text.replace(NEEDLE, NEEDLE + "\n" + INCLUDE_LINE)


def ensure(path: str) -> bool:
    from install_nginx import write_atomic
    text = updated(open(path, encoding="utf-8").read())
    if text is None:
        print("nginx admin include already present")
        return False
    write_atomic(path, text)
    print("inserted admin include into", path)
    return True


if __name__ == "__main__":
    ensure(sys.argv[1] if len(sys.argv) > 1 else "/etc/nginx/sites-enabled/yourcast")
