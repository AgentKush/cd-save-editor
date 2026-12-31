"""Quests that would make the game change to another character while it loads
the save, which it may answer with an error: on made-up quests and saves, and
on real ones with the game's own tables (skipped without ``CDSE_TEST_SAVES``
and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
``CDSE_TEST_STOPPED_SAVE`` is the folder of a save that got this error."""
from __future__ import annotations

import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from cdse.engine import quest_edits as E
from cdse.engine import quest_guard as G
from cdse.engine import save_editor as S
from cdse.engine import save_journal as N
from cdse.engine.game_data import BadValue
from cdse.engine.quest_tables import Link
from tests import journal_synthetic as Q
from tests import map_synthetic as P
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_finish import finish, written
from tests.test_save_journal import body, gate, make  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

STOPPED = os.environ.get("CDSE_TEST_STOPPED_SAVE", "")
DAMIANE, OONGKA = 4, 6
#: a scene that Kliff can't be played in
SLEEP = 821
_works = Q.works


def flow(*after: tuple[int, int], at=("begins", "ends")) -> G.Flow:
    """The traitor's step starts the scene ``at`` these times.
    ``after`` are quests that start by themselves, each with the one
    before."""
    works = _works(True)
    of = {q: tuple(s.key for s in w.steps) for q, w in works.quests.items()}
    return G.Flow(
        {SLEEP: G.Rule(Q.SIEGE, (OONGKA,), (G.KLIFF,))},
        {Q.SIEGE: (SLEEP,)}, {SLEEP: (SLEEP,)},
        {t.key: G.Leads(q, 0 if t is s else s.key, tuple(
            g.key for g in t.goals if not g.optional),
            **(dict.fromkeys(at, G.Starts((SLEEP,)))
               if t.key == 531 else {}))
         for q, w in works.quests.items()
         for s in w.steps for t in (s, *s.goals)},
        {s.key: tuple(g.key for g in s.goals)
         for w in works.quests.values() for s in w.steps},
        of, of, {q: G.Starts(steps=k[:1]) for q, k in of.items()},
        {a: (b,) for a, b in after})


@pytest.fixture
def scene(monkeypatch):
    """The made-up quests with :func:`flow`."""
    def use(*after: tuple[int, int], **how) -> None:
        def works(dlc: bool = False):
            got = _works(dlc)
            got.quests[Q.SIEGE] = replace(got.quests[Q.SIEGE],
                                          stages=frozenset((SLEEP,)))
            return replace(got, flow=flow(*after, **how))
        monkeypatch.setattr(Q, "works", works)
    return use


# ── the walk ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("rule, played, away", [
    (G.Rule(1), 1, False),
    (G.Rule(1, (1,)), DAMIANE, False),          # back to Kliff always works
    (G.Rule(1, (), (DAMIANE,)), DAMIANE, False),
    (G.Rule(1, (), (1,)), 1, True),
    (G.Rule(1, (), (1,)), OONGKA, False),       # who is played stays
    (G.Rule(1, (OONGKA,)), 1, True),
    (G.Rule(1, (DAMIANE, 1), (), True), 1, False),
    (G.Rule(1, (DAMIANE, 1), (), True), DAMIANE, False),
    (G.Rule(1, (DAMIANE, 1), (), True), OONGKA, True),
    (G.Rule(1, (DAMIANE, 1)), OONGKA, False),
    (G.Rule(1, (1, DAMIANE), (), True), OONGKA, False)])
def test_who_a_scene_wants(rule, played, away):
    assert rule.sends_away(played) is away


def _away(f: G.Flow, done=(), run=None, scenes=None, finish=(), restart=()):
    steps = dict.fromkeys(done, 5) | (run or {})
    return G.sent_away(f, {q: 5 for q in done if q < 100}, steps,
                       scenes or {}, finish, restart)


@pytest.mark.parametrize("bans, played, away", [
    ((1, OONGKA), OONGKA, True), ((1, OONGKA), DAMIANE, False),
    ((OONGKA,), OONGKA, False), ((), OONGKA, False)])
