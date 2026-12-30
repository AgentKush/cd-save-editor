"""The quests and the notifications in the Save Editor's Journal, on a
made-up save through its own widgets. Runs headless (offscreen); the engine
has its own tests.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from cdse.engine import dlc_gate
from cdse.engine import save_journal as N
from cdse.engine.quest_tables import Link
from cdse.gui.pages import quest_tree_view as V
from tests import journal_synthetic as Q
from tests import map_synthetic as P
from tests.test_journal_view import (  # noqa: F401 - fixtures
    _qapp,
    changes,
    click,
    make,
    wait,
    words,
)
from tests.test_save_quests import alert

pytestmark = pytest.mark.save_editor

#: the steps of quests that haven't started. The quests have their names
NEW = ("Storm the gate", "Break the gate", "Meet the guild", "Knock",
       "Catch a fish", "Cast the line", "Leave the hills",
       "Walk to the city")


def opened(make, tab="main", **how):  # noqa: F811
    p = make(tab=tab, **how)
    return p, p._journal.quests


def button(q, text: str) -> QPushButton:
    return next(b for b in q.findChildren(QPushButton)
                if text in (b.text(), b.accessibleName())
                and b.isVisibleTo(q))


def seen(w) -> str:
    """What is in sight now, without what waits to be deleted."""
    return "\n".join(x.text() for x in w.findChildren(QWidget)
                     if isinstance(x, (QLabel, QPushButton))
                     and x.isVisibleTo(w))


def on(q, key: int) -> QPoint:
    """Where the card of a quest is."""
    return q.tree.to_screen(q.tree.box(key).center()).toPoint()


def painted(q) -> str:
    return "\n".join(f"{n.title} {n.line} {n.above} {n.below} {n.picture}"
                     for n in q.tree.nodes.values())


def test_it_starts_at_the_quest_that_goes_on(make):  # noqa: F811
    p, q = opened(make, tab=None)
    assert p._journal._tab == "main" and q.isVisible()
    assert set(q.tree.nodes) == {Q.AMBUSH, Q.CAMP, Q.SIEGE}
    assert q.chosen == q.tree.chosen == Q.CAMP
    assert abs(q.tree.middle.x() - q.tree.places.at[Q.CAMP][0]) < 1
    n = q.tree.nodes[Q.CAMP]
    assert (n.title, n.state, n.tracked) == ("A New Camp", "now", True)
    # with "In progress" as well, the end of it was cut off
    assert n.line == "Ch 2  \u00b7  1 of 3 done"
    assert q.much.text() == "1 of 3 done"
    said = words(q.panel)
    assert "Chapter 2" in said and "Send a scout" in said
    assert "The game shows this now." in said
    assert "1 more step you haven't come to yet." in said
    # nothing offers more than this
    assert {b.text() for b in q._scroll.findChildren(QPushButton)
            if b.isVisibleTo(q)} == {
                "Track this", "Ambush", "The Traitor Falls", "Complete quest",
                "Reset quest"}


def test_a_quest_that_hasnt_started_has_only_its_name(make):  # noqa: F811
    p, q = opened(make)
    for tab in ("main", "faction"):
        p._journal.show_tab(tab)
        for region in list(q.chips.of) if tab == "faction" else [""]:
            if region:
                click(q.chips.of[region])
            for key in list(q.tree.nodes):
                q.tree.pick(key)
                said = words(q) + painted(q) + q.tree.accessibleName()
                assert not [w for w in NEW if w in said], key
                assert "Lone" not in q.photo.name
    p._journal.show_tab("main")
    p._journal._search.setText("traitor")
    wait(lambda: q.much.text().startswith("1 "))
    p._journal._search.setText("storm the gate")    # but not by its steps
    wait(lambda: not q.much.text().startswith("1 "))
    p._journal._search.setText("")
    q.tree.pick(Q.SIEGE)
    assert "The Traitor Falls" in painted(q)
    assert "Not started" in seen(q.panel)
    # the switch shows all of it
    click(p._journal._switch)
    p._journal.show_tab("main")
    q.tree.pick(Q.SIEGE)
    assert "The Traitor Falls" in painted(q)
    said = seen(q.panel)
    assert "Storm the gate" in said and "Not started" in said
    assert "Track this" not in said


def test_a_borrowed_text_spoils_nothing(make):  # noqa: F811
    """A quest without a text and a picture has those of a step, but not
    of one the player hasn't come to."""
    def far_first(cat) -> None:
        of = cat._journal_book.quests_dlc.quests
        camp = of[Q.CAMP]
        done, now, far = camp.steps
        of[Q.CAMP] = replace(camp, about="", picture="", steps=(
            replace(far, picture="far"), replace(now, picture="near"), done))
    p, q = opened(make, change=far_first)
    assert "How to Keep watch." in seen(q.panel)
    assert "Leave the hills" not in words(q) + painted(q)
    assert q.photo.name == q.tree.nodes[Q.CAMP].picture == "near"
    click(p._journal._switch)
    assert "How to Leave the hills." in seen(q.panel)
    assert q.photo.name == "far"


