# -*- coding: utf-8 -*-
"""The algorithm on worlds small enough to count by hand (algorithm.py, neighbours.py).

Run from the repo root: python app/service/recommend/test_recommend.py
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from app.service.recommend import algorithm, neighbours  # noqa: E402
from app.service.recommend.algorithm import BECAUSE, GENRE, POPULAR, SIMILAR, Catalogue, Person, advise  # noqa: E402

DARKNET, HARD_FORK, TED, LONELY = 1, 2, 3, 4
WEIGHTS = {'together': 1.0, 'genre': 0.5, 'popular': 0.5}
# Ann and Bob follow Darknet and Hard Fork, Vera Darknet and TED, Gleb and Dina TED alone
FOLLOWS = {'ann': {DARKNET, HARD_FORK}, 'bob': {DARKNET, HARD_FORK}, 'vera': {DARKNET, TED}, 'gleb': {TED}, 'dina': {TED}}
GENRES = {DARKNET: {'Technology'}, HARD_FORK: {'Technology'}, TED: {'Society'}, LONELY: {'Technology'}}


def world(follows=None, genres=None, may=None):
    follows, genres = follows or FOLLOWS, {show: frozenset(names) for show, names in (genres or GENRES).items()}
    may = set(genres) if may is None else may
    near = dict(neighbours.count(follows, may))
    audience = {}
    for shows in follows.values():
        for show in shows:
            if show in may:
                audience[show] = audience.get(show, 0) + 1
    return Catalogue({show: genres[show] for show in may}, {'en': audience}, lambda show: near.get(show, ()), genres)


def person(*own, language='en'):
    return Person(language, frozenset(own))


class NeighboursTest(unittest.TestCase):
    def test_the_votes_of_the_example(self):
        near = {item.show: item for item in dict(neighbours.count(FOLLOWS, set(GENRES)))[DARKNET]}
        vote = 1 / math.log(4)  # each of them follows two shows: 0.72
        self.assertAlmostEqual(near[HARD_FORK].score, 2 * vote / math.sqrt((3 + 5) * (2 + 5)))  # 0.19
        self.assertAlmostEqual(near[TED].score, vote / math.sqrt((3 + 5) * (3 + 5)))  # 0.09
        self.assertEqual((near[HARD_FORK].common, near[TED].common), (2, 1))

    def test_who_follows_much_votes_quieter(self):
        near = dict(neighbours.count({'a': {1, 2}, 'b': {1, 3} | set(range(10, 40))}, {2, 3}))[1]
        self.assertEqual([item.show for item in near], [2, 3])

    def test_a_collector_does_not_vote_and_a_forbidden_show_is_nobodys_neighbour(self):
        self.assertEqual(dict(neighbours.count({'a': set(range(neighbours.COLLECTOR + 1))}, set(range(100)))), {})
        self.assertEqual({item.show for item in dict(neighbours.count(FOLLOWS, {HARD_FORK}))[DARKNET]}, {HARD_FORK})


class AdviceTest(unittest.TestCase):
    def test_the_sums_of_the_example(self):
        first, second = advise(person(DARKNET), world(genres={k: v for k, v in GENRES.items() if k != LONELY}), WEIGHTS)
        self.assertEqual((first.show, second.show), (HARD_FORK, TED))
        # together 1st, genre 1st, popular 2nd      together 2nd, another genre, popular 1st
        self.assertAlmostEqual(first.score, 1 / 21 + .5 / 21 + .5 / 22)
        self.assertAlmostEqual(second.score, 1 / 22 + .5 / 21)

    def test_agreement_of_lists_beats_the_top_of_one(self):
        lists = {'a': [algorithm.Found(show) for show in (1, 2, 3)], 'b': [algorithm.Found(show) for show in (4, 2, 5)]}
        saved = dict(algorithm.SOURCES)
        algorithm.SOURCES.update({name: lambda *_, found=found: found for name, found in lists.items()})
        try:
            catalogue = Catalogue({show: frozenset() for show in range(1, 6)}, {}, lambda show: (), {})
            self.assertEqual(advise(person(), catalogue, {'a': 1, 'b': 1})[0].show, 2)
        finally:
            algorithm.SOURCES.clear()
            algorithm.SOURCES.update(saved)

    def test_never_ones_own_nor_a_show_that_may_not_be_advised(self):
        advised = {item.show for item in advise(person(DARKNET, TED), world(may={DARKNET, HARD_FORK}), WEIGHTS)}
        self.assertEqual(advised, {HARD_FORK})

    def test_a_dead_show_of_ones_own_still_says_what_one_likes(self):
        self.assertEqual(advise(person(DARKNET), world(may={HARD_FORK, TED}), {'genre': 1})[0].show, HARD_FORK)

    def test_somebody_new_gets_what_is_popular(self):
        advice = advise(person(), world(), WEIGHTS)
        self.assertEqual([(item.show, item.reason) for item in advice[:2]], [(DARKNET, POPULAR), (TED, POPULAR)])

    def test_a_language_of_few_listeners_gets_what_the_world_listens_to(self):
        """2026-12-25: a newcomer whose language nobody here speaks got an empty list."""
        lonely = Catalogue({show: frozenset(names) for show, names in GENRES.items()},
                           {'uz': {LONELY: 1}, algorithm.EVERYBODY: {DARKNET: 3, HARD_FORK: 2, TED: 3, LONELY: 1}},
                           lambda show: (), {show: frozenset(names) for show, names in GENRES.items()})
        self.assertEqual([item.show for item in advise(person(language='uz'), lonely, WEIGHTS)], [LONELY, DARKNET, TED, HARD_FORK])
        self.assertEqual(advise(person(DARKNET, language='xx'), lonely, {'genre': 1})[0].show, HARD_FORK)

    def test_a_world_of_nobody_is_no_error(self):
        self.assertEqual(advise(person(language='xx'), world(), {'popular': 1, 'genre': 1}), [])

    def test_a_source_of_no_weight_is_not_asked(self):
        saved = algorithm.SOURCES['genre']
        algorithm.SOURCES['genre'] = lambda *_: self.fail('asked')
        try:
            advise(person(DARKNET), world(), {'together': 1, 'genre': 0})
        finally:
            algorithm.SOURCES['genre'] = saved


class HomeTest(unittest.TestCase):
    def test_half_of_one_language_is_a_home_and_english_is_nobodys(self):
        listeners = {'de': {1: 5, 2: 2, 3: 3}, 'en': {1: 5, 3: 9, 4: 20}, 'es': {4: 2},
                     algorithm.EVERYBODY: {1: 10, 2: 2, 3: 12, 4: 22}}
        self.assertEqual(algorithm.home_languages(listeners), {1: 'de'})


class ReasonTest(unittest.TestCase):
    """Only what is true is said."""

    def reason(self, common, genres):
        follows = {'p%d' % n: {DARKNET, TED} for n in range(common)}
        return next(item for item in advise(person(DARKNET), world(follows, genres), WEIGHTS) if item.show == TED)

    def test_three_people_in_common_are_a_reason_two_are_not(self):
        apart = {DARKNET: {'Technology'}, TED: {'Society'}}
        self.assertEqual((self.reason(3, apart).reason, self.reason(3, apart).because), (BECAUSE, DARKNET))
        self.assertEqual((self.reason(2, apart).reason, self.reason(2, apart).because), (SIMILAR, DARKNET))

    def test_a_shared_genre_is_said_before_two_people(self):
        alike = {DARKNET: {'Technology'}, TED: {'Technology'}}
        self.assertEqual((self.reason(2, alike).reason, self.reason(2, alike).because), (GENRE, DARKNET))


if __name__ == '__main__':
    unittest.main()
