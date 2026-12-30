"""Where the cards of a family tree of quests go, and the lines between them.

Qt-free and pure: :func:`arrange` takes keys and links, and gives back places.
A quest can come after several others, so this isn't a tree but a graph
without circles, drawn in rows (Sugiyama's way):

1. links that a longer way round already shows are left out,
2. every quest goes in the row below the last quest it needs,
3. each row is ordered so that few lines cross,
4. each card moves as close to its neighbours as the order allows.

Groups without a line between them stand next to each other, and quests
without any line come last, in a plain grid.

:func:`route` then draws the links the way a flow chart does, with upright and
level lines only. Quests that open the same ones share a line (:class:`Net`),
so each card has one line coming in, and not one for each quest it needs.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import combinations, pairwise, permutations

from cdse.engine.quest_tables import PLACE, Link

__all__ = ["Net", "Places", "Port", "Wire", "arrange", "drawn", "route"]

#: a bend of a line that passes a row: ``(before, row)``
_Bend = tuple[int, int]
_Node = int | _Bend


@dataclass(frozen=True, slots=True)
class Wire:
    link: Link
    #: from the earlier quest's middle to the later one's, a point a row
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class Port:
    """Where a line leaves a card, or comes to one."""

    x: float
    y: float
    #: the quest, or 0 where a line only passes a row
    quest: int
    #: the links that go through here
    links: frozenset[Link]


@dataclass(frozen=True, slots=True)
class Net:
    """One line between two rows: all of ``tops`` lead to all of
    ``bottoms``."""

    tops: tuple[Port, ...]
    bottoms: tuple[Port, ...]
    #: how high its level part is
    level: float
    #: what it leads to waits as a whole, not only some of its steps
    whole: bool


@dataclass
class Places:
    #: quest -> the middle of its card
    at: dict[int, tuple[float, float]] = field(default_factory=dict)
    wires: list[Wire] = field(default_factory=list)
    width: float = 0
    height: float = 0
    #: where the quests without a line begin, or None
    loose: float | None = None


def drawn(links: Iterable[Link]) -> list[Link]:
    """The links worth a line. One that starts a whole quest only goes when
    a longer way round ends in such a link too: otherwise the picture would
    say less than is true."""
    links = [k for k in links if not (k.how == PLACE and k.part)]
    out: dict[int, list[Link]] = defaultdict(list)
    into: dict[int, list[Link]] = defaultdict(list)
    for k in links:
        out[k.before].append(k)
        into[k.after].append(k)
    below: dict[int, set[int]] = {}

    def under(key: int) -> set[int]:
        if key not in below:
            below[key] = set()          # stops a circle, which there isn't
            below[key] = {x for k in out[key]
                          for x in (k.after, *under(k.after))}
        return below[key]
    return [k for k in links if not any(
        other.before != k.before and other.before in under(k.before)
        and (other.whole or not k.whole) for other in into[k.after])]


def _rows(keys: Sequence[int], links: Sequence[Link]) -> dict[int, int]:
    """Each quest below all it needs; a first one just above what follows."""
    into, out = defaultdict(list), defaultdict(list)
    for k in links:
        into[k.after].append(k.before)
        out[k.before].append(k.after)
    row: dict[int, int] = {}

    def of(key: int) -> int:
        if key not in row:
            row[key] = 0
            row[key] = max((of(a) + 1 for a in into[key]), default=0)
        return row[key]
    for key in keys:
        of(key)
    for key in keys:
        if not into[key] and out[key]:
            row[key] = max(0, min(row[c] for c in out[key]) - 1)
    return row


def _closest(want: Sequence[float], weight: Sequence[float],
             gaps: Sequence[float]) -> list[float]:
    """The places nearest to the wanted ones that keep the order and the
    gaps."""
    offsets = [0.0]
    for g in gaps:
        offsets.append(offsets[-1] + g)
    blocks: list[list[float]] = []
    for w, t, o in zip(want, weight, offsets):
        blocks.append([(w - o) * t, t, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] \
                > blocks[-1][0] / blocks[-1][1]:
            last = blocks.pop()
            blocks[-1] = [a + b for a, b in zip(blocks[-1], last)]
    flat = [s / t for s, t, n in blocks for _ in range(int(n))]
    return [x + o for x, o in zip(flat, offsets)]


class _Drawing:
    """One group of quests that hang together."""

    def __init__(self, keys: Sequence[int], links: Sequence[Link],
                 card: float, bend: float):
        self.card, self.bend, self.links = card, bend, links
        self.row = _rows(keys, links)
        self.rows: list[list[_Node]] = [
            [] for _ in range(max(self.row.values()) + 1)]
        for key in keys:
            self.rows[self.row[key]].append(key)
        self.up: dict[_Node, list[_Node]] = defaultdict(list)
        self.down: dict[_Node, list[_Node]] = defaultdict(list)
        after = defaultdict(list)
        for k in links:
            after[k.before].append(k.after)
        for a in keys:                  # long lines of one quest share a stem
            stem: _Node = a
            last = max((self.row[c] for c in after[a]), default=0)
            for r in range(self.row[a] + 1, last + 1):
                here = [c for c in after[a] if self.row[c] == r]
                if r < last:
                    here.append((a, r))
                    self.rows[r].append((a, r))
                for c in here:
                    self.up[c].append(stem)
                    self.down[stem].append(c)
                stem = (a, r)
        self._order()
        self.x: dict[_Node, float] = {}
        self._spread()
        self._straighten()
        low = min(self.x[n] - self._wide(n) / 2 for n in self.x)
        self.x = {n: x - low for n, x in self.x.items()}
        self.width = max(x + self._wide(n) / 2 for n, x in self.x.items())

    def _wide(self, n: _Node) -> float:
        return self.bend if isinstance(n, tuple) else self.card

    def _crossings(self) -> int:
        n = 0
        for above, row in pairwise(self.rows):
            at = {x: i for i, x in enumerate(above)}
            ends = sorted((at[u], i) for i, x in enumerate(row)
                          for u in self.up[x])
            n += sum(ends[k][1] > e[1] and ends[k][0] < e[0]
                     for i, e in enumerate(ends) for k in range(i))
        return n

    def _order(self) -> None:
        best = self._crossings(), [r[:] for r in self.rows]
        for turn in range(16):
            if not best[0]:
                break
            step = 1 if turn % 2 == 0 else -1
            near = self.up if step == 1 else self.down
            count = len(self.rows)
            for r in range(1, count) if step == 1 \
                    else range(count - 2, -1, -1):
                other = {n: i for i, n in enumerate(self.rows[r - step])}
                row = self.rows[r]
                now = {n: i for i, n in enumerate(row)}

                def score(n: _Node, near=near, other=other,
                          now=now) -> tuple[float, int]:
                    at = [other[x] for x in near[n]]
                    return (sum(at) / len(at) if at else
                            now[n] * len(other) / len(now)), now[n]
                row.sort(key=score)
            got = self._crossings()
            if got < best[0]:
                best = got, [r[:] for r in self.rows]
        self.rows = best[1]
        for _ in range(12 if best[0] else 0):
            if not self._swap():
                break

    def _swap(self) -> bool:
        """Swap neighbours where that saves a crossing."""
        better = False
        for r, row in enumerate(self.rows):
            above = {n: i for i, n in enumerate(self.rows[r - 1])} \
                if r else {}
            under = {n: i for i, n in enumerate(self.rows[r + 1])} \
                if r + 1 < len(self.rows) else {}

            def cost(a: _Node, b: _Node, above=above, under=under) -> int:
                return sum(above[x] > above[y] for x in self.up[a]
                           for y in self.up[b]) \
                    + sum(under[x] > under[y] for x in self.down[a]
                          for y in self.down[b])
            for i in range(len(row) - 1):
                if cost(row[i], row[i + 1]) > cost(row[i + 1], row[i]):
                    row[i], row[i + 1] = row[i + 1], row[i]
                    better = True
        return better

    def _spread(self) -> None:
        for row in self.rows:
            x = 0.0
            for n in row:
                self.x[n] = x + self._wide(n) / 2
                x += self._wide(n)
        for turn in range(40):
            down = turn % 2 == 0
            for row in self.rows if down else self.rows[::-1]:
                want, weight = [], []
                for n in row:
                    both = self.up[n] + self.down[n]
                    near = both if turn >= 30 else (
                        self.up[n] if down else self.down[n]) or both
                    want.append(sum(self.x[k] for k in near) / len(near)
                                if near else self.x[n])
                    weight.append((6 if isinstance(n, tuple) else 1)
                                  * max(.2, len(near)))
                for n, x in zip(row, _closest(want, weight, [
                        (self._wide(a) + self._wide(b)) / 2
                        for a, b in pairwise(row)])):
                    self.x[n] = x

    def _straighten(self) -> None:
        """A run of quests that only follow each other moves as one."""
        head: dict[_Node, _Node] = {}
        left: dict[_Node, _Node] = {}
        right: dict[_Node, _Node] = {}
        for row in self.rows:
            for n in row:
                up = self.up[n]
                head[n] = head[up[0]] if len(up) == 1 \
                    and len(self.down[up[0]]) == 1 else n
            for a, b in pairwise(row):
                right[a], left[b] = b, a
        runs: dict[_Node, list[_Node]] = defaultdict(list)
        for n in self.x:
            runs[head[n]].append(n)
        order = list(runs.items())
        x = self.x
        for turn in range(120):
            for h, run in order if turn % 2 else order[::-1]:
                ends = [x[k] for n in run for k in self.up[n] + self.down[n]
                        if head[k] != h]
                want = sum(ends) / len(ends) if ends else x[run[0]]
                low = max((x[left[n]] + (self._wide(left[n])
                                         + self._wide(n)) / 2
                           for n in run if n in left), default=-1e9)
                high = min((x[right[n]] - (self._wide(right[n])
                                           + self._wide(n)) / 2
                            for n in run if n in right), default=1e9)
                if low <= high + 1e-6:
                    for n in run:
                        x[n] = min(max(want, low), high)

    def way(self, link: Link) -> list[_Node]:
        first, last = self.row[link.before], self.row[link.after]
        return [link.before, *((link.before, r)
                               for r in range(first + 1, last)), link.after]


def _groups(keys: Sequence[int], links: Sequence[Link]
            ) -> list[list[int]]:
    """The quests that hang together, in the order of ``keys``."""
    near = defaultdict(list)
    for k in links:
        near[k.before].append(k.after)
        near[k.after].append(k.before)
    seen: set[int] = set()
    out = []
    for key in keys:
        if key in seen:
            continue
        found = [key]
        seen.add(key)
        for n in found:
            for x in near[n]:
                if x not in seen:
                    seen.add(x)
                    found.append(x)
        rank = set(found)
        out.append([k for k in keys if k in rank])
    return out


def arrange(keys: Iterable[int], links: Iterable[Link], *,
            card: float, row: float, bend: float = 28,
            gap: float = 60, columns: int = 6) -> Places:
    """Places for these quests. ``card`` and ``row`` are how much room a card
    takes with the space around it, ``columns`` how many quests without a
    line go next to each other."""
    keys = list(dict.fromkeys(keys))
    have = set(keys)
    links = drawn(k for k in links if {k.before, k.after} <= have)
    out = Places()
    x = y = tall = 0.0
    room = max(columns * card, 1)
    groups = _groups(keys, links)
    lone = [g[0] for g in groups if len(g) == 1]
    for g in sorted((g for g in groups if len(g) > 1),
                    key=len, reverse=True):
        mine = set(g)
        d = _Drawing(g, [k for k in links if k.before in mine], card, bend)
        if x and x + d.width > room:
            x, y, tall = 0.0, y + tall + gap, 0.0
        room = max(room, d.width)

        def spot(n: _Node, x=x, y=y, d=d) -> tuple[float, float]:
            r = n[1] if isinstance(n, tuple) else d.row[n]
            return x + d.x[n], y + (r + .5) * row
        out.at.update((n, spot(n)) for n in g)
        out.wires += [Wire(k, tuple(map(spot, d.way(k)))) for k in d.links]
        tall = max(tall, len(d.rows) * row)
        x += d.width + gap
        out.width = max(out.width, x - gap)
    y += tall
    if lone:
        if y:
            y += gap
        out.loose = y
        for i, key in enumerate(lone):
            out.at[key] = ((i % columns + .5) * card,
                           y + (i // columns + .5) * row)
        y += -(-len(lone) // columns) * row
        out.width = max(out.width, min(len(lone), columns) * card)
    out.height = y
    return out


# ── the lines ──────────────────────────────────────────────────────────

#: between lines that leave one card, or pass a row next to each other
_APART = 14
#: a line this little aside goes straight down instead
_NEARLY = 26
#: room above and below the level parts, the lower one with the arrow
_OVER, _UNDER = 12, 24


@dataclass
class _Net:
    ups: tuple[_Node, ...]
    #: what it leads to: a card, or one of the lines that pass a row
    downs: list[tuple[_Node, int]]
    whole: bool
    links: dict[_Node, set[Link]]
    tops: dict[_Node, float] = field(default_factory=dict)
    feet: list[float] = field(default_factory=list)

    @property
    def straight(self) -> bool:
        return len({round(x, 3) for x in (*self.tops.values(), *self.feet)
                    }) == 1

    def span(self) -> tuple[float, float]:
        every = *self.tops.values(), *self.feet
        return min(every), max(every)


def _worse(a: _Net, b: _Net) -> int:
    """What it costs when the level part of ``a`` is above that of ``b``:
    how often they cross, and much more where they would lie on each
    other."""
    (al, ar), (bl, br) = a.span(), b.span()
    return sum(bl < x < br for x in a.feet) \
        + sum(al < x < ar for x in b.tops.values()) \
        + 50 * sum(abs(x - y) < 5 for x in a.feet for y in b.tops.values())


def _levels(nets: list[_Net]) -> list[int]:
    """In which of the rows of level parts each of these goes."""
    def cost(order: Sequence[int]) -> int:
        return sum(_worse(nets[a], nets[b]) for i, a in enumerate(order)
                   for b in order[i + 1:])
    order = sorted(range(len(nets)), key=lambda i: nets[i].span())
    if len(nets) < 6:
        order = list(min(permutations(order), key=cost))
    else:
        better = True
        while better:
            better = False
            for i in range(len(order) - 1):
                a, b = order[i], order[i + 1]
                if _worse(nets[b], nets[a]) < _worse(nets[a], nets[b]):
                    order[i], order[i + 1], better = b, a, True
    level: dict[int, int] = {}
    for i in order:
        low, high = nets[i].span()
        level[i] = 1 + max((level[k] for k in level
                            if nets[k].span()[0] < high + _APART
                            and nets[k].span()[1] > low - _APART), default=-1)
    return [level[i] for i in range(len(nets))]


def _channel(up_of: dict[_Node, dict[_Node, set[Link]]],
             strands: dict[_Node, list[_Net]]) -> list[_Net]:
    """The lines between two rows. ``up_of`` says what leads to each node
    of the lower one, and ``strands`` which lines leave it."""
    nets: dict[tuple, _Net] = {}
    for n, ups in up_of.items():
        if isinstance(n, tuple):        # a line of its own for each below
            parts = [(i, k.whole, {ups_: k.links[n] & links
                                   for ups_, links in ups.items()})
                     for i, k in enumerate(strands[n])]
        else:
            parts = [(0, whole, {u: here for u, links in ups.items() if (
                here := {k for k in links if k.whole == whole})})
                for whole in (True, False)]
        for i, whole, by in parts:
            if not by:
                continue
            key = frozenset(by), whole
            net = nets.setdefault(key, _Net(
                tuple(by), [], whole, defaultdict(set)))
            net.downs.append((n, i))
            for u, links in by.items():
                net.links[u] |= links
                net.links[n] |= links
    return list(nets.values())


def _ends(nets: list[_Net], spot: dict[_Node, tuple[float, float]],
          strands: dict[_Node, list[_Net]], width: float
          ) -> dict[_Node, list[_Net]]:
    """Give the lines between two rows their places at the cards, so that
    they cross as little as they can. Returns which leave each node of the
    upper row, from the left."""
    leaves: dict[_Node, list[_Net]] = defaultdict(list)
    comes: dict[_Node, list[_Net]] = defaultdict(list)
    for net in nets:
        for u in net.ups:
            leaves[u].append(net)
        for n, _i in net.downs:
            if n not in comes or comes[n][-1] is not net:
                comes[n].append(net)

    def place(n: _Node, i: int, count: int) -> float:
        apart = min(_APART, (width - 40) / max(1, count - 1)) \
            if not isinstance(n, tuple) else _APART * .6
        return spot[n][0] + (i - (count - 1) / 2) * apart

    def settle() -> None:
        """Where each line leaves and comes to a card, side by side in
        the order they have there."""
        for u, mine in leaves.items():
            for i, net in enumerate(mine):
                net.tops[u] = place(u, i, len(mine))
        for net in nets:
            net.feet = [place(n, i, len(strands[n]))
                        if isinstance(n, tuple)
                        else place(n, comes[n].index(net), len(comes[n]))
                        for n, i in net.downs]
            if len(net.ups) == len(net.downs) == 1 \
                    and isinstance(net.downs[0][0], tuple):
                [u], [foot] = net.ups, net.feet
                if not isinstance(u, tuple) and len(leaves[u]) == 1 \
                        and abs(foot - net.tops[u]) <= _NEARLY:
                    net.tops[u] = foot
        # all that come to a card move aside a little when one of them
        # then goes straight down, or there would be a kink
        for n, mine in comes.items():
            if isinstance(n, tuple):
                continue
            feet = [(net, [d for d, _i in net.downs].index(n))
                    for net in mine]
            aside = [x - net.feet[i] for net, i in feet
                     for x in net.tops.values()
                     if abs(x - net.feet[i]) <= (
                         _NEARLY if len(net.ups) == len(net.downs) == 1
                         else _APART)]
            if aside:
                by = min(aside, key=abs)
                for net, i in feet:
                    net.feet[i] += by

    def cost() -> tuple[int, float]:
        """How often they have to cross, and how far they go."""
        settle()
        return sum(min(_worse(a, b), _worse(b, a))
                   for a, b in combinations(nets, 2)), sum(
            high - low for low, high in (net.span() for net in nets))
    for mine in leaves.values():
        mine.sort(key=lambda net: sum(
            spot[n][0] for n, _i in net.downs) / len(net.downs))
    for n, mine in comes.items():
        if not isinstance(n, tuple):
            mine.sort(key=lambda net: sum(
                spot[u][0] for u in net.ups) / len(net.ups))
    best, better = cost(), True
    while better and best[0]:
        better = False
        for mine in (*leaves.values(), *(
                m for n, m in comes.items() if not isinstance(n, tuple))):
            for i in range(len(mine) - 1):
                mine[i], mine[i + 1] = mine[i + 1], mine[i]
                if (now := cost()) < best:
                    best, better = now, True
                else:
                    mine[i], mine[i + 1] = mine[i + 1], mine[i]
    settle()
    return leaves


def route(places: Places, height: float, width: float) -> list[Net]:
    """The lines of these places, for cards of that size."""
    spot: dict[_Node, tuple[float, float]] = dict(places.at)
    #: by how high the lower row is: what leads to each node there
    rows: dict[float, dict[_Node, dict[_Node, set[Link]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(set)))
    for w in places.wires:
        way: list[_Node] = [w.link.before, *(
            (w.link.before, i) for i in range(1, len(w.points) - 1)),
            w.link.after]
        for n, at in zip(way, w.points):
            spot[n] = at
        for a, b in pairwise(way):
            rows[spot[b][1]][b][a].add(w.link)
    out: list[Net] = []
    strands: dict[_Node, list[_Net]] = defaultdict(list)
    for low in sorted(rows, reverse=True):      # from below: see _channel
        nets = _channel(rows[low], strands)
        strands.update(_ends(nets, spot, strands, width))
        top = max(spot[u][1] for net in nets for u in net.ups) + height / 2
        end = low - height / 2
        bent = [net for net in nets if not net.straight]
        at = _levels(bent)
        count = max(at, default=0) + 1
        room = end - _UNDER - (top + _OVER)
        step = min(12.0, room / max(1, count - 1))
        first = top + _OVER + (room - step * (count - 1)) / 2
        level = {id(net): first + step * k for net, k in zip(bent, at)}
        for net in nets:
            out.append(Net(
                tuple(Port(x, spot[u][1] + height / 2,
                           u if not isinstance(u, tuple) else 0,
                           frozenset(net.links[u]))
                      for u, x in net.tops.items()),
                tuple(Port(x, low + height / 2 if isinstance(n, tuple)
                           else end, 0 if isinstance(n, tuple) else n,
                           frozenset(k for k in net.links[n]))
                      for (n, _i), x in zip(net.downs, net.feet)),
                level.get(id(net), (top + end) / 2), net.whole))
    return out