def test_all_steps_done(make):  # noqa: F811
    _p, q = opened(make, tab="faction", missions=Q.rows(
        _541=Q.ENDED, _5411=Q.ENDED))
    q.go(Q.FAVOR)
    n = q.tree.nodes[Q.FAVOR]
    assert (n.state, n.line) == ("done", "All steps done")
    assert "All steps done" in seen(q.panel)
    assert "In progress" not in seen(q.panel)
    assert q.much.text() == "1 of 3 done"


def test_after_the_latest_main_quest(make):  # noqa: F811
    def turned(cat) -> None:
        # the later one in the story has the lower key
        b = cat._journal_book
        of = b.quests_dlc.quests
        order = (Q.CAMP, Q.AMBUSH, *(k for k in of if k > Q.CAMP))
        b.quests_dlc = replace(
            b.quests_dlc, quests={k: of[k] for k in order},
            links=(*b.quests_dlc.links, Link(Q.CAMP, Q.FAVOR)))
    _p, q = opened(make, tab="faction", change=turned)
    assert q.tree.nodes[Q.FAVOR].above == "After: Ambush"


def test_another_save_starts_afresh(make):  # noqa: F811
    p, q = opened(make)
    j = p._journal
    click(j._switch)
    q.go(Q.REWARD)
    q.go(Q.SIEGE)
    click(button(q, "Current quest"))
    click(button(q, "Track this: Send a scout"))
    q.go(Q.SIEGE)
    # the same one after it was saved stays where it was
    click(p._save)
    wait(lambda: not p._tasks and j.loading is None)
    assert q.chosen == Q.SIEGE and j._switch.isChecked()
    j.show_tab("faction")
    j._search.setText("meet")
    p.close_save()
    wait(lambda: not p._tasks)
    click(p._slots.cards[0].open)
    wait(lambda: not p._tasks)
    click(p._kind_buttons["journal"])
    wait(lambda: j.loading is None and j._edits is not None)
    assert j._tab == "main" and not j._switch.isChecked()
    assert not j._search.text() and q.chosen == Q.CAMP
    j.show_tab("faction")
    assert q.chosen == Q.FAVOR


def test_following_a_line_and_taking_it_back(make):  # noqa: F811
    p, q = opened(make)
    click(button(q, "Track this: Send a scout"))
    assert changes(p) == ["Now tracked: Send a scout (A New Camp)"]
    said = words(q.panel)
    assert "when you have saved" in said and "Nobody has tried" in said
    click(button(q, "Take it back: Send a scout"))
    assert not changes(p)
    click(button(q, "Track this: Send a scout"))
    # the one of the save again
    click(button(q, "Track this: Stand guard"))
    assert not changes(p)


def test_the_list_of_changes_leads_to_it(make):  # noqa: F811
    p, q = opened(make, tab="faction")
    q.go(Q.FAVOR)
    click(button(q, "Track this: Bring the wheat"))
    assert q.tree.nodes[Q.FAVOR].tracked
    p._journal.show_tab("challenges")
    p._journal.go_to(f"{N.TRACK}{Q.WHEAT}")
    assert p._journal._tab == "faction" and q.chosen == Q.FAVOR
    p._journal.go_to(f"{N.TRACK}{Q.GUARD}")
    assert p._journal._tab == "main" and q.chosen == Q.CAMP


