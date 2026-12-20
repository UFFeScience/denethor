"""Input selection of the run scripts: which input files of the example workflow each execution reads.

This is a layer above Denethor. The execution plan, the Monitor, the executor and the importer take the input
sets as they are given (lists of file names) and do not know how they were chosen; the database does not record
it either. The run scripts of the example workflow (``--inputs``, ``--inputs-from``, ``--seed``) choose them here,
and record how in the run details of the run metadata file, the keys of the archived runs:
``file_selection_mode``, ``file_count_list``, ``workflow_input_files_by_count`` and, for a random draw, ``seed``.
A workflow that brings its own input sets skips this layer.

Input sets (``--inputs``, repeatable; one kind per run, because the run details record a single
``file_selection_mode``):

* ``first:N``  the first N files of the input folder, in natural order (ORTHOMCL2 before ORTHOMCL10);
* ``random:N`` N files drawn with ``random.Random(seed)``; the same seed gives the same draw. Without
  ``--seed``, a seed is drawn and recorded (``run_details.seed``), so the draw can be repeated;
* ``NAME,NAME`` the files named (in the order of the folder, the order in which they run).

``--inputs-from`` repeats the input sets of an earlier run. The run details key the input sets by their size
(``workflow_input_files_by_count``), so two sets of the same size are refused.
"""
from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass
from typing import Optional, Sequence

SELECTION_KINDS = ("first", "random", "names")

# The default of a run: one input set, the first two files of the folder.
DEFAULT_INPUTS = ("first:2",)


class SelectionError(ValueError):
    """The input selection cannot be made, or the run details could not record it."""


@dataclass(frozen=True)
class InputSelection:
    """One ``--inputs`` value: ``first:N``, ``random:N`` or ``NAME,NAME``."""

    kind: str
    count: int
    names: tuple[str, ...] = ()
    text: str = ""


@dataclass(frozen=True)
class SelectedInputs:
    """The input sets chosen, and how: what the run details record about the selection."""

    sets: tuple[tuple[str, ...], ...]
    mode: str
    seed: Optional[int] = None

    def __post_init__(self):
        sizes = [len(files) for files in self.sets]
        repeated = sorted({n for n in sizes if sizes.count(n) > 1})
        if repeated:
            raise SelectionError(f"two input sets with {repeated[0]} files: the run metadata keys the input sets "
                                 "by their size (workflow_input_files_by_count)")

    def run_details(self) -> dict:
        """The keys of the run details that record the selection, in the order of the archived runs."""
        details = {
            "file_selection_mode": self.mode,
            "file_count_list": [len(files) for files in self.sets],
            "workflow_input_files_by_count": {str(len(files)): list(files) for files in self.sets},
        }
        if self.seed is not None:
            details["seed"] = self.seed
        return details

    def describe(self) -> str:
        seed = f", seed {self.seed}" if self.seed is not None else ""
        sizes = ", ".join(str(len(files)) for files in self.sets)
        return f"Input selection: {self.mode}{seed} ({len(self.sets)} input sets of {sizes} files)"


def parse_input_selection(text: str) -> InputSelection:
    """``first:N`` | ``random:N`` | ``NAME,NAME``."""
    value = text.strip()
    if not value:
        raise SelectionError("empty input selection")
    kind, sep, count = value.partition(":")
    if sep:
        if kind not in ("first", "random"):
            raise SelectionError(f"unknown input selection {text!r}: use first:N, random:N or NAME,NAME")
        try:
            n = int(count)
        except ValueError:
            raise SelectionError(f"{text!r}: N must be an integer") from None
        if n < 1:
            raise SelectionError(f"{text!r}: N must be at least 1")
        return InputSelection(kind, n, (), value)
    names = tuple(name.strip() for name in value.split(","))
    if any(not name for name in names):
        raise SelectionError(f"{text!r}: empty file name in the list")
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise SelectionError(f"{text!r}: files named more than once: {', '.join(duplicates)}")
    return InputSelection("names", len(names), names, value)


def select_inputs(
    texts: Optional[Sequence[str]], available: Sequence[str], seed: Optional[int] = None
) -> SelectedInputs:
    """The input sets of ``--inputs`` values (default ``DEFAULT_INPUTS``), from the files of the input folder."""
    selections = [parse_input_selection(text) for text in (texts or DEFAULT_INPUTS)]
    kinds = {selection.kind for selection in selections}
    if len(kinds) > 1:
        raise SelectionError("one kind of input selection per run (first, random or names): the run metadata "
                             "records a single file_selection_mode")
    (kind,) = kinds
    if seed is not None and kind != "random":
        raise SelectionError("--seed applies to random:N selections only")
    if kind == "random" and seed is None:
        seed = random.SystemRandom().randrange(2**31)

    rng = random.Random(seed)
    sets = []
    for selection in selections:
        if selection.count > len(available):
            raise SelectionError(f"{selection.text!r}: the input folder has {len(available)} files")
        if selection.kind == "first":
            files = list(available[: selection.count])
        elif selection.kind == "random":
            files = rng.sample(list(available), selection.count)
        else:
            files = [name for name in available if name in selection.names]
            unknown = [name for name in selection.names if name not in files]
            if unknown:
                raise SelectionError(f"input files not found in the input folder: {', '.join(unknown)}")
        sets.append(tuple(files))
    return SelectedInputs(tuple(sets), kind, seed)


def inputs_of_run(path: str) -> tuple[SelectedInputs, Optional[list]]:
    """The input sets (``workflow_input_files_by_count``) and the active activities (``set_active_steps``) of an
    earlier run, from its run metadata file."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as error:
        raise SelectionError(f"--inputs-from {path}: {error}") from None
    details = (data.get("run_details") or {}) if isinstance(data, dict) else {}
    by_count = details.get("workflow_input_files_by_count")
    if not isinstance(by_count, dict) or not by_count:
        raise SelectionError(f"--inputs-from {path}: no run_details.workflow_input_files_by_count (a run metadata "
                             "file of a whole run is needed)")
    sets = []
    for count, files in by_count.items():
        if not isinstance(files, list) or int(count) != len(files):
            raise SelectionError(f"--inputs-from {path}: the input set of size {count} has {len(files)} files")
        sets.append(tuple(files))
    return SelectedInputs(tuple(sets), "from: " + os.path.basename(path)), details.get("set_active_steps")
