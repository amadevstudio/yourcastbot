# -*- coding: utf-8 -*-
"""A response read up to a number of bytes, decompressed bytes counted.

`requests` reads a body whole and inflates gzip as it goes: a small gzip that inflates to gigabytes
(a feed, a transcript, a page a feed or a link names) took the process's memory. A response asked
with `stream=True` and read here stops at `max_bytes` (TooLarge) and is then an ordinary response:
`.content` and `.text` hold what was read.
"""
CHUNK = 64 * 1024


class TooLarge(ValueError):
    pass


def read_capped(response, max_bytes: int):
    declared = response.headers.get('Content-Length')
    if declared and declared.isdigit() and int(declared) > max_bytes and 'Content-Encoding' not in response.headers:
        response.close()
        raise TooLarge('%s bytes declared, %d allowed' % (declared, max_bytes))
    data = bytearray()
    try:
        for chunk in response.iter_content(CHUNK):
            data += chunk
            if len(data) > max_bytes:
                raise TooLarge('more than %d bytes' % max_bytes)
    finally:
        response.close()
    response._content = bytes(data)
    response._content_consumed = True
    return response