def test_who_a_scene_does_without(bans, played, away):
    """Back to Kliff works, unless he can't be there either."""
    assert G.Rule(1, (), bans).sends_away(played) is away


def test_two_scenes_that_do_without_both():
    """Each alone is well: one has no Kliff, the other no Oongka."""
    f = flow()
    one, two = SLEEP, SLEEP + 1
    f = replace(f, rules={one: G.Rule(Q.SIEGE, (), (G.KLIFF,)),
                          two: G.Rule(Q.SIEGE, (), (OONGKA,))},
                scenes={one: (one,), two: (two,)})

    def got(scenes, played=OONGKA, at=(two,)):
        g = replace(f, first={**f.first, Q.CAMP: G.Starts(at)})
        return G.sent_away(g, {}, {}, scenes, (), (Q.CAMP,), played)
    assert not got({})                      # back to Kliff
    assert got({one: 2}) == {two: Q.CAMP}   # who isn't allowed
    assert not got({one: 5}) and not got({one: 2}, DAMIANE)
    # also when both start now
    assert got({}, at=(one, two)) == {two: Q.CAMP}
    assert got({}, at=(two, one)) == {two: Q.CAMP}


def test_one_for_kliff_and_one_without_him():
    """The game would go back to Kliff, but he can't be there."""
    kliff = G.Rule(Q.CAMP, (G.KLIFF,), (), True)
    assert not kliff.sends_away(OONGKA) and kliff.goes_back(OONGKA)
    assert not kliff.goes_back(G.KLIFF)
    # who may be there as well isn't changed, nor for one that doesn't lead
    assert not G.Rule(1, (G.KLIFF, OONGKA), (), True).goes_back(OONGKA)
    assert not G.Rule(1, (G.KLIFF,)).goes_back(OONGKA)
    one, two = SLEEP, SLEEP + 1
    f = replace(flow(), rules={one: G.Rule(Q.SIEGE, (OONGKA,), (G.KLIFF,)),
                               two: kliff},
                scenes={one: (one,), two: (two,)})

    def got(scenes, *at):
        g = replace(f, first={**f.first, Q.CAMP: G.Starts(at)})
        return G.sent_away(g, {}, {}, scenes, (), (Q.CAMP,), OONGKA)
    assert not got({}, one) and not got({}, two)
    assert got({}, one, two) and got({}, two, one)
    # or one of them runs already
    assert got({one: 2}, two) == {two: Q.CAMP}
    assert got({two: 2}, one) == {one: Q.CAMP}
    assert not got({two: 5}, one)


def test_what_starts_one():
    f = flow((Q.CAMP, Q.SIEGE), at=("begins",))
    # the one before it starts it, and a step that is over doesn't begin
    assert not _away(f, finish=[Q.SIEGE])
    assert _away(f, finish=[Q.CAMP]) == {SLEEP: Q.CAMP}
    assert _away(f, restart=[Q.SIEGE]) == {SLEEP: Q.SIEGE}
    assert not _away(f, finish=[Q.AMBUSH, Q.FAVOR, Q.FISH])
    # a scene that is over doesn't start again, one that runs counts
    assert not _away(f, finish=[Q.CAMP], scenes={SLEEP: 4})
    assert not _away(f, finish=[Q.CAMP], scenes={SLEEP: 5})
    assert _away(f, finish=[Q.SIEGE], scenes={SLEEP: 2}) == {SLEEP: Q.SIEGE}
    # one that belongs to a scene that ended starts all the same, but not
    # one of a scene that is done
    whole = 820
    g = replace(f, scenes={**f.scenes, whole: (SLEEP,)})
    g.steps[531] = replace(g.steps[531], begins=G.Starts((whole,)))
    assert _away(g, finish=[Q.CAMP], scenes={whole: 4}) == {SLEEP: Q.CAMP}
    assert not _away(g, finish=[Q.CAMP], scenes={whole: 5})
    assert not _away(g, finish=[Q.CAMP], scenes={whole: 4, SLEEP: 4})
    # a quest that is over starts the ones after it once more
    f = flow((Q.AMBUSH, Q.CAMP), (Q.CAMP, Q.SIEGE), at=("begins",))
    done = (Q.CAMP, 521, 522, 523)
    assert _away(f, done, finish=[Q.AMBUSH]) == {SLEEP: Q.AMBUSH}
    # what a finished step starts when it ends
    f = flow(at=("ends",))
    assert _away(f, finish=[Q.SIEGE]) == {SLEEP: Q.SIEGE}
    assert not _away(f, (531, 5311), finish=[Q.SIEGE])
    assert _away(f, (531,), finish=[Q.SIEGE])       # its goal is still open
    assert not _away(f, restart=[Q.SIEGE])


