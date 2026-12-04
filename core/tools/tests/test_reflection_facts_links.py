"""MEU-981 ``MOVE_RULE`` with links: ``tools/reflection_facts.py`` (AC-981.7, EA-24).

Plan 2026-11-26-reflection-loop-v3. A pytest temp folder holds ``*current`` links whose
targets are absolute paths inside the folder. ``os.walk`` lists a link to a folder with the
folder names while its target exists, and with the file names when the target is gone. After
a rename, such a link points to the old path, so a list that skips the folder names grows by
one row for each link, and a correct rename failed the list check. A failed check must also
keep the source at its path (``MOVE_RULE``), so that the manifest line ``-`` is true.

The tests load the tool in process. A link is a symbolic link; on a Windows host that cannot
make one, it is a junction, which needs no privilege.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "reflection_facts.py"


def load_tool() -> ModuleType:
    """Load the tool in process."""
    assert TOOL.is_file(), f"missing tools/reflection_facts.py at {TOOL}"
    spec = importlib.util.spec_from_file_location("reflection_facts_links_under_test", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_folder_link(link: Path, target: Path) -> None:
    """A link at LINK to the folder TARGET: a symbolic link, else a Windows junction."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target.resolve()), str(link))


def make_item(root: Path) -> Path:
    """An item with a file, a sub folder and an absolute link into the sub folder."""
    src = root / "item"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("alpha\n", encoding="utf-8")
    (src / "sub" / "b.txt").write_text("bravo\n", encoding="utf-8")
    make_folder_link(src / "subcurrent", (src / "sub").resolve())
    return src


def test_f2p_981_7_links_file_list_names_a_folder_link(tmp_path: Path) -> None:
    tool = load_tool()
    src = make_item(tmp_path)
    rows = tool.file_list(src)
    links = [r for r in rows if r.startswith("subcurrent\t")]
    assert len(links) == 1, f"one row for the link, got {rows}"
    assert links[0].startswith("subcurrent\tlink:"), links[0]
    assert not [r for r in rows if r.startswith("subcurrent/")], "the walk entered the link"
    assert [r.split("\t")[0] for r in rows] == ["a.txt", "sub/b.txt", "subcurrent"]


def test_f2p_981_7_links_same_volume_move_keeps_an_absolute_link(tmp_path: Path) -> None:
    tool = load_tool()
    src = make_item(tmp_path)
    before = tool.file_list(src)
    dst = tmp_path / "archive" / "item"
    fate, digest = tool.move_item(src, dst)
    assert fate == "moved"
    assert not src.exists()
    assert (dst / "sub" / "b.txt").read_text(encoding="utf-8") == "bravo\n"
    assert os.path.islink(dst / "subcurrent") or os.path.isjunction(dst / "subcurrent")
    assert tool.file_list(dst) == before
    assert digest == tool.sha256_text("\n".join(before))


def test_f2p_981_7_links_a_failed_rename_check_keeps_the_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool()
    src = tmp_path / "item"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "b.txt").write_text("bravo\n", encoding="utf-8")
    real = tool.file_list
    calls: list[Path] = []

    def changed_after_rename(root: Path) -> list[str]:
        calls.append(root)
        rows = real(root)
        return rows if len(calls) == 1 else [*rows, "late.txt\t0"]

    monkeypatch.setattr(tool, "file_list", changed_after_rename)
    dst = tmp_path / "archive" / "item"
    fate, _digest = tool.move_item(src, dst)
    assert fate == "failed path_list"
    assert len(calls) == 2, "the rename path lists the source and the destination"
    assert (src / "sub" / "b.txt").read_text(encoding="utf-8") == "bravo\n"
    assert not dst.exists(), "a failed check keeps the source at its path"
