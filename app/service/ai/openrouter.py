# -*- coding: utf-8 -*-
"""OpenRouter over plain HTTP: one key for the chat model, Whisper and text to speech.

`post` returns the parsed body or raises OpenRouterError (an HTTP error or
an error in the body); `cost` is what OpenRouter billed for the call.
`speech` returns the audio text-to-speech made (`audio/speech` answers with the
audio itself, not JSON) and its content type.
"""
import requests

from config import openrouter_api_key

BASE_URL = 'https://openrouter.ai/api/v1/'
HTTP_TIMEOUT = 300


class OpenRouterError(Exception):
    pass


def configured() -> bool:
    return bool(openrouter_api_key)


def post(path, session=None, **kwargs) -> dict:
    """POST to BASE_URL + path with our key; `kwargs` go to requests (json, files, data)."""
    response = (session or requests).post(
        BASE_URL + path, headers={'Authorization': 'Bearer ' + openrouter_api_key},
        timeout=kwargs.pop('timeout', HTTP_TIMEOUT), **kwargs)
    if response.status_code != 200:
        raise OpenRouterError('%s %s: %s' % (path, response.status_code, response.text[:200]))
    body = response.json()
    if body.get('error'):
        raise OpenRouterError('%s: %s' % (path, str(body['error'])[:200]))
    return body


def speech(payload, session=None, timeout=HTTP_TIMEOUT) -> tuple[bytes, str]:
    """(audio bytes, content type) for a text-to-speech request (`audio/speech`)."""
    response = (session or requests).post(
        BASE_URL + 'audio/speech', headers={'Authorization': 'Bearer ' + openrouter_api_key},
        json=payload, timeout=timeout)
    content_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
    if response.status_code != 200 or content_type == 'application/json':
        raise OpenRouterError('audio/speech %s: %s' % (response.status_code, response.text[:200]))
    if not response.content:
        raise OpenRouterError('audio/speech: no audio')
    return response.content, content_type


def cost(body) -> float:
    return float((body.get('usage') or {}).get('cost') or 0.0)