def test_a_step_that_a_reward_finishes():
    f = flow((Q.CAMP, Q.SIEGE))
    f.steps[551] = replace(f.steps[551], finishes=(5231,))
    got = _away(f, (521, 522), finish=[Q.REWARD])
    assert got == {SLEEP: Q.REWARD}
    assert not _away(f, (521,), finish=[Q.REWARD])  # that isn't all of it
    f = flow()
    f.steps[551] = replace(f.steps[551], quests=(Q.SIEGE,))
    assert _away(f, finish=[Q.REWARD]) == {SLEEP: Q.REWARD}


def test_which_ones_alone():
    calls = []

    def look(some: list[int]) -> dict[int, int]:
        calls.append(some)
        found = [k for k in some if k in (3, 90)]
        return {7: found[-1]} if found else {}
    assert set(G.blocked(range(200), look)) == {3, 90}
    assert len(calls) < 40


def _start(key: int, *more: int, at: int, size: int, on: bool) -> bytes:
    out = bytearray(size)
    out[:4] = key.to_bytes(4, "little")
    out[at] = on
    return bytes(out)


def test_reading_the_records():
    none, story = {"flag": 0}, {"flag": 1, "value": {"m0": b"SCENE_1"}}

    def stage(quest: int, players=(), bans=(), parent=0, inside=(),
              section=none, kind: int = 1) -> dict:
        return {
            "_parentQuest": quest, "_sequencerStage": section,
            "_stageDataType": kind,
            "_characterDesc": {"flag": 1, "value": {
                "m1": list(players), "m2": list(bans)}}
            if players or bans else none,
            "_hierarchyDesc": {"flag": 1, "value": {"v": {
                "m0": parent, "m2": list(inside)}}}
            if parent or inside else none}
    scenes = {
        1: stage(10), 2: stage(10, (1,)), 3: stage(10, (6,), (1,)),
        4: stage(10, inside=(3,)), 5: stage(10, parent=3),
        6: stage(11, section=story, kind=0),
        7: stage(11, section=story), 8: stage(10, (4,), inside=(9,)),
        9: stage(10, parent=8, section=story, kind=0)}

    def mission(quest: int, parent: int = 0, goals=(), optional: int = 0,
                scenes=(), next_=(), results=()) -> dict:
        return {
            "_parentQuest": quest, "_parentMissionInfo": parent,
            "_subMissionList": list(goals), "_optional": optional,
            "_executeStageList": [
                _start(k, at=23, size=24, on=on) for k, on in scenes],
            "_branchMissionList": [
                _start(k, at=18, size=20, on=on) for k, on in next_],
            "_resultDataList": [{"m0": x} for x in results]}
    missions = {
        20: mission(10, goals=(21, 22, 99), scenes=((1, True), (4, True))),
        21: mission(10, 20, next_=((23, False),)),
        22: mission(10, 20, optional=1),
        23: mission(10, optional=1, scenes=((9, False),),
                    results=({"m0": 2, "m8": 21}, {"m0": 7, "m10": 11},
                             {"m0": 0, "m8": 0}))}
    quests = {
        10: {"_missionList": [20, 23], "_startPlayerList": [],
             "_startStage": 0, "_startMission": 20, "_stageList": [1],
             "_branchDataList": [_start(11, at=18, size=20, on=False),
                                 _start(12, at=18, size=20, on=True)]},
        11: {"_missionList": [], "_startPlayerList": [4], "_startStage": 6,
             "_startMission": 0, "_stageList": [6], "_branchDataList": []}}
    f = G.read_flow(quests, missions, scenes)
    # the ones for Kliff alone, or without a rule, aren't kept
    assert f.rules == {
        3: G.Rule(10, (6,), (1,)), 6: G.Rule(11, (4,), (), True),
        8: G.Rule(10, (4,)), 9: G.Rule(10, (4,), (), True)}
    assert f.scenes[4] == f.scenes[5] == f.scenes[3] == (3,)
    assert set(f.scenes[9]) == set(f.scenes[8]) == {8, 9}
    assert 1 not in f.scenes and 7 not in f.scenes
    assert f.steps[20] == G.Leads(10, 0, (21,), G.Starts((4,)))
    assert f.steps[21] == G.Leads(10, 20, ends=G.Starts(steps=(23,)))
    assert f.steps[23] == G.Leads(10, ends=G.Starts((9,)), finishes=(21,),
                                  quests=(11,))
    assert f.needs[10] == (20,) and f.all_of[10] == (20, 23)
    assert f.first == {10: G.Starts(steps=(20,)), 11: G.Starts((6,))}
    assert f.after == {10: (11,), 11: ()}


