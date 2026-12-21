# -*- coding: utf-8 -*-
"""A Spotify link: the show and the episode by name in the open catalog, never a guess.

Run: python app/service/podcast/test_spotify.py
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.podcast import catalog, spotify  # noqa: E402

ID = 'a1B2c3D4e5F6g7H8i9J0k1'


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok ", label)


def page(**entity):
    data = {'props': {'pageProps': {'state': {'data': {'entity': entity}}}}}
    return '<html><script id="__NEXT_DATA__" type="application/json">%s</script></html>' % json.dumps(data)


class Answer:
    def __init__(self, results):
        self.content = json.dumps({'results': results}).encode()

    def raise_for_status(self):
        pass


def directory(shows, listed, searched=()):
    def get(url, params=None, timeout=None, headers=None):
        if url == catalog.APPLE_LOOKUP:
            return Answer([e for e in listed if e['collectionId'] == params['id']])
        if params.get('entity') == 'podcastEpisode':
            return Answer(list(searched))
        return Answer([{'collectionId': i, 'collectionName': name} for i, name in shows] if url == catalog.APPLE_SEARCH
                      else [])
    return get


def episode(show, title, guid):
    return {'collectionId': show, 'collectionName': 'x', 'trackId': 5, 'trackName': title, 'episodeGuid': guid}


def main():
    _assert(spotify.parse('https://open.spotify.com/episode/%s?si=abc' % ID) == ('episode', ID)
            and spotify.parse('look https://open.spotify.com/intl-de/show/%s' % ID) == ('show', ID),
            "a show's and an episode's link, with its tail, a language, inside text")
    _assert(all(spotify.parse(t) is None for t in (
        'https://open.spotify.com/track/%s' % ID, 'https://open.spotify.com/show/short', 'https://x.com/show/' + ID,
        'joe rogan', None)), "music, another site, plain text: not ours")

    _assert(spotify.from_page(page(type='episode', title='Ep & 1', subtitle='My Show')) == ('My Show', 'Ep & 1')
            and spotify.from_page(page(type='show', name='My Show')) == ('My Show', ''), "the page names both")
    _assert(all(spotify.from_page(t) is None for t in ('', '<html>', page(), page(type='episode', title='x'))),
            "another page: None")
    try:
        spotify.from_page('<script id="__NEXT_DATA__">{</script>')
    except ValueError:
        pass

    class Broken:
        def get(self, *a, **k):
            raise IOError('no network')
    _assert(spotify.describe(spotify.Link('show', ID), Broken()) is None, "Spotify does not answer: None")

    named = spotify.Named('My  Show!', 'Ep. 1: Start')
    show, one = spotify.Link('show', ID), spotify.Link('episode', ID)
    shows = [(7, 'My Show Extra'), (8, 'my show')]
    listed = [episode(8, 'EP 1 – start', 'g1')]
    _assert(spotify.find(show, named, directory(shows, listed)) == (8, None), "the show with exactly that name")
    _assert(spotify.find(one, named, directory(shows, listed)) == (8, 'g1'), "and its episode with that title")
    _assert(spotify.find(one, named, directory(shows, [], [episode(9, 'Ep 1 Start', 'no'), episode(8, 'Ep 1 Start', 'g2')]))
            == (8, 'g2'), "an old episode by search, of that show only")
    _assert(spotify.find(one, named, directory(shows, [])) == (8, None), "no such episode: the show alone")
    _assert(spotify.find(show, named, directory([(7, 'My Show Extra')], [])) is None, "a similar name is not it")
    twins = [(1, 'My Show'), (2, 'My Show')]
    _assert(spotify.find(show, named, directory(twins, [episode(2, 'Ep 1 start', 'g')])) == (2, None),
            "two shows of one name: the one that has the episode")
    _assert(spotify.find(show, named, directory(twins, [])) is None, "nothing tells them apart: no guess")
    _assert(not spotify.same('!!!', '???') and spotify.same('Тёмная  Материя', 'тёмная материя'),
            "names of punctuation only are never the same")


if __name__ == "__main__":
    main()
