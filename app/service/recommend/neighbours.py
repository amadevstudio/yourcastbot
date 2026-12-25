# -*- coding: utf-8 -*-
"""Which shows are heard together: "people who follow this follow that too".

Every person votes for each pair of shows they follow. Two corrections make the votes mean something:

    1. The more somebody follows, the quieter each vote: 1 / ln(2 + shows). Two shows were chosen (0.72), fifty were
       collected (0.25).
    2. The sum is divided by the size of both audiences: sqrt((people of A + 5) * (people of B + 5)). Everybody
       follows a hit, so it meets every show by chance; without this Huberman Lab would be "close" to all of them.
       The 5 keeps a show of one listener from leaping to the top by a single vote.

One night's count over 27,000 subscriptions takes 0.3 s and 17 MB: one show at a time, nothing of the whole table of
pairs is held in memory. Pure. Lock: python app/service/recommend/test_recommend.py
"""
import heapq
import math
from collections import Counter, defaultdict
from typing import Collection, Iterator, Mapping

from app.service.recommend.algorithm import Near

KEEP = 30  # neighbours kept per show
COLLECTOR = 60  # who follows more than this follows everything: an import of a whole app says nothing of taste
EVEN = 5


def count(follows: Mapping[object, Collection[int]], may_advise: Collection[int]) -> Iterator[tuple]:
    """(show, [Near, ...]) for every show that has neighbours. `follows`: person -> their shows; `may_advise`: the
    shows worth keeping as a neighbour (alive, of the catalog)."""
    people = Counter(show for shows in follows.values() for show in shows)
    fans = defaultdict(list)
    for person, shows in follows.items():
        if 1 < len(shows) <= COLLECTOR:
            for show in shows:
                fans[show].append(person)
    for show, theirs in fans.items():
        votes, common = defaultdict(float), Counter()
        for person in theirs:
            vote = 1 / math.log(2 + len(follows[person]))
            for other in follows[person]:
                if other != show and other in may_advise:
                    votes[other] += vote
                    common[other] += 1
        if votes:
            yield show, [Near(other, score, common[other]) for score, other in heapq.nlargest(
                KEEP, ((votes[other] / math.sqrt((people[show] + EVEN) * (people[other] + EVEN)), other) for other in votes))]