# ── made-up saves ──────────────────────────────────────────────────────


def test_a_quest_with_another_character(make, scene):  # noqa: F811
    scene((Q.CAMP, Q.SIEGE))
    doc = make()
    was, w = body(doc).to_bytes(), doc.journal.work
    w.everything = True
    assert not w.danger and not w.problem()
    assert w.why_finish(Q.SIEGE) == (
        "You play another character in this quest, so do it in the game. "
        "Completing it here can make the game log you out with an error.")
    assert w.why_finish(Q.CAMP).startswith(
        "Do this quest in the game. After it \u201cThe Traitor Falls\u201d "
        "starts, where you play another character.")
    for key in (Q.SIEGE, Q.CAMP):
        for more in (False, True):
            with pytest.raises(BadValue, match="log you out"):
                w.finish(key, more)
    # the others are there as before
    assert not w.why_finish(Q.FAVOR) and not w.why_finish(Q.FISH)
    got = w.preview_all(True, False)
    assert not got.quests
    assert ("You play another character in \u201cThe Traitor Falls\u201d, so "
            "do both in the game.") in got.why
    got = w.preview_all(True, True)
    assert set(got.quests) == {Q.FAVOR, Q.FISH, Q.VOYAGE} and not got.why
    assert (got.play, got.behind, got.up_to) == ((Q.CAMP, Q.SIEGE), 2, 0)
    assert written(doc).to_bytes() == was


def test_all_of_them_without_the_few(make, scene, monkeypatch):  # noqa: F811
    """One without Kliff is left out, not all that go back to him, and the
    player is told."""
    scene()
    w = make().journal.work
    w.everything = True
    _as(w, OONGKA)

    def both(quests, again=(), tiles=None, played=0):
        quests = {*quests}
        if not {Q.FAVOR, Q.FISH} <= quests:
            return {}
        return {SLEEP: Q.FAVOR} if played == G.KLIFF else {
            SLEEP + 1: Q.FISH}
    monkeypatch.setattr(w, "_sent_away", both)
    got = w.preview_all(True, True)
    assert Q.FISH in got.quests and Q.FAVOR not in got.quests
    assert "another character" in got.out[Q.FAVOR]
    # what was chosen before stays
    w.finish(Q.FAVOR)
    got = w.preview_all(True, True)
    assert Q.FISH not in got.quests and Q.FISH in got.out


def _as(w, played: int, *others: int) -> None:
    w._played, w._others = played, others
    w._away.clear()
    w._away_again.clear()


def test_the_one_who_is_wanted_is_played(make, scene):  # noqa: F811
    """In the game the player switched to him, and saved."""
    scene((Q.CAMP, Q.SIEGE))
    w = make().journal.work
    w.everything = True
    _as(w, G.KLIFF, OONGKA)
    switch = "switch to Oongka"
    assert switch in w.why_finish(Q.SIEGE) and switch in w.why_finish(Q.CAMP)
    _as(w, G.KLIFF, DAMIANE)
    assert "switch to" not in w.why_finish(Q.SIEGE)
    _as(w, OONGKA, G.KLIFF)
    assert not w.why_finish(Q.SIEGE) and not w.why_finish(Q.CAMP)
    w.finish(Q.SIEGE, True)
    assert not w.problem()


