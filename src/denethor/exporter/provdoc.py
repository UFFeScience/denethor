"""PROV documents for a lens selection, serialized with the ``prov`` package.

Two profiles:

``summary``   activities of the workflow as PROV activities, the provider as agent, no attributes: the document
              of the provenance graph shown for the derivation path of one input file;
``detailed``  one PROV activity per activation, with start and end, the provider configuration as agent and the
              size, hash and path of each file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from prov.model import PROV, ProvDocument

from .lineage import Selection

PREFIX, NAMESPACE = "dn", "http://denethor.ic.uff.br/"
RELATIONS = {"used": "used", "gen": "wasGeneratedBy", "der": "wasDerivedFrom", "assoc": "wasAssociatedWith"}
# Derivations are listed file by file; beyond this size they are left out and the document says so.
MAX_DERIVATIONS = 20_000


@dataclass
class ProvModel:
    """Statements in the order they are written: entities, agents, activities, usage and generation following
    the flow, derivations and associations."""
    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    activities: dict[str, dict[str, Any]] = field(default_factory=dict)   # id -> {"start", "end", "attrs"}
    flow: list[tuple[str, str, str]] = field(default_factory=list)        # ("used", activity, entity) | ("gen", entity, activity)
    derived: list[tuple[str, str]] = field(default_factory=list)          # (generated entity, used entity)
    associated: list[tuple[str, str]] = field(default_factory=list)       # (activity, agent)
    notes: list[str] = field(default_factory=list)

    @property
    def statements(self) -> int:
        return (len(self.entities) + len(self.agents) + len(self.activities) + len(self.flow)
                + len(self.derived) + len(self.associated))

    def counts(self) -> dict[str, int]:
        return {"entity": len(self.entities), "agent": len(self.agents), "activity": len(self.activities),
                "used": sum(1 for kind, _, _ in self.flow if kind == "used"),
                "wasGeneratedBy": sum(1 for kind, _, _ in self.flow if kind == "gen"),
                "wasDerivedFrom": len(self.derived), "wasAssociatedWith": len(self.associated)}


def activity_id(sel: Selection, se_id: int, profile: str) -> str:
    node = sel.data.activations[se_id]
    return node.activity if profile == "summary" else f"{node.activity}_{node.short_id}"


def agent_id(sel: Selection, profile: str) -> str:
    data = sel.data
    if profile == "summary" or data.provider_tag != "aws_lambda":
        return data.provider_tag
    return f"{data.provider_tag}_{data.memory_mb}"


def build(sel: Selection, profile: str = "summary", *, derivations: bool = True) -> ProvModel:
    data, model = sel.data, ProvModel()
    detailed = profile == "detailed"
    name = lambda file_id: data.files[file_id].display                           # noqa: E731

    def entity(file_id: int) -> None:
        f = data.files[file_id]
        attrs = {"dn:bytes": f.size, "dn:sha256": f.sha256, "dn:path": f.path} if detailed else {}
        model.entities.setdefault(f.display, {k: v for k, v in attrs.items() if v is not None})

    for file_id in sel.files:
        entity(file_id)
    if detailed:                      # the files consumed outside the path are part of what each activation used
        for se_id in sel.activations:
            for file_id in sel.off_path(se_id):
                entity(file_id)

    agent = agent_id(sel, profile)
    model.agents[agent] = ({"prov:type": PROV["SoftwareAgent"], "dn:memory_mb": data.memory_mb,
                            "dn:timeout_s": data.timeout} if detailed else {})

    seen_flow: set[tuple[str, str, str]] = set()
    seen_derived: set[tuple[str, str]] = set()
    count_derived = sum(len(sel.on_path(a, "produced")) * len(sel.on_path(a, "consumed")) for a in sel.activations)
    if derivations and count_derived > MAX_DERIVATIONS:
        derivations = False
        model.notes.append(f"wasDerivedFrom omitted: there would be {count_derived} statements. "
                           "Use the derivation lens of a file to get them.")
    for se_id in sel.activations:
        node = data.activations[se_id]
        act = activity_id(sel, se_id, profile)
        if act not in model.activities:
            model.activities[act] = ({"start": node.start, "end": node.end,
                                      "attrs": {"dn:request_id": node.request_id,
                                                "dn:duration_ms": round(node.duration_ms, 3)}}
                                     if detailed else {"start": None, "end": None, "attrs": {}})
            model.associated.append((act, agent))
        consumed, produced = sel.on_path(se_id, "consumed"), sel.on_path(se_id, "produced")
        used = consumed + (sel.off_path(se_id) if detailed else [])
        for statement in ([("used", act, name(f)) for f in used] + [("gen", name(f), act) for f in produced]):
            if statement not in seen_flow:
                seen_flow.add(statement)
                model.flow.append(statement)
        if derivations:
            for generated in produced:
                for source in consumed:
                    pair = (name(generated), name(source))
                    if pair not in seen_derived:
                        seen_derived.add(pair)
                        model.derived.append(pair)
    return model


def to_document(model: ProvModel) -> ProvDocument:
    doc = ProvDocument()
    doc.add_namespace(PREFIX, NAMESPACE)
    q = lambda identifier: f"{PREFIX}:{identifier}"                               # noqa: E731
    for identifier, attrs in model.entities.items():
        doc.entity(q(identifier), attrs or None)
    for identifier, attrs in model.agents.items():
        doc.agent(q(identifier), attrs or None)
    for identifier, info in model.activities.items():
        doc.activity(q(identifier), info["start"], info["end"], info["attrs"] or None)
    for kind, first, second in model.flow:
        if kind == "used":
            doc.used(q(first), q(second))
        else:
            doc.wasGeneratedBy(q(first), q(second))
    for generated, source in model.derived:
        doc.wasDerivedFrom(q(generated), q(source))
    for activity, agent in model.associated:
        doc.wasAssociatedWith(q(activity), q(agent))
    return doc


def serialize(model: ProvModel, fmt: str) -> str:
    """``fmt``: provn | json | xml | dot."""
    if fmt == "dot":
        return to_dot(model)
    doc = to_document(model)
    if fmt == "provn":
        return doc.get_provn() + "\n"
    if fmt == "json":
        return doc.serialize(format="json", indent=2) + "\n"
    if fmt == "xml":
        return doc.serialize(format="xml")
    raise ValueError(f"unknown format {fmt!r}")


def to_dot(model: ProvModel) -> str:
    """Graphviz source with the shapes and colours of the PROV convention (render with ``dot -Tsvg``)."""
    quote = lambda s: '"' + s.replace('"', r'\"') + '"'                           # noqa: E731
    lines = ["digraph prov {", "  rankdir=BT;", '  node [fontname="monospace", fontsize=10];']
    lines += [f'  {quote(e)} [shape=ellipse, style=filled, fillcolor="#fff0a0"];' for e in model.entities]
    lines += [f'  {quote(a)} [shape=box, style="filled,rounded", fillcolor="#ccd8ff"];' for a in model.activities]
    lines += [f'  {quote(a)} [shape=house, style=filled, fillcolor="#ffd49a"];' for a in model.agents]
    for kind, first, second in model.flow:
        colour = "#b3261e" if kind == "used" else "#2e7d32"
        lines.append(f'  {quote(first)} -> {quote(second)} [label="{RELATIONS[kind]}", color="{colour}"];')
    lines += [f'  {quote(g)} -> {quote(s)} [label="wasDerivedFrom", style=dashed];' for g, s in model.derived]
    lines += [f'  {quote(a)} -> {quote(g)} [label="wasAssociatedWith", style=dotted, color="#b86200"];'
              for a, g in model.associated]
    return "\n".join(lines + ["}"]) + "\n"
