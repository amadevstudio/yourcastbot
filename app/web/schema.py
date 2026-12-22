# -*- coding: utf-8 -*-
"""The API's description, printed for the page's types: `npm run api` in web/ writes web/openapi.json and
web/src/lib/api-schema.d.ts. CI prints it again and compares: a changed answer cannot leave the page behind."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def text() -> str:
    from app.web.server import create
    return json.dumps(create('https://listen.example').openapi(), indent=1, sort_keys=True, ensure_ascii=False) + '\n'


if __name__ == '__main__':
    sys.stdout.write(text())
