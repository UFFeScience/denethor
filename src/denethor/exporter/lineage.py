"""What a provenance lens shows: the activations and files of one execution selected around a starting point."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

_MAFDB = re.compile(r"^(mafdb_[0-9a-f]{8})[0-9a-f]{56}(\.json)$")


def display_name(file_name: str | None) -> str | None:
    """mafdb_<64 hex>.json -> mafdb_<8 hex>.json, as file_display_name in vw_file."""
    return _MAFDB.sub(r"\1\2", file_name) if file_name else file_name


def short_request_id(request_id: str) -> str:
    return re.sub(r"^uuid_", "", request_id)[:8]


class Stages:
    """The stages of one execution as recorded in workflow_execution.runtime_data.

    runtime_data maps each output parameter of the workflow, in order, to the list of what was produced:
    ``{"tree_files": [{"request_id": ..., "data": [...]}, ...], ...}``. A stage with one element per input
    comes from a ``for_each_input`` activity, and element ``i`` of every such stage belongs to input ``i``;
    a stage with a single element comes from a ``for_all_inputs`` activity.
    """

    def __init__(self, runtime_data: str | None, input_list: str | None):
        try:
            raw = json.loads(runtime_data) if runtime_data else {}
        except ValueError:
            raw = {}
        try:
            self.inputs: list[str] = json.loads(input_list) if input_list else []
        except ValueError:
            self.inputs = []
        self.stages: list[list[dict]] = [v for v in raw.values() if isinstance(v, list)]
        self.position: dict[str, tuple[int, int]] = {}      # request_id -> (stage, index)
        for s, items in enumerate(self.stages):
            for i, item in enumerate(items):
                if isinstance(item, dict) and item.get("request_id"):
                    self.position[item["request_id"]] = (s, i)

    @property
    def invoked(self) -> int:
        return len(self.position)

    def _per_input(self, stage: int) -> bool:
        return len(self.stages[stage]) == len(self.inputs)

    def label(self, request_id: str) -> str | None:
        """The input an activation refers to, or None when it refers to all of them."""
        where = self.position.get(request_id)
        if where is None:
            return None
        stage, index = where
        return self.inputs[index] if self._per_input(stage) and index < len(self.inputs) else None

    def chain_of(self, file_name: str) -> set[str] | None:
        """Request ids of the activations on the main path of a file: the ones that handle the same input.

        Returns None when the file does not belong to a single input (the output of a ``for_all_inputs``
        activity, or a name that runtime_data does not list).
        """
        index = None
        for s, items in enumerate(self.stages):
            for i, item in enumerate(items):
                data = item.get("data") if isinstance(item, dict) else None
                names = data if isinstance(data, list) else [data]
                if any(n == file_name or display_name(n) == file_name for n in names if isinstance(n, str)):
                    if not self._per_input(s):
                        return None
                    index = i
                    break
            if index is not None:
                break
        if index is None:
            return None
        chain = set()
        for s, items in enumerate(self.stages):
            item = items[index] if self._per_input(s) else items[0] if len(items) == 1 else None
            if isinstance(item, dict) and item.get("request_id"):
                chain.add(item["request_id"])
        return chain


@dataclass(frozen=True)
class FileNode:
    file_id: int
    name: str
    path: str | None
    size: int
    sha256: str | None

    @property
    def display(self) -> str:
        return display_name(self.name) or self.name


@dataclass
class ActivationNode:
    se_id: int
    activity_id: int
    activity: str
    request_id: str
    start: datetime
    end: datetime
    duration_ms: float
    consumed: list[int] = field(default_factory=list)
    produced: list[int] = field(default_factory=list)

    @property
    def short_id(self) -> str:
        return short_request_id(self.request_id)


@dataclass
class ExecutionData:
    we_id: int
    tag: str
    provider_tag: str
    provider_name: str
    memory_mb: int
    timeout: int
    conf_id: int
    stages: Stages
    activations: dict[int, ActivationNode]          # by se_id, in order of activity and start
    files: dict[int, FileNode]
    consumers: dict[int, list[int]]                 # file_id -> se_ids
    producer: dict[int, int]                        # file_id -> se_id
    info: str | None = None                         # workflow_execution.info

    def file_by_name(self, name: str) -> FileNode | None:
        return next((f for f in self.files.values() if name in (f.name, f.display)), None)


def load_execution(conn: Connection, ref: str) -> ExecutionData | None:
    """Everything the lenses need about one execution (by we_id or execution tag)."""
    column, value = ("we.we_id", int(ref)) if str(ref).isdigit() else ("we.execution_tag", ref)
    head = conn.execute(text(f"""
        SELECT we.we_id, we.execution_tag, we.runtime_data, we.input_list, we.info, pc.conf_id, pc.memory_mb,
               pc.timeout, p.provider_tag, p.provider_name
        FROM workflow_execution we
        JOIN service_execution se ON se.we_id = we.we_id
        JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
        JOIN provider p ON p.provider_id = pc.provider_id
        WHERE {column} = :ref ORDER BY se.se_id LIMIT 1"""), {"ref": value}).mappings().first()
    if head is None:
        return None
    activations = {r["se_id"]: ActivationNode(**r) for r in conn.execute(text("""
        SELECT se.se_id, se.activity_id, wa.activity_name AS activity, se.request_id, se.start_time AS start,
               se.end_time AS "end", se.duration AS duration_ms
        FROM service_execution se JOIN workflow_activity wa ON wa.activity_id = se.activity_id
        WHERE se.we_id = :id ORDER BY se.activity_id, se.start_time, se.se_id"""), {"id": head["we_id"]}).mappings()}
    files: dict[int, FileNode] = {}
    consumers: dict[int, list[int]] = {}
    producer: dict[int, int] = {}
    uses = conn.execute(text("""
        SELECT ef.se_id, ef.file_id, ef.transfer_type
        FROM execution_file ef JOIN service_execution se ON se.se_id = ef.se_id
        WHERE se.we_id = :id ORDER BY ef.ef_id"""), {"id": head["we_id"]})
    for se_id, file_id, kind in uses:
        if kind == "consumed":
            activations[se_id].consumed.append(file_id)
            consumers.setdefault(file_id, []).append(se_id)
        else:
            activations[se_id].produced.append(file_id)
            producer[file_id] = se_id
    used_ids = set(consumers) | set(producer)
    if used_ids:
        for r in conn.execute(text("""
                SELECT file_id, file_name AS name, file_path AS path, file_size::bigint AS size,
                       file_hash_code AS sha256
                FROM file WHERE file_id = ANY(:ids)"""), {"ids": sorted(used_ids)}).mappings():
            files[r["file_id"]] = FileNode(**r)
    return ExecutionData(we_id=head["we_id"], tag=head["execution_tag"], provider_tag=head["provider_tag"],
                         provider_name=head["provider_name"], memory_mb=head["memory_mb"], timeout=head["timeout"],
                         conf_id=head["conf_id"], stages=Stages(head["runtime_data"], head["input_list"]),
                         activations=activations, files=files, consumers=consumers, producer=producer,
                         info=head["info"])


@dataclass
class Selection:
    """Result of a lens: the activations it includes and the files on the path, in flow order."""
    data: ExecutionData
    lens: str                                       # derivation | activation | execution
    scope: str                                      # main | full
    title: str
    activations: list[int]
    files: list[int]
    notes: list[str] = field(default_factory=list)

    def on_path(self, se_id: int, kind: str) -> list[int]:
        chosen = set(self.files)
        source = self.data.activations[se_id].consumed if kind == "consumed" else self.data.activations[se_id].produced
        return [f for f in source if f in chosen]

    def off_path(self, se_id: int) -> list[int]:
        chosen = set(self.files)
        return [f for f in self.data.activations[se_id].consumed if f not in chosen]


def _flow_order(data: ExecutionData, se_ids: set[int]) -> list[int]:
    return [se_id for se_id in data.activations if se_id in se_ids]      # activations are loaded in flow order


def derivation(data: ExecutionData, file_name: str, *, direction: str = "forward", levels: int = 10,
               scope: str = "main") -> Selection | None:
    """Derivation path of a file: what derives from it (forward) or where it comes from (backward).

    ``scope="main"`` keeps the activations that handle the same input as the file (the path drawn for one
    input); ``scope="full"`` keeps every activation that consumed a file of the path, as the recursive query
    of the derivation path does.
    """
    start = data.file_by_name(file_name)
    if start is None:
        return None
    notes: list[str] = []
    chain: set[int] | None = None
    if scope == "main":
        requests = data.stages.chain_of(start.name)
        if requests is None:
            scope = "full"
            notes.append("O arquivo não pertence a uma única entrada; mostrando todas as ativações do caminho.")
        else:
            chain = {a.se_id for a in data.activations.values() if a.request_id in requests}
    included: set[int] = set()
    path: list[int] = [start.file_id]
    seen = {start.file_id}
    frontier = [start.file_id]
    for _ in range(max(1, levels)):
        following: list[int] = []
        for file_id in frontier:
            if direction == "forward":
                steps = [(se_id, data.activations[se_id].produced) for se_id in data.consumers.get(file_id, [])]
            else:
                se_id = data.producer.get(file_id)
                steps = [] if se_id is None else [(se_id, data.activations[se_id].consumed)]
            for se_id, reached in steps:
                if chain is not None and se_id not in chain:
                    continue
                included.add(se_id)
                for other in reached:
                    if direction == "backward" and chain is not None:
                        origin = data.producer.get(other)
                        if origin is not None and origin not in chain:
                            continue                      # produced for another input: not on the main path
                    if other not in seen:
                        seen.add(other)
                        path.append(other)
                        following.append(other)
        frontier = following
        if not frontier:
            break
    if direction == "backward":
        path.reverse()
    what = "Derivados de" if direction == "forward" else "Origem de"
    return Selection(data, "derivation", scope, f"{what} {start.display} em {data.tag}",
                     _flow_order(data, included), path, notes)


def activation(data: ExecutionData, se_id: int) -> Selection | None:
    """One activation with everything it consumed and produced."""
    node = data.activations.get(se_id)
    if node is None:
        return None
    files = list(dict.fromkeys(node.consumed + node.produced))
    return Selection(data, "activation", "full", f"Ativação {node.activity} {node.short_id} em {data.tag}",
                     [se_id], files)


def execution(data: ExecutionData) -> Selection:
    """The whole execution: every activation and every file."""
    files = list(dict.fromkeys(f for a in data.activations.values() for f in a.consumed + a.produced))
    return Selection(data, "execution", "full", f"Execução {data.tag}", list(data.activations), files)


def describe(sel: Selection) -> dict[str, Any]:
    return {"activations": len(sel.activations), "files": len(sel.files)}
