"""Drawing of a lens selection: nodes and edges, a layered layout and the SVG rendering.

Entities are ellipses, activities rectangles and agents pentagons; the flow goes from top to bottom. The same
positioned graph is returned to interactive clients and written as SVG, so both show the same picture.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape

from .lineage import Selection
from .provdoc import RELATIONS, activity_id

CHAR, GAP, SUBROW, RANK_GAP, SPAN = 6.7, 22.0, 44.0, 46.0, 700.0
COLLAPSE_OVER = 12            # entities with the same neighbours, beyond this count, are drawn as one stack
MAX_NODES = 220               # beyond this the drawing is refused; the document can still be exported
COLOURS = {"entity": "#fff0a0", "activity": "#ccd8ff", "agent": "#ffd49a", "border": "#55626c", "text": "#11181d",
           "used": "#b3261e", "gen": "#2e7d32", "der": "#55626c", "assoc": "#b86200"}


@dataclass
class Node:
    id: str
    kind: str                                   # entity | activity | agent
    label: list[str]
    ref: dict[str, Any] = field(default_factory=dict)
    stacked: bool = False
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0


@dataclass
class Edge:
    source: str
    target: str
    rel: str                                    # used | gen | der | assoc
    suffix: str = ""
    path: str = ""
    label: str | None = None
    lx: float | None = None
    ly: float | None = None


@dataclass
class Graph:
    nodes: list[Node]
    edges: list[Edge]
    width: float = 0.0
    height: float = 0.0
    notes: list[str] = field(default_factory=list)


class TooLarge(Exception):
    pass


def split_name(name: str) -> list[str]:
    """Break long file names in two lines at a meaningful underscore."""
    cut = name.find("_Inner")
    if cut > 0:
        return [name[:cut], name[cut:]]
    if len(name) > 24:
        cut = name.rfind("_", 0, math.ceil(len(name) * 0.6))
        if cut > 4:
            return [name[:cut], name[cut:]]
    return [name]


def _duration(ms: float) -> str:
    if ms < 1000:
        return f"{ms:.0f} ms"
    return f"{ms / 1000:.2f} s".replace(".", ",") if ms < 60_000 else f"{ms / 60_000:.1f} min".replace(".", ",")


def _file_ref(sel: Selection, file_id: int) -> dict[str, Any]:
    f = sel.data.files[file_id]
    producer = sel.data.producer.get(file_id)
    return {"type": "file", "file_id": f.file_id, "name": f.name, "display_name": f.display, "path": f.path,
            "size": f.size, "sha256": f.sha256, "produced_by": producer,
            "consumed_by": len(sel.data.consumers.get(file_id, []))}


def _agent(sel: Selection, profile: str) -> Node:
    data = sel.data
    label = [data.provider_name] + ([f"{data.memory_mb} MB"] if profile == "detailed" else [])
    return Node("ag", "agent", label, {"type": "agent", "provider_tag": data.provider_tag, "conf_id": data.conf_id,
                                       "provider_name": data.provider_name, "memory_mb": data.memory_mb,
                                       "timeout": data.timeout})


def build(sel: Selection, profile: str = "summary") -> Graph:
    """Nodes and edges of a selection (not yet positioned)."""
    graph = _summary(sel, profile) if sel.lens == "execution" else _files(sel, profile)
    if len(graph.nodes) > MAX_NODES:
        raise TooLarge(f"{len(graph.nodes)} nodes")
    graph.notes = list(sel.notes) + graph.notes
    return graph


def _files(sel: Selection, profile: str) -> Graph:
    data = sel.data
    nodes: dict[str, Node] = {}
    edges: dict[tuple[str, str, str], Edge] = {}

    def link(source: str, target: str, rel: str, suffix: str = "") -> None:
        edges.setdefault((source, target, rel), Edge(source, target, rel, suffix))

    for file_id in sel.files:
        nodes[f"e{file_id}"] = Node(f"e{file_id}", "entity", split_name(data.files[file_id].display),
                                    _file_ref(sel, file_id))
    agent = _agent(sel, profile)
    members: dict[str, list[int]] = {}
    for se_id in sel.activations:
        node = data.activations[se_id]
        key = f"a{node.activity_id}" if profile == "summary" else f"s{se_id}"
        members.setdefault(key, []).append(se_id)
        if key not in nodes:
            label = [node.activity] if profile == "summary" else [node.activity,
                                                                 f"{node.short_id} · {_duration(node.duration_ms)}"]
            nodes[key] = Node(key, "activity", label, {"type": "activation", "se_id": se_id, "activity": node.activity,
                                                       "prov_id": activity_id(sel, se_id, profile)})
            link(key, "ag", "assoc")
        for file_id in sel.on_path(se_id, "consumed"):
            link(key, f"e{file_id}", "used")
        for file_id in sel.on_path(se_id, "produced"):
            link(f"e{file_id}", key, "gen")
            for source in sel.on_path(se_id, "consumed"):
                link(f"e{file_id}", f"e{source}", "der")
        others = sel.off_path(se_id) if profile == "detailed" else []
        if others:
            stack = f"o{se_id}"
            nodes[stack] = Node(stack, "entity", [f"+ {len(others)} files", "of other inputs"],
                                {"type": "files", "count": len(others),
                                 "names": [data.files[f].display for f in others[:40]]}, stacked=True)
            link(key, stack, "used", f" × {len(others)}")
    if profile == "summary":
        for key, se_ids in members.items():
            if len(se_ids) > 1:
                nodes[key].label.append(f"{len(se_ids)} activations")
                nodes[key].ref = {"type": "activity", "activity": nodes[key].ref["activity"], "se_ids": se_ids,
                                  "prov_id": nodes[key].ref["prov_id"]}
    graph = Graph(list(nodes.values()) + [agent], list(edges.values()))
    _collapse(graph)
    return graph


def _collapse(graph: Graph) -> None:
    """Replace large sets of entities that have exactly the same neighbours by one stacked node."""
    neighbours: dict[str, set[tuple[str, str, str]]] = {}
    for e in graph.edges:
        if e.rel == "der":
            continue
        neighbours.setdefault(e.source, set()).add(("out", e.rel, e.target))
        neighbours.setdefault(e.target, set()).add(("in", e.rel, e.source))
    groups: dict[frozenset, list[Node]] = {}
    for n in graph.nodes:
        if n.kind == "entity" and not n.stacked:
            groups.setdefault(frozenset(neighbours.get(n.id, set())), []).append(n)
    for index, group in enumerate(g for g in groups.values() if len(g) > COLLAPSE_OVER):
        ids = {n.id for n in group}
        stack = Node(f"g{index}", "entity", [f"{len(group)} files"],
                     {"type": "files", "count": len(group), "names": [n.ref["display_name"] for n in group[:40]]},
                     stacked=True)
        position = graph.nodes.index(group[0])
        graph.nodes = [n for n in graph.nodes if n.id not in ids]
        graph.nodes.insert(position, stack)
        merged: dict[tuple[str, str, str], Edge] = {}
        for e in graph.edges:
            source, target = (stack.id if e.source in ids else e.source), (stack.id if e.target in ids else e.target)
            if source == target:
                continue
            suffix = f" × {len(group)}" if (e.source in ids or e.target in ids) and e.rel != "der" else e.suffix
            merged.setdefault((source, target, e.rel), Edge(source, target, e.rel, suffix))
        graph.edges = list(merged.values())


def _summary(sel: Selection, profile: str) -> Graph:
    """The execution as sets of files between its activities."""
    data = sel.data
    origin = lambda file_id: (data.activations[data.producer[file_id]].activity_id      # noqa: E731
                              if file_id in data.producer else 0)
    sets: dict[int, list[int]] = {}
    for file_id in sel.files:
        sets.setdefault(origin(file_id), []).append(file_id)
    by_activity: dict[int, list[int]] = {}
    for se_id in sel.activations:
        by_activity.setdefault(data.activations[se_id].activity_id, []).append(se_id)
    names = {a.activity_id: a.activity for a in data.activations.values()}

    def set_node(key: int) -> Node:
        files = sets[key]
        if len(files) == 1:
            return Node(f"set{key}", "entity", split_name(data.files[files[0]].display), _file_ref(sel, files[0]))
        label = [f"{len(files)} files", "workflow input" if key == 0 else f"from {names[key]}"]
        return Node(f"set{key}", "entity", label,
                    {"type": "files", "count": len(files), "names": [data.files[f].display for f in files[:40]]},
                    stacked=True)

    nodes: list[Node] = [set_node(0)] if 0 in sets else []
    edges: list[Edge] = []
    for key in sorted(by_activity):
        se_ids = by_activity[key]
        count = f"{len(se_ids)} {'activation' if len(se_ids) == 1 else 'activations'}"
        nodes.append(Node(f"a{key}", "activity", [names[key], count],
                          {"type": "activity", "activity": names[key], "se_ids": se_ids, "prov_id": names[key]}))
        consumed: dict[int, set[int]] = {}
        for se_id in se_ids:
            for file_id in data.activations[se_id].consumed:
                consumed.setdefault(origin(file_id), set()).add(file_id)
        for source in sorted(consumed):
            edges.append(Edge(f"a{key}", f"set{source}", "used", f" × {len(consumed[source])}"))
            if key in sets:
                edges.append(Edge(f"set{key}", f"set{source}", "der"))
        if key in sets:
            nodes.append(set_node(key))
            edges.append(Edge(f"set{key}", f"a{key}", "gen", f" × {len(sets[key])}"))
        edges.append(Edge(f"a{key}", "ag", "assoc"))
    return Graph(nodes + [_agent(sel, "detailed")], edges)


# ---------------------------------------------------------------------------------------------------------
# Layout

def _measure(n: Node) -> None:
    if n.kind == "agent":
        n.w = n.h = 64.0
        return
    width = max(len(line) for line in n.label) * CHAR + 24
    n.w = max(72.0, width * 1.16 if n.kind == "entity" else width)
    n.h = 46.0 if len(n.label) > 1 else 32.0
    if len(n.label) > 2:
        n.h = 60.0


def _ranks(graph: Graph) -> dict[str, int]:
    """Longest-path layering along the flow: consumed entity -> activity -> produced entity.

    PROV relations point from the later element to the earlier one (an activity *used* an entity, an entity
    *wasGeneratedBy* an activity), so the flow runs from the target of each edge to its source.
    """
    flow = [(e.target, e.source) for e in graph.edges if e.rel in ("used", "gen")]
    rank = {n.id: 0 for n in graph.nodes if n.kind != "agent"}
    for _ in range(len(rank) + 1):
        changed = False
        for before, after in flow:
            if rank[after] < rank[before] + 1:
                rank[after] = rank[before] + 1
                changed = True
        if not changed:
            break
    # an entity nothing in the drawing produced sits right above its first consumer, not at the top
    produced = {after for _, after in flow}
    for node in graph.nodes:
        consumers = [rank[after] for before, after in flow if before == node.id]
        if node.kind == "entity" and node.id not in produced and consumers:
            rank[node.id] = min(consumers) - 1
    return rank


def layout(graph: Graph) -> Graph:
    for n in graph.nodes:
        _measure(n)
    rank = _ranks(graph)
    by_id = {n.id: n for n in graph.nodes}
    rows: dict[int, list[Node]] = {}
    for n in graph.nodes:
        if n.kind != "agent":
            rows.setdefault(rank[n.id], []).append(n)
    levels = [rows[r] for r in sorted(rows)]

    # order inside each level by the average position of the neighbours in the level above
    adjacent: dict[str, list[str]] = {}
    for e in graph.edges:
        if e.rel in ("used", "gen"):
            adjacent.setdefault(e.source, []).append(e.target)
            adjacent.setdefault(e.target, []).append(e.source)
    for upper, level in zip(levels, levels[1:]):
        index = {n.id: i for i, n in enumerate(upper)}
        def centre(n: Node, fallback: int) -> float:
            above = [index[m] for m in adjacent.get(n.id, []) if m in index]
            return sum(above) / len(above) if above else fallback
        keyed = [(centre(n, i), i, n) for i, n in enumerate(level)]
        level[:] = [n for _, _, n in sorted(keyed, key=lambda t: (t[0], t[1]))]

    # horizontal packing: one row when it fits, otherwise a zigzag over a few sub-rows
    plans = []
    for level in levels:
        widest = max(n.w for n in level)
        total = sum(n.w for n in level) + GAP * (len(level) - 1)
        if total <= SPAN or len(level) == 1:
            plans.append((1, total, None))
        else:
            sub = min(6, math.ceil((widest + GAP) * (len(level) - 1) / SPAN))
            step = max((widest + GAP) / sub, SPAN / (len(level) - 1))
            plans.append((sub, step * (len(level) - 1), step))
    widest_node = max(n.w for level in levels for n in level)
    span = max([SPAN] + [p[1] for p in plans])
    left = 24 + widest_node / 2
    centre_x = left + span / 2
    y = 26.0
    for level, (sub, total, step) in zip(levels, plans):
        tallest = max(n.h for n in level)
        if step is None:
            x = centre_x - total / 2
            for n in level:
                n.x, n.y = x + n.w / 2, y + tallest / 2
                x += n.w + GAP
        else:
            for i, n in enumerate(level):
                n.x, n.y = centre_x - total / 2 + i * step, y + tallest / 2 + (i % sub) * SUBROW
        y += tallest + (sub - 1) * SUBROW + RANK_GAP
    graph.height = y - RANK_GAP + 30
    graph.width = left + span + left
    agent = by_id.get("ag")
    if agent is not None:
        activities = [n.y for n in graph.nodes if n.kind == "activity"]
        agent.x = graph.width + 60
        agent.y = min(max(sum(activities) / len(activities) if activities else graph.height / 2, 80), graph.height - 70)
        graph.width += 150
    _route(graph, by_id, centre_x, rank)
    return graph


def _border(n: Node, x: float, y: float) -> tuple[float, float]:
    """Point on the outline of a node in the direction of (x, y)."""
    dx, dy = x - n.x, y - n.y
    if not dx and not dy:
        return n.x, n.y
    if n.kind == "activity":
        t = min(n.w / 2 / abs(dx) if dx else math.inf, n.h / 2 / abs(dy) if dy else math.inf)
    elif n.kind == "agent":
        t = 31 / math.hypot(dx, dy)
    else:
        t = 1 / math.hypot(dx / (n.w / 2), dy / (n.h / 2))
    return n.x + dx * t, n.y + dy * t


def _route(graph: Graph, by_id: dict[str, Node], centre_x: float, rank: dict[str, int]) -> None:
    labelled: set[tuple[str, int, int]] = set()
    for e in graph.edges:
        a, b = by_id[e.source], by_id[e.target]
        control = None
        if e.rel == "assoc":
            control = (b.x - 30, a.y)
        elif e.rel == "der":
            length = math.hypot(b.x - a.x, b.y - a.y) or 1.0
            bend = min(90.0, max(40.0, 0.2 * length))
            mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
            px, py = -(b.y - a.y) / length, (b.x - a.x) / length
            first, second = (mx + px * bend, my + py * bend), (mx - px * bend, my - py * bend)
            if abs(mx - centre_x) < 8:
                control = min(first, second)                      # on the axis: bulge to the left
            else:
                control = max(first, second, key=lambda p: abs(p[0] - centre_x))
        if control is None:
            (x1, y1), (x2, y2) = _border(a, b.x, b.y), _border(b, a.x, a.y)
            e.path = f"M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}"
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
        else:
            (x1, y1), (x2, y2) = _border(a, *control), _border(b, *control)
            e.path = f"M{x1:.1f} {y1:.1f}Q{control[0]:.1f} {control[1]:.1f} {x2:.1f} {y2:.1f}"
            lx, ly = 0.25 * x1 + 0.5 * control[0] + 0.25 * x2, 0.25 * y1 + 0.5 * control[1] + 0.25 * y2
        group = (e.rel, rank.get(e.source, -1), rank.get(e.target, -1))
        if e.suffix or group not in labelled:
            labelled.add(group)
            e.label, e.lx, e.ly = RELATIONS[e.rel] + e.suffix, round(lx, 1), round(ly + 3, 1)


# ---------------------------------------------------------------------------------------------------------
# SVG

def _shape(n: Node, dx: float = 0.0, dy: float = 0.0) -> str:
    style = f'fill="{COLOURS[n.kind]}" stroke="{COLOURS["border"]}" stroke-width="1.2"'
    if n.kind == "entity":
        return f'<ellipse cx="{n.x + dx:.1f}" cy="{n.y + dy:.1f}" rx="{n.w / 2:.1f}" ry="{n.h / 2:.1f}" {style}/>'
    if n.kind == "activity":
        return (f'<rect x="{n.x - n.w / 2 + dx:.1f}" y="{n.y - n.h / 2 + dy:.1f}" width="{n.w:.1f}" '
                f'height="{n.h:.1f}" rx="4" {style}/>')
    points = " ".join(f"{n.x + 30 * math.cos(math.radians(-90 + 72 * k)):.1f},"
                      f"{n.y + 30 * math.sin(math.radians(-90 + 72 * k)):.1f}" for k in range(5))
    return f'<polygon points="{points}" {style}/>'


def label_lines(n: Node) -> list[tuple[float, float, str]]:
    """Position of each line of the label of a node."""
    if n.kind == "agent":
        return [(n.x, n.y + 46 + i * 14, line) for i, line in enumerate(n.label)]
    first = n.y + 4 - (len(n.label) - 1) * 7
    return [(n.x, first + i * 14, line) for i, line in enumerate(n.label)]


def to_svg(graph: Graph, *, relations: set[str] | None = None, labels: bool = True, title: str = "") -> str:
    shown = relations or set(RELATIONS)
    dash = {"der": ' stroke-dasharray="5 4"', "assoc": ' stroke-dasharray="1.5 4" stroke-linecap="round"'}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{graph.width:.0f}" height="{graph.height:.0f}" '
           f'viewBox="0 0 {graph.width:.0f} {graph.height:.0f}" font-family="ui-monospace, Menlo, Consolas, monospace" '
           f'font-size="11">']
    if title:
        out.append(f"<title>{escape(title)}</title>")
    out.append("<defs>" + "".join(
        f'<marker id="m-{rel}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M0 1L10 5L0 9z" fill="{COLOURS[rel]}"/></marker>' for rel in RELATIONS) + "</defs>")
    out.append(f'<rect width="100%" height="100%" fill="#ffffff"/>')
    for e in graph.edges:
        if e.rel in shown:
            width = "1.8" if e.rel == "assoc" else "1.3"
            out.append(f'<path d="{e.path}" fill="none" stroke="{COLOURS[e.rel]}" stroke-width="{width}"'
                       f'{dash.get(e.rel, "")} marker-end="url(#m-{e.rel})"/>')
    if labels:
        for e in graph.edges:
            if e.rel in shown and e.label:
                out.append(f'<text x="{e.lx}" y="{e.ly}" text-anchor="middle" font-family="system-ui, sans-serif" '
                           f'font-size="10" font-style="italic" fill="{COLOURS[e.rel]}" paint-order="stroke" '
                           f'stroke="#ffffff" stroke-width="3">{escape(e.label)}</text>')
    for n in graph.nodes:
        if n.stacked:
            out += [_shape(n, 8, 8), _shape(n, 4, 4)]
        out.append(_shape(n))
        out += [f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" fill="{COLOURS["text"]}">{escape(line)}</text>'
                for x, y, line in label_lines(n)]
    out.append("</svg>")
    return "\n".join(out) + "\n"