def test_links_lead_to_the_other_tab(make):  # noqa: F811
    p, q = opened(make)
    q.tree.pick(Q.AMBUSH)
    assert q.tree.nodes[Q.AMBUSH].below == "+ 1 faction quest"
    click(button(q, "A Favor"))
    assert p._journal._tab == "faction"
    assert p._journal._tabs["faction"].isChecked()
    assert q.chosen == Q.FAVOR and Q.FAVOR in q.tree.nodes
    assert q.chips.of["Hernand"].isChecked()
    assert q.tree.nodes[Q.FAVOR].above == "After: Ambush"
    said = words(q.panel)
    assert "Needs first" in said and "main quest, must be done" in said
    assert "needs one step of this" in said


def test_what_else_a_quest_needs(make):  # noqa: F811
    p, q = opened(make, tab="faction")
    click(p._journal._switch)
    q.go(Q.FISH)
    assert "couldn't trace" in words(q.panel)
    q.go(Q.REWARD)
    said = words(q.panel)
    assert "one step of it must be done" in said
    assert "for some steps" in said


def test_the_search_goes_from_hit_to_hit(make):  # noqa: F811
    p, q = opened(make, tab="faction")
    click(p._journal._switch)
    p._journal._search.setText("a")
    wait(lambda: "found" in q.much.text())
    first, n = q.chosen, len(q._hits)
    assert n > 1 and q.much.text() == \
        f"{q._hits.index(first) + 1} of {n} found"
    regions = [q._quests.book.quests[k].region for k in q._hits]
    assert regions == sorted(regions, key=list(q.chips.of).index)
    click(q.on)
    assert q.chosen != first and q.chosen in q._hits
    QTest.keyClick(p._journal._search, Qt.Key.Key_Return)
    click(q.back)
    click(q.back)
    assert q.chosen == first
    # by the name of a step too
    p._journal._search.setText("knock")
    wait(lambda: q.much.text() == "Nothing here has that name.")
    p._journal._search.setText("meet guild")
    wait(lambda: q.chosen == Q.REWARD)


def test_a_dlc_quest_only_with_the_dlc(make, monkeypatch):  # noqa: F811
    _p, q = opened(make, tab="faction")
    click(q.chips.of["Great Ocean"])
    assert q.tree.nodes[Q.VOYAGE].dlc
    monkeypatch.setattr(dlc_gate, "access", lambda *_a, **_k: P.SHUT_DLC)
    p, q = opened(make, tab="faction")
    click(p._journal._switch)
    assert list(q.chips.of) == ["Hernand"]
    assert Q.VOYAGE not in q._quests.book.quests


def test_it_says_that_the_dlc_is_locked(make, monkeypatch):  # noqa: F811
    p, _q = opened(make, tracked=Q.SAIL)
    assert not p._journal._locked.isVisible()
    monkeypatch.setattr(dlc_gate, "access", lambda *_a, **_k: P.SHUT_DLC)
    p, _q = opened(make, tracked=Q.SAIL)
    j = p._journal
    for tab in ("main", "faction", "challenges", "knowledge"):
        j.show_tab(tab)
        said = seen(j._locked)
        assert "The DLC is locked" in said and "Not here." in said
        assert ("You follow a goal of the DLC" in said) == (
            tab in ("main", "faction"))
        assert "Set sail" not in words(j)
    j.show_tab("alerts")
    assert not j._locked.isVisible()
    p, _q = opened(make)
    assert "You follow" not in seen(p._journal._locked)