def test_who_has_to_be_somebody_else_first(make, scene, monkeypatch):  # noqa: F811
    """A quest runs without Kliff: that one first, but only when it can be
    completed here."""
    scene()
    w = make(quests={Q.AMBUSH: 5, Q.CAMP: 5, Q.SIEGE: 2},
             scenes=[(SLEEP, 2)]).journal.work
    _as(w, OONGKA)
    monkeypatch.setattr(w, "_stops", lambda: {
        Q.FISH: {SLEEP: Q.FISH}})
    assert "Complete \u201cThe Traitor Falls\u201d first" in w.held(Q.FISH)
    assert w._why_behind(Q.FISH) == w.held(Q.FISH)
    monkeypatch.setattr(w, "_stops", lambda: {
        Q.FISH: {SLEEP: Q.FISH}, Q.SIEGE: {SLEEP: Q.SIEGE}})
    assert not w.held(Q.FISH) and not w.held(Q.SIEGE)
    assert "first, load" not in w._why_behind(Q.SIEGE)


def test_the_story_goes_up_to_it(make, scene):  # noqa: F811
    scene()
    w = make().journal.work
    w.everything = True
    got = w.preview_all(True, True)
    assert set(got.quests) == {Q.CAMP, Q.FAVOR, Q.FISH, Q.VOYAGE}
    assert (got.play, got.behind, got.up_to) == ((Q.SIEGE,), 1, Q.CAMP)
    assert not got.again                    # there is nothing after it
    # only the main quests stop there
    assert not w.preview_all(False, True).play
    w.finish_all(got)
    assert not w.problem()


def test_a_main_quest_that_needs_nothing_of_it(make, scene):  # noqa: F811
    """It comes later in the story, and can be completed all the same."""
    scene((Q.CAMP, Q.SIEGE))
    w = make().journal.work
    w.book.quests[Q.FISH] = replace(w.book.quests[Q.FISH], story=True)
    assert w.comes_before(Q.SIEGE, Q.FISH) and not w.why_finish(Q.FISH)
    got = w.preview_all(True, False)
    assert got.quests == (Q.FISH,) and not got.why
    assert (got.play, got.behind, got.up_to) == ((Q.CAMP, Q.SIEGE), 2, 0)
    assert [w.another(k) for k in (Q.CAMP, Q.SIEGE, Q.FISH)] == [
        Q.SIEGE, Q.SIEGE, 0]
    w.finish_all(got)
    assert not w.problem() and not w._sent_away(w.finishing)


def test_a_quest_after_one_with_another_character(make, scene):  # noqa: F811
    scene()
    w = make(quests={Q.AMBUSH: 5, Q.CAMP: 5, Q.SIEGE: 2}).journal.work
    book = w.book
    # one of the story waits, one of a faction only with those before it
    w.book.quests[Q.FISH] = replace(book.quests[Q.FISH], story=True)
    object.__setattr__(book, "links", (
        *book.links, Link(Q.SIEGE, Q.FISH)))
    book.__dict__.pop("_both", None)
    book.__dict__.pop("_order", None)
    w.everything = True
    assert w.why_finish(Q.FISH) == (
        "The story comes to \u201cThe Traitor Falls\u201d before this one. "
        "You play another character there, so do that in the game. Then save "
        "there and open the save here again.")
    w.book.quests[Q.FISH] = replace(book.quests[Q.FISH], story=False)
    assert not w.why_finish(Q.FISH)
    assert "The story comes to" in w.preview_finish(Q.FISH, True).why


