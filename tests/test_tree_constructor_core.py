"""The tree activation when its work folder is on another file system than the input files.

ClustalW writes the guide tree (``.dnd``) next to the input, and the activation moves it to its work folder. With
``os.rename`` the move failed across file systems (``OSError: [Errno 18] Invalid cross-device link``) and left the
``.dnd`` next to the input; ``shutil.move`` copies it instead. Here every ``os.rename`` fails as it would across file
systems, and the tree is still written, with the hash of the published one.
"""
import errno
import os
import shutil

from denethor.provenance.file_hashes import load_manifest
from denethor.utils.file_utils import sha256_of_file


def test_the_guide_tree_is_moved_across_file_systems(repo_root, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(repo_root / "src" / "lambda"))
    import tree_constructor_core as tcc

    inputs, work, output = tmp_path / "input", tmp_path / "tmp", tmp_path / "tree"
    for folder in (inputs, work, output):
        folder.mkdir()
    # ORTHOMCL256 is read where it is (no duplicated names), so ClustalW writes the .dnd next to it
    shutil.copy(repo_root / "resources" / "data" / "full_dataset" / "ORTHOMCL256", inputs)

    def cross_device(source, target, *args, **kwargs):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), source, None, target)

    monkeypatch.setattr(os, "rename", cross_device)
    produced, _duration = tcc.tree_constructor(["ORTHOMCL256"], str(inputs), str(work), str(output),
                                               str(repo_root / "resources" / "libs" / "clustalw-2.1-linux"), "nexus")

    assert produced == ["tree_ORTHOMCL256.nexus"]
    assert (work / "ORTHOMCL256.dnd").is_file() and not (inputs / "ORTHOMCL256.dnd").exists()
    assert sha256_of_file(str(output / "tree_ORTHOMCL256.nexus")) == \
        load_manifest()[("tree_ORTHOMCL256.nexus", "tree/tree_ORTHOMCL256.nexus")]