def test_moving_the_tree(make):  # noqa: F811
    _p, q = opened(make)
    t = q.tree
    t.places = replace(t.places, height=4000.0)     # so that it can move
    t.go(Q.CAMP, glide=False)
    was, at = QPointF(t.middle), QPoint(30, 30)
    QTest.mousePress(t, Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseMove(t, at - QPoint(0, 40))
    QTest.mouseMove(t, at - QPoint(0, 60))
    assert abs(t.middle.y() - was.y() - 60 / t.zoom) < 1
    QTest.mouseRelease(t, Qt.MouseButton.LeftButton,
                       pos=at - QPoint(0, 60))
    t.stop()
    assert q.chosen == Q.CAMP               # a drag chooses nothing
    # the point under the pointer stays there
    spot = QPointF(on(q, Q.CAMP))
    tree = t.to_tree(spot)
    t.zoom_by(1.2, spot)
    assert (t.to_tree(spot) - tree).manhattanLength() < .01
    t.zoom_by(1000)
    assert t.zoom == 1.6
    t.zoom_by(0)
    assert t.zoom > 0
    click(q.home)
    wait(lambda: abs(t.middle.y() - t.places.at[Q.CAMP][1]) < 1
         and t.zoom > .8)


def test_clicks_and_keys_choose(make):  # noqa: F811
    _p, q = opened(make)
    QTest.mouseClick(q.tree, Qt.MouseButton.LeftButton, pos=on(q, Q.CAMP))
    QTest.keyClick(q.tree, Qt.Key.Key_Up)
    assert q.chosen == Q.AMBUSH
    assert q.tree.accessibleName().startswith("Quests, Ambush")
    QTest.keyClick(q.tree, Qt.Key.Key_Down)
    QTest.keyClick(q.tree, Qt.Key.Key_Down)
    assert q.chosen == Q.SIEGE
    assert q.tree.accessibleName().startswith("Quests, The Traitor Falls")
    for zoom in (1.0, .4, .1):
        q.tree.zoom = zoom
        assert not q.tree.grab().isNull()


def test_all_quests_have_a_picture(make):  # noqa: F811
    """Also one that hasn't started, but not its text."""
    def change(cat) -> None:
        of = cat._journal_book.quests_dlc.quests
        of[Q.SIEGE] = replace(of[Q.SIEGE], picture="siege")
    _p, q = opened(make, change=change)
    assert not q.is_open(Q.SIEGE)
    assert q.tree.nodes[Q.SIEGE].picture == "siege"
    q.tree.pick(Q.SIEGE)
    assert q.photo.name == "siege"


def test_zooming_moves_no_text(make):  # noqa: F811
    """A text is laid out once, and is at the same place at every zoom."""
    _p, q = opened(make)
    t = q.tree
    node = V.Node(1, "Where the Starlight Converges on the Mountain",
                  "Not started")
    fine = 4

    def sums(ratio: float) -> list[list[int]]:
        """How bright each column and row is, of the title's two lines and
        of the small one, in quarters of a pixel."""
        im = V._sheet(V._W, V._H, ratio)
        p = QPainter(im)
        p.setFont(t.font())
        t._card(p, node, V._WHOLE)
        p.end()
        im.setDevicePixelRatio(1)
        # a sheet has whole pixels: only the card
        out = QImage(V._W * fine, V._H * fine, QImage.Format.Format_Grayscale8)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(out.rect()), im,
                    QRectF(0, 0, V._W * ratio, V._H * ratio))
        p.end()
        wide, data = out.bytesPerLine(), bytes(out.constBits())
        found = []
        for top, end in ((8, 30), (30, 53), (57, 78)):
            rows = [data[y * wide + 8 * fine:y * wide + (V._W - 8) * fine]
                    for y in range(top * fine, end * fine)]
            found += [list(map(sum, rows)), list(map(sum, zip(*rows)))]
        return found

    def moved(a: list[int], b: list[int]) -> float:
        """By how much ``b`` has to go to lie on ``a`` best."""
        most = 5 * fine

        def off(by: int) -> int:
            return sum((a[i] - b[i + by]) ** 2
                       for i in range(most, len(a) - most))
        return min(range(-most, most + 1), key=off) / fine
    big = sums(2)
    laid = V._laid.cache_info().misses
    for ratio in (.8, .93, 1.07, 1.31, 1.6):
        by = [moved(a, b) for a, b in zip(big, sums(ratio))]
        # not a whole pixel: the rest is how the letters' edges are painted
        assert max(map(abs, by)) < 1, (ratio, by)
    assert V._laid.cache_info().misses == laid


def test_a_title_stays_when_its_picture_comes(make, monkeypatch):  # noqa: F811
    _p, q = opened(make)
    t = q.tree
    node = V.Node(1, "The Sleeping Heart", "Not started", picture="heart")
    at = []
    monkeypatch.setattr(V, "_write", lambda p, box, *_how: at.append(
        QRectF(box)) or True)
    im = QImage(60, 40, QImage.Format.Format_RGB32)
    im.fill(Qt.GlobalColor.darkGreen)
    for picture in (None, im):
        monkeypatch.setattr(t.art, "get", lambda _n, it=picture: it)
        sheet = V._sheet(V._W, V._H, 1)
        p = QPainter(sheet)
        t._card(p, node, V._WHOLE)
        p.end()
    assert len(at) == 4 and at[:2] == at[2:]