def test_it_is_open_again_when_he_has_played_it(make, scene):  # noqa: F811
    scene((Q.CAMP, Q.SIEGE))
    w = make(quests={Q.AMBUSH: 5, Q.CAMP: 2, Q.SIEGE: 5},
             missions=Q.rows(_531=Q.ENDED, _5311=Q.ENDED),
             scenes=[(SLEEP, 4)]).journal.work
    assert not w.why_finish(Q.CAMP)
    # nor does it start from its first step
    assert w.why_restart(Q.SIEGE) == (
        "You play another character at the start of this quest. Resetting it "
        "can make the game log you out with an error.")
    with pytest.raises(BadValue):
        w.restart(Q.SIEGE)
    assert not w.why_restart(Q.AMBUSH)
    assert Q.SIEGE not in w.after(Q.AMBUSH)
    assert w.stays_done(Q.AMBUSH) == [Q.SIEGE]
    w.restart(Q.AMBUSH, True)
    assert Q.SIEGE not in w.restarting and not w.problem()


def test_changes_that_only_do_it_together(make, scene, monkeypatch):  # noqa: F811
    scene()
    doc = make()
    w = doc.journal.work
    real = w._sent_away

    def both(quests, again=()):
        quests = list(quests)
        return {SLEEP: Q.FAVOR} if {Q.CAMP, Q.FAVOR} <= {*quests} \
            else real(quests, again)
    w.finish(Q.CAMP)
    monkeypatch.setattr(w, "_sent_away", both)
    assert "With your other changes" in w.preview_finish(Q.FAVOR).why
    # and if they came to be there all the same, nothing is saved
    doc._edits[finish(Q.FAVOR), E.ON] = E.PICKED
    assert "Take some of them back" in w.problem()
    with pytest.raises(S.SaveProblem, match="another character"):
        S.save(doc)
    del doc._edits[finish(Q.FAVOR), E.ON]
    got = w.preview_all(True, True)
    assert Q.FAVOR not in got.quests


def _bad(**how) -> dict:
    """A save in which the traitor was completed here, not yet loaded."""
    return {"quests": {Q.AMBUSH: 5, Q.CAMP: 5, Q.SIEGE: 2, Q.FAVOR: 2},
            "missions": Q.rows(_531={"_state": 5, "_uiState": 1}), **how}


def test_a_save_that_is_like_that_already(make, scene, monkeypatch):  # noqa: F811
    scene()
    doc = make(**_bad())
    w = doc.journal.work
    assert w.danger == E.DANGER == doc.danger() and "Backups" in E.DANGER
    for why in (w.why_finish(Q.FAVOR), w.why_restart(Q.AMBUSH), w.problem(),
                w.preview_all(True, True).why):
        assert why == E.DANGER
    # nothing at all is written over it, also when nobody looked at the
    # Journal
    for journal in (doc.journal, None):
        doc.journal = journal
        doc.set(S.MONEY, doc.money.name, 5)
        with pytest.raises(S.SaveProblem, match="Don't load this save"):
            S.save(doc)
        doc.discard()
    # one without such quests isn't read for that
    doc = make()
    doc.journal = None
    monkeypatch.setattr(doc, "open_journal", lambda *_a: pytest.fail("read"))
    assert not doc.danger()


def test_a_reset_that_waits_for_the_game(make, scene):  # noqa: F811
    scene()
    doc = make(quests={Q.AMBUSH: 5, Q.CAMP: 5, Q.SIEGE: {
        "_state": 1, "_delayedFromQuestKey": Q.SIEGE}},
        missions=Q.rows(_531=None, _5311=None))
    assert doc.journal.work.danger
    # it is said, and nothing is saved, also when nobody looked at the
    # Journal
    doc.journal = None
    doc.set(S.MONEY, doc.money.name, 5)
    with pytest.raises(S.SaveProblem, match="Don't load this save"):
        S.save(doc)
    doc.journal = None
    assert doc.danger() == E.DANGER


