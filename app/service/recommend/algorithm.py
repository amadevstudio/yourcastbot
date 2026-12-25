# -*- coding: utf-8 -*-
"""Which shows suit a person.

Several simple lists are made (a Source each), every one the best first:

    together   what people who follow this person's shows follow too
    genre      the same genres, the ones more listened to first
    popular    what is listened to most in the person's language

and joined by PLACES, not by scores: 0.19 of one list and 3 listeners of another cannot be added, a first and a third
place can. A show gets from each list

    weight / (SMOOTH + place)        place 1, 2, 3... from the top

and the sums rank it. SMOOTH is what makes agreement win. Without it the first place would give 1, the second 0.5, and
the winner of any one list would lead whatever the others say; with 20 the neighbours in a list are almost equal
(1/21, 1/22), so a show that stands well in two lists passes one that leads a single list.

Measured on 1,500 people (2026-12-25; hide the show a person followed last, look for it among five): this 11.4%,
EASE 10.6%, ALS 9.9%, popular alone 6.4%. Too few subscriptions yet for the learned ones; when there are many
times more, a learned model is one more Source here.

Nothing here reads a database or a clock. Lock: python app/service/recommend/test_recommend.py
"""
import math
from typing import Callable, Iterable, Mapping, NamedTuple

SMOOTH = 20
DEPTH = 50  # places of a list that count: the 51st says nothing any more
EVERYBODY = '*'  # in `listeners`: the audience of all languages together
HOME_CROWD = 3  # listeners of one language from which a show belongs to it (home_languages)
SURE = 3  # listeners in common from which "because you listen to..." is a fact and not a coincidence

# why a show is advised, as the person reads it (app/i18n/recommend.py)
BECAUSE, GENRE, POPULAR, SIMILAR = 'because', 'genre', 'popular', 'similar'
UNSAID = ''  # the show it speaks of has left: the card says no reason rather than a wrong one


class Person(NamedTuple):
    language: str  # two letters: 'pt', not 'pt-br'
    own: frozenset  # the shows that say what they like: followed ones and those they took episodes of


class Near(NamedTuple):
    """A show heard together with another one (neighbours.py)."""
    show: int
    score: float
    common: int  # how many people follow both


class Catalogue(NamedTuple):
    """What is known of the shows. Only the ones that may be advised are in `genres`."""
    genres: Mapping[int, frozenset]
    listeners: Mapping[str, Mapping[int, int]]  # language (or EVERYBODY) -> show -> people of it who follow the show
    near: Callable[[int], Iterable[Near]]
    all_genres: Mapping[int, frozenset]  # of every show, advised or not: a person's own may be a dead one


class Found(NamedTuple):
    """A source's word on a show: which of the person's own shows led to it, and how surely."""
    show: int
    because: int | None = None
    sure: bool = False


class Advice(NamedTuple):
    show: int
    score: float
    reason: str
    because: int | None


Source = Callable[[Person, Catalogue], list]  # list[Found], the best first


def together(person: Person, catalogue: Catalogue) -> list:
    """Add up what each of the person's shows says of its neighbours."""
    scores, best = {}, {}
    for own in person.own:
        for near in catalogue.near(own):
            scores[near.show] = scores.get(near.show, 0.0) + near.score
            # the reason names the one of the person's shows with the most people in common
            if near.show not in best or near.common > best[near.show].common:
                best[near.show] = Near(own, near.score, near.common)
    return [Found(show, best[show].show, best[show].common >= SURE) for show in _ranked(scores)]


def genre(person: Person, catalogue: Catalogue) -> list:
    """The more of the person's shows have a genre, the more it counts; of equals the more listened to leads."""
    taste, example = {}, {}
    for own in sorted(person.own):
        for name in catalogue.all_genres.get(own, ()):
            taste[name] = taste.get(name, 0) + 1
            example.setdefault(name, own)
    if not taste:
        return []
    scores, because = {}, {}
    audience = catalogue.listeners.get(person.language, {})
    if len(audience) < DEPTH:  # too few people speak it here to say what is good of a genre
        audience = catalogue.listeners.get(EVERYBODY, audience)
    for show, people in audience.items():
        shared = [name for name in catalogue.genres.get(show, ()) if name in taste]
        if shared:
            # a show of one genre, the right one, says more than one filed under six; and the hundredth
            # listener says less than the second (the logarithm)
            scores[show] = sum(taste[name] for name in shared) / (1 + len(catalogue.genres[show])) * math.log1p(people)
            because[show] = example[max(shared, key=lambda name: (taste[name], name))]
    return [Found(show, because[show]) for show in _ranked(scores)]


def popular(person: Person, catalogue: Catalogue) -> list:
    """The language's own first; the world's after them, for languages few people here speak."""
    own = _ranked(catalogue.listeners.get(person.language, {}))
    known = set(own)
    return [Found(show) for show in own + [show for show in _ranked(catalogue.listeners.get(EVERYBODY, {})) if show not in known]]


SOURCES: dict[str, Source] = {'together': together, 'genre': genre, 'popular': popular}


def advise(person: Person, catalogue: Catalogue, weights: Mapping[str, float]) -> list:
    """list[Advice], the best first, without the person's own shows. A source of weight 0 is not asked."""
    points, found = {}, {}
    for name, weight in weights.items():
        if not weight:
            continue
        # own and forbidden shows leave before places are given: they must not hold one
        listed = [item for item in SOURCES[name](person, catalogue)
                  if item.show in catalogue.genres and item.show not in person.own]
        for place, item in enumerate(listed[:DEPTH], 1):
            points[item.show] = points.get(item.show, 0.0) + weight / (SMOOTH + place)
            found.setdefault(item.show, {})[name] = item
    return [Advice(show, points[show], *_reason(found[show])) for show in _ranked(points)]


def home_languages(listeners: Mapping[str, Mapping[int, int]]) -> dict[int, str]:
    """show -> the language most of its audience speaks, for shows where that says something.

    Quarks Daily is German, and Germans with Telegram in English made it "popular in English" (2026-12-25: advised to
    67 of 147). A show has a home when half of its listeners share one language, HOME_CROWD people at least. English is
    nobody's home: half of the world has its Telegram in English."""
    total, homes = {}, {}
    listeners = {language: audience for language, audience in listeners.items() if language != EVERYBODY}
    for audience in listeners.values():
        for show, people in audience.items():
            total[show] = total.get(show, 0) + people
    for language, audience in listeners.items():
        if language != 'en':
            homes.update({show: language for show, people in audience.items() if people >= HOME_CROWD and 2 * people >= total[show]})
    return homes


def _reason(found: Mapping[str, Found]) -> tuple:
    """The strongest TRUE thing to say: two people in common are a reason to rank, not one to state."""
    if 'together' in found and found['together'].sure:
        return BECAUSE, found['together'].because
    if 'genre' in found:
        return GENRE, found['genre'].because
    if 'together' in found:
        return SIMILAR, found['together'].because
    return POPULAR, None


def _ranked(scores: Mapping) -> list:
    """The keys by score; equals by number, so the same data always gives the same list."""
    return sorted(scores, key=lambda key: (-scores[key], key))