def test_the_cards_come_back_after_the_whole_tree(make):  # noqa: F811
    """No card stays a mere colour when the tree is zoomed in again, not
    even while it is still moving."""
    _p, q = opened(make)
    t = q.tree
    at = t.places.at[Q.CAMP]
    t._go(QPointF(*at), .1, False)
    wait(lambda: not t._rest.isActive())
    t.grab()
    assert (Q.CAMP, V._TINY) in t._made
    t._go(QPointF(*at), 1.0, False)
    assert t._rest.isActive()
    drawn = []
    paint = t._paint_look
    t._paint_look = lambda p, key, look, box: (
        drawn.append(look), paint(p, key, look, box))
    t.grab()
    assert set(drawn) == {V._WHOLE}


def test_what_the_lines_mean(make):  # noqa: F811
    """A box in the corner says it. It can be folded, stays so, and lies on
    nothing else; a click on it isn't one on the card below."""
    _p, q = opened(make)
    t, key = q.tree, q.key
    assert key.isVisibleTo(q) and key.is_shown
    for text in ("The whole quest waits", "Only some steps wait",
                 "is done", "isn't done yet", "you have chosen"):
        assert text in seen(key)
    assert t.rect().contains(key.geometry())
    assert key.geometry().left() > V.MAP_ROOM
    for x in key.findChildren(QLabel):      # nothing is cut off
        assert x.height() >= x.heightForWidth(x.width())
    t._go(t.to_tree(QPointF(t.rect().center())), 1.0, False)
    was = q.chosen
    other = next(k for k in t.nodes if k != was)
    t.middle = QPointF(*t.places.at[other]) - (
        QPointF(key.geometry().center()) - QPointF(t.rect().center()))
    QTest.mouseClick(key, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
    QTest.mouseClick(key._rows, Qt.MouseButton.LeftButton)
    assert q.chosen == was
    high = key.height()
    click(key.fold)
    assert not key.is_shown and key.height() < high
    assert "Only some" not in seen(key)
    assert t.rect().contains(key.geometry())
    assert not type(key)(t, q._label, q._button).is_shown
    click(key.fold)
    assert key.is_shown and key.height() == high
    assert type(key)(t, q._label, q._button).is_shown
    # it follows the corner, and goes where there is no room
    t.resize(900, 500)
    assert key.geometry().right() == 900 - 13
    t.resize(300, 100)
    assert key.isHidden()


def test_the_notifications_are_only_shown(make):  # noqa: F811
    p, _q = opened(make, tab="alerts", alerts=[
        alert(0, 5000, _knowledgeKey=Q.CAT, _level=1),
        alert(11, 6000, _varyValue=5),
        *(alert(8, 7000 + i, _missionKey=Q.SCOUT) for i in range(100))])
    a = p._journal.alerts
    assert a.isVisible() and p._journal._switch.isVisibleTo(p)
    assert a.much.text() == "102 notifications"
    assert words(a).count("Trust went up") == 0
    click(a.more)
    assert "Trust went up" in words(a) and not a.more.isVisibleTo(a)
    click(a.chips.of["Knowledge"])
    assert a.much.text() == "1 notification" and "Lynx" in words(a)
    click(a.chips.of["All"])
    p._journal._search.setText("trust")
    wait(lambda: a.much.text() == "1 notification")
    assert not changes(p)


def test_no_notifications(make):  # noqa: F811
    p, _q = opened(make, tab="alerts")
    assert p._journal.alerts.much.text() == "0 notifications"
    p._journal.alerts.show_alerts(None, "")
    assert "doesn't know" in p._journal.alerts.much.text()


def test_without_the_quests_the_rest_works(make):  # noqa: F811
    def drop(cat) -> None:
        cat._journal_book.quests_base = cat._journal_book.quests_dlc = None
    p, _q = opened(make, tab=None, change=drop)
    j = p._journal
    assert j._tab == "challenges"
    assert not j._tabs["main"].isEnabled()
    assert not j._tabs["faction"].isEnabled()