@pytest.mark.parametrize("how", ["no texts", "shut", "fails", "no game"])
def test_quests_that_cant_be_checked(make, scene, monkeypatch, how):  # noqa: F811
    """Such a save may be one that must not be loaded, so nothing is written
    over it."""
    scene()
    doc = make(**_bad())
    if how == "no texts":
        monkeypatch.setattr(doc.journal.work, "book", replace(
            doc.journal.work.book, quests={}))
    elif how == "shut":
        doc.journal.work.shut = E.NOT_READ
    else:
        doc.journal = None

        def fails(*_a):
            raise OSError("made-up fault")
        monkeypatch.setattr(doc, "open_journal", fails)
        if how == "no game":
            doc._catalog = None
    assert doc.danger() == E.UNSURE
    doc.set(S.MONEY, doc.money.name, 5)
    if how != "fails":
        with pytest.raises(S.SaveProblem, match="can't tell whether"):
            S.save(doc)


def test_a_step_that_just_began_isnt_read_for_at_opening(make, monkeypatch):  # noqa: F811
    """It may be a challenge, which only saving has to know."""
    doc = make()
    doc.journal = None
    monkeypatch.setattr(S.OpenSave, "_quests_wait", lambda _s: True)
    monkeypatch.setattr(doc, "open_journal", lambda *_a: pytest.fail("read"))
    assert not doc.danger()


def test_what_only_the_dlc_says(make, scene, gate, monkeypatch):  # noqa: F811
    """The game may go by the DLC's tables where Save Editor leaves them alone."""
    gate["dlc"] = P.SHUT_DLC
    monkeypatch.setattr(Q, "works", lambda dlc=False: replace(
        _works(dlc), flow=flow()) if dlc else _works(dlc))
    w = make().journal.work
    assert w.book.works.flow == G.Flow()
    assert "another character" in w.why_finish(Q.SIEGE)


def test_a_save_that_keeps_its_scenes_otherwise(make):  # noqa: F811
    types = [(n, [f for f in fs if (n, f[0]) != ("StageStateData", "_state")])
             for n, fs in Q.TYPES]
    assert make(types=types).journal.work.shut == E.NOT_READ


# ── real saves ─────────────────────────────────────────────────────────


def test_the_games_own_scenes(cat):  # noqa: F811
    from cdse.engine import journal_tables as J
    book = J.load_journal(cat).quests_dlc
    f = book.works.flow
    away = {k for k, r in f.rules.items() if r.sends_away(G.KLIFF)}
    # few, and all in quests that the player can see
    assert 5 < len(away) < 60
    assert {f.rules[k].quest for k in away} <= book.quests.keys()
    # to begin with these can't be completed: they, and what starts one
    stops = G.blocked(book.quests, lambda some: G.sent_away(
        f, {}, {}, {}, some))
    of = {f.rules[k].quest for k in away}
    assert of <= stops.keys() and len(stops) <= 2 * len(of)
    assert all(q in of or set(f.after[q]) & of for q in stops)
    # nobody has to believe that nothing else does it
    rest = [k for k in book.quests if k not in stops]
    assert not G.sent_away(f, {}, {}, {}, rest)


def test_no_change_to_a_real_save_does_it(slot, cat, gate):  # noqa: F811
    doc = S.open_save(slot, cat)
    w = doc.open_journal().work
    assert not w.danger and not doc.danger()
    stops, flow_ = w._stops(), w.book.works.flow
    away = {r.quest for r in flow_.rules.values() if r.sends_away(G.KLIFF)}
    done = {k for k, s in w._rows.quests.items() if s == 5}
    assert away - done <= stops.keys()
    for k in stops:
        for more in (False, True):
            assert w.preview_finish(k, more).why
    got = w.preview_all(True, True)
    assert got.quests and not away & {*got.quests}
    assert bool(got.play) == bool(stops)
    story = [k for k in w._story if k in got.quests]
    if stops:
        # up to it, and what needs nothing of it
        first = w._story.index(got.play[0])
        story, later = ([k for k in story if (w._story.index(k) < first) == b]
                        for b in (True, False))
        assert got.up_to == (story or [0])[-1] and got.behind
        assert not any(w.why_finish(k) or w._first_stop(k) for k in later)
        assert got.again == bool(
            {k for k in stops if k in w._story} - {*got.play})
        # an unbroken piece of the story
        assert story == [k for k in w._story[:first] if k not in done
                         and k not in got.out]
    w.finish_all(got)
    assert not w._sent_away(w.finishing) and not w.problem()
    doc.discard()
    # some of them only come to it later, when the player is there
    no = [k for k in away & done if w.why_restart(k)]
    assert bool(no) == bool(away & done)
    for k in no:
        with pytest.raises(BadValue, match="log you out"):
            w.restart(k)
    # one at a time, also with those after it
    for k in [k for k in w._story if not w.why_restart(k)][:6]:
        w.restart(k, True)
        assert not away & w.restarting.keys() - {
            q for q in away if not w._is_away_again(q)}
        assert not w.problem()
        doc.discard()


@pytest.mark.skipif(not STOPPED, reason="set CDSE_TEST_STOPPED_SAVE to the "
                                        "folder of a save with the error")
def test_the_save_that_got_the_error(cat, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "app_data_dir", lambda: tmp_path / "cdse")
    monkeypatch.setattr(S, "game_running", lambda: False)
    folder = tmp_path / "saves" / "1" / "slot0"
    folder.mkdir(parents=True)
    for name in (S.SAVE, S.LOBBY):
        shutil.copyfile(Path(STOPPED) / name, folder / name)
    doc = S.open_save(S.Slot("Slot 0", folder), cat)
    assert doc.danger() == E.DANGER
    w, was = doc.journal.work, (folder / S.SAVE).read_bytes()
    flow_ = w.book.works.flow
    assert 1000009 in {flow_.rules[k].quest for k in w._sent_away(())}
    doc.set(S.MONEY, doc.money.name, doc.money.value + 1)
    with pytest.raises(S.SaveProblem, match="Backups"):
        S.save(doc)
    assert (folder / S.SAVE).read_bytes() == was


# ── the challenges ─────────────────────────────────────────────────────


def _with_tile(f: G.Flow, *, at_end: bool = True) -> G.Flow:
    """A challenge starts the scene when it ends, or when a step of it
    does."""
    a, b = Q.step(Q.WIN, 0), Q.step(Q.WIN, 1)
    f.goals_of[Q.WIN] = a, b
    f.steps[Q.WIN] = G.Leads(Q.GAMES, 0, (a, b), ends=G.Starts(
        (SLEEP,)) if at_end else G.Starts())
    f.steps[a] = G.Leads(Q.GAMES, Q.WIN)
    f.steps[b] = G.Leads(Q.GAMES, Q.WIN, ends=G.Starts(
        () if at_end else (SLEEP,)))
    return f


@pytest.mark.parametrize("at_end", [True, False])
def test_what_a_challenge_starts(at_end):
    f = _with_tile(flow(at=()), at_end=at_end)
    a, b = Q.step(Q.WIN, 0), Q.step(Q.WIN, 1)

    def away(steps=None, tiles=(Q.WIN,)) -> dict:
        return G.sent_away(f, {}, steps or {}, {}, (), tiles=tiles)
    assert away() == {SLEEP: Q.WIN} and not away(tiles=())
    # a step that is over ended before
    assert bool(away({a: 5, b: 5})) == at_end


def test_a_challenge_with_another_character(make, monkeypatch):  # noqa: F811
    """It isn't completed, neither alone nor with the others, and no save is
    written with it."""
    book = Q.book
    monkeypatch.setattr(Q, "book", lambda: Q.plain(book()))
    monkeypatch.setattr(Q, "works", lambda dlc=False: replace(
        _works(dlc), flow=_with_tile(flow(at=()))))
    doc = make()
    j, card = doc.journal, f"{N.END}{Q.WIN}"
    assert "change to another character" in j.why_not(card)
    assert not j.why_not(f"{N.END}{Q.RACE}")
    got = j.finish_sealed(Q.GAMES, more=True)
    assert got.ended == 3 and "another character" in got.other[0][1]
    doc._edits[card, N.ON] = 1              # as if it had been chosen
    with pytest.raises(S.SaveProblem, match="another character"):
        S.save(doc)
    # and one that has it already is told not to be loaded
    monkeypatch.setattr(E.QuestEdits, "problem", lambda _self: "")
    S.save(doc)
    again = S.open_save(doc.slot, Q.Catalog())
    assert again.danger() == E.DANGER
