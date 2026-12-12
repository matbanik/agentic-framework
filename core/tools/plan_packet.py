"""Build the commit packets of a plan from a scratch clone (PK_TOOL, MEU-1071).

Verbs:

- ``pc``: the plan packet of the plan folder, the plan review file and the changed
  registry and citation baseline files (``pc-packet-single.json``, the ``commit-batch/1``
  envelope ``pc-packet.json`` and ``pc-packet-paths.txt``).
- ``one``: one ``commit-packet/1`` of the listed changed paths (``<out>.json``).
- ``wrap``: the ``commit-batch/1`` envelope of the given packets (``<out>.json``).

Each verb writes into ``--receipts`` only, never into the clone or the main tree. It prints
``packet_ok <file> sha256=<hex>`` for each written file and exits 0, or prints
``packet_bad:<why>``, writes nothing and exits 1. A usage error exits 2.

Each entry holds the clone file as git stores it (the ``.gitattributes`` filters apply), with
the parent's mode of the path (else ``100644``). The author is the clone's ``user.name`` and
``user.email`` (the email must be a noreply address); the signing fingerprint comes from
``commit_batch._signing_identity`` of the clone's main
repository. With ``--onto <rev>`` the packet's parent is ``<rev>`` and each path that
``<rev>`` also changed is merged (``ONTO_MERGE``): ``meu-status.yaml`` by entry, the rendered
``meu-status`` regions of ``docs/BUILD_PLAN.md`` and ``meu-registry.md`` from the merged
data, the temp-citation baseline by key, and every other path with ``git merge-file``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

if not __package__:
    # Script mode (``python tools/plan_packet.py``): the repository root holds ``tools``.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from tools import commit_batch as cb  # noqa: E402
from tools import run_parameters as rp  # noqa: E402
from tools.meu_status import model, render  # noqa: E402

EXIT_OK = 0
EXIT_BAD = 1

BRANCH = "main"

MARKER_NAME = "scratch-clone.json"
MARKER_SCHEMA = "scratch-clone/1"
OID_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
OUT_RE = re.compile(r"[A-Za-z0-9._-]+")

PLANS_DIR = "docs/execution/plans"
HANDOFFS_DIR = ".agent/context/handoffs"
PLAN_FILES = ("implementation-plan.md", "task.md")
SSOT = ".agent/context/meu-status.yaml"
REGISTRY = ".agent/context/meu-registry.md"
BUILD_PLAN = "docs/BUILD_PLAN.md"
REG = (REGISTRY, SSOT, BUILD_PLAN)
TCB = "tools/temp_citation_baseline.json"
RENDERED: dict[str, tuple[str, ...]] = {
    BUILD_PLAN: ("phase-tracker", "summary"),
    REGISTRY: ("registry",),
}
# The keyed lists of the SSOT: each entry is merged on its own (the rest by whole value).
SSOT_LISTS = {
    "meus": "row_key",
    "phases": "id",
    "summary_bands": "key",
    "narrative_sections": "anchor",
}

FRONT_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)
PARKED_RES = (
    re.compile(r'^status:\s*"?approved"?\s*(?:#.*)?$', re.M),
    re.compile(r'^stop_gate:\s*"?released:human-gate"?\s*(?:#.*)?$', re.M),
)
TRAILER_RE = re.compile(r"(?im)^[ \t]*co-authored-by[ \t]*:|^\W*generated with\b")

# The variables that point git at another repository, index or object store.
GIT_LOCATION_VARS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
        "GIT_CEILING_DIRECTORIES",
    }
)


class Bad(Exception):
    """A refusal; ``why`` is the text after ``packet_bad:``."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Clone:
    """A checked scratch clone: its folder, main repository, parent, object store and author."""

    top: Path
    main: Path
    parent: str
    objects: Path
    author: tuple[str, str]


# ---------------------------------------------------------------- git


def _env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment without the git location variables, with no prompt."""
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in GIT_LOCATION_VARS
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.update(extra or {})
    return env


def _run(
    cwd: Path,
    *args: str,
    data: bytes | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run git in ``cwd`` without optional locks; never raises on a non-zero exit."""
    try:
        return subprocess.run(  # noqa: S603 - fixed argv
            ["git", "--no-optional-locks", "-c", "core.quotepath=off", *args],
            cwd=cwd,
            env=_env(env),
            input=data,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise Bad(f"git:{args[0]}") from exc


def _git(
    cwd: Path,
    *args: str,
    data: bytes | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes:
    """Run git and return its stdout; a failure is ``packet_bad:git:<verb>``."""
    proc = _run(cwd, *args, data=data, env=env)
    if proc.returncode != 0:
        raise Bad(f"git:{args[0]}")
    return proc.stdout


def _rm_tree(path: Path) -> None:
    """Remove a scratch folder; git objects are read-only, so clear the bit and retry."""

    def clear(func: Callable[[str], object], name: str, _exc: BaseException) -> None:
        os.chmod(name, stat.S_IWRITE)
        func(name)

    if path.exists():
        shutil.rmtree(path, onexc=clear)


def _tree_entry(clone: Clone, rev: str, rel: str) -> tuple[str, str] | None:
    """The ``(mode, oid)`` of ``rel`` in ``rev``, or None when ``rev`` does not hold it."""
    out = _git(clone.top, "ls-tree", "-z", rev, "--", rel)
    for record in out.split(b"\0"):
        if not record:
            continue
        head, _, name = record.partition(b"\t")
        if name.decode("utf-8") != rel:
            continue
        parts = head.decode("ascii").split()
        if len(parts) == 3:
            return parts[0], parts[2]
    return None


def _blob(clone: Clone, rev: str, rel: str) -> bytes | None:
    """The stored bytes of ``rel`` in ``rev``, or None when ``rev`` does not hold it."""
    entry = _tree_entry(clone, rev, rel)
    if entry is None:
        return None
    return _git(clone.top, "cat-file", "blob", entry[1])


def _mode(clone: Clone, rev: str, rel: str) -> str:
    """The mode of ``rel`` in ``rev`` (``100644`` when absent); another mode refuses."""
    entry = _tree_entry(clone, rev, rel)
    mode = entry[0] if entry is not None else "100644"
    if mode not in cb.MODES:
        raise Bad(f"mode:{rel}")
    return mode


# ---------------------------------------------------------------- inputs


def _check_clone(path: Path) -> Clone:
    """The clone at ``path``: its marker, a HEAD at the marker parent and its author."""
    top = path.resolve()
    marker = top / ".git" / MARKER_NAME
    try:
        value: object = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise Bad("clone_marker") from exc
    if not isinstance(value, dict):
        raise Bad("clone_marker")
    data = cast(dict[str, Any], value)
    parent = data.get("parent")
    main = data.get("main")
    if (
        data.get("schema") != MARKER_SCHEMA
        or not isinstance(parent, str)
        or not OID_RE.fullmatch(parent)
        or not isinstance(main, str)
        or not main
    ):
        raise Bad("clone_marker")
    head = _git(top, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    if head != parent:
        raise Bad("clone_parent")
    author = _author(top)
    common = (
        _git(top, "rev-parse", "--path-format=absolute", "--git-common-dir")
        .decode("utf-8")
        .strip()
    )
    return Clone(
        top=top,
        main=Path(main),
        parent=parent,
        objects=Path(common) / "objects",
        author=author,
    )


def _fingerprint(main: Path) -> str:
    """The signing fingerprint of ``main`` (``commit_batch._signing_identity``)."""
    try:
        _identity, fingerprint = cb._signing_identity(rp._open_repo(main))
    except (rp.Refusal, rp.GitError, OSError) as exc:
        raise Bad("signing") from exc
    return fingerprint


def _author(top: Path) -> tuple[str, str]:
    """The packet author: ``user.name`` and ``user.email`` of the clone's git config.

    Each value is read with ``commit_batch._git_config``. The name must not be empty and
    the email must match ``commit_batch.NOREPLY_RE``, else ``packet_bad:author``. The
    signing key is not read here; ``_fingerprint`` reads it from the main repository.
    """
    try:
        repo = rp._open_repo(top)
        name = cb._git_config(repo, "user.name")
        email = cb._git_config(repo, "user.email")
    except (rp.Refusal, rp.GitError, OSError) as exc:
        raise Bad("author") from exc
    if not name or not email or not cb.NOREPLY_RE.match(email):
        raise Bad("author")
    return name, email


def _read_message(path: Path) -> str:
    """The canonical message of ``path``: a conventional subject and no AI trailer."""
    try:
        text = path.read_bytes().decode("utf-8")
    except OSError as exc:
        raise Bad("message:unreadable") from exc
    except UnicodeDecodeError as exc:
        raise Bad("message:encoding") from exc
    if TRAILER_RE.search(text) or cb.ATTRIBUTION_RE.search(text):
        raise Bad("trailer")
    try:
        canonical = cb.canonical_message(text).decode("utf-8")
        cb.check_message(canonical)
    except rp.Refusal as exc:
        if exc.reason == "attribution":
            raise Bad("trailer") from exc
        raise Bad(f"message:{exc.detail or exc.reason}") from exc
    if cb.SUBJECT_RE.match(canonical.split("\n", 1)[0]) is None:
        raise Bad("message:subject")
    return canonical


def _check_plan(plan: str) -> str:
    if not rp.SLUG_RE.fullmatch(plan):
        raise Bad("plan")
    return plan


def _receipts(path: Path) -> Path:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Bad("receipts") from exc
    return path.resolve()


def _out_name(name: str) -> str:
    if not OUT_RE.fullmatch(name) or name in (".", ".."):
        raise Bad("out")
    return name


def _resolve_onto(clone: Clone, onto: str | None) -> str:
    """The packet parent: the clone parent, or ``onto`` when the parent is its ancestor."""
    if not onto:
        return clone.parent
    proc = _run(clone.top, "rev-parse", "--verify", "-q", f"{onto}^{{commit}}")
    rev = proc.stdout.decode("ascii", errors="replace").strip()
    if proc.returncode != 0 or not OID_RE.fullmatch(rev):
        raise Bad(f"onto:{onto}")
    if rev == clone.parent:
        return rev
    if _run(clone.top, "merge-base", "--is-ancestor", clone.parent, rev).returncode:
        raise Bad(f"onto:{onto}")
    return rev


def _changed(clone: Clone) -> dict[str, bool]:
    """Each path that the clone changed against its parent; True for a deleted path."""
    found: dict[str, bool] = {}
    out = _git(
        clone.top,
        "diff",
        "--no-ext-diff",
        "--no-renames",
        "--name-status",
        "-z",
        clone.parent,
        "--",
    )
    tokens = [token.decode("utf-8") for token in out.split(b"\0")]
    for index in range(0, len(tokens) - 1, 2):
        status, rel = tokens[index], tokens[index + 1]
        if status and rel:
            found[rel] = status.startswith("D")
    others = _git(clone.top, "ls-files", "-z", "--others", "--exclude-standard")
    for raw in others.split(b"\0"):
        if raw:
            found[raw.decode("utf-8")] = False
    return found


def _stored(clone: Clone, rels: Sequence[str], receipts: Path) -> dict[str, bytes]:
    """The clone files ``rels`` as git stores them, by a scratch object store in receipts."""
    if not rels:
        return {}
    scratch = Path(tempfile.mkdtemp(prefix="pk-blobs-", dir=receipts))
    try:
        objects = scratch / "objects"
        objects.mkdir()
        env = {
            "GIT_OBJECT_DIRECTORY": str(objects),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(clone.objects),
        }
        listing = "".join(f"{rel}\n" for rel in rels).encode("utf-8")
        oids = _git(
            clone.top, "hash-object", "-w", "--stdin-paths", data=listing, env=env
        ).split()
        if len(oids) != len(rels):
            raise Bad("blobs")
        batch = _git(
            clone.top, "cat-file", "--batch", data=b"\n".join(oids) + b"\n", env=env
        )
    finally:
        _rm_tree(scratch)
    found: dict[str, bytes] = {}
    at = 0
    for rel, oid in zip(rels, oids, strict=True):
        end = batch.find(b"\n", at)
        head = batch[at:end].split() if end >= 0 else []
        if (
            len(head) != 3
            or head[0] != oid
            or head[1] != b"blob"
            or not head[2].isdigit()
        ):
            raise Bad(f"blobs:{rel}")
        size = int(head[2])
        found[rel] = batch[end + 1 : end + 1 + size]
        if len(found[rel]) != size:
            raise Bad(f"blobs:{rel}")
        at = end + 1 + size + 1
    return found


# ---------------------------------------------------------------- ONTO_MERGE


_ABSENT = object()


def _conflict(rel: str) -> Bad:
    return Bad(f"own_merge_conflict:{rel}")


def _merge_value(rel: str, base: object, mine: object, theirs: object) -> object:
    """The three-way merge of one whole value; a change on both sides refuses."""
    if mine == base:
        return theirs
    if theirs in (base, mine):
        return mine
    raise _conflict(rel)


def _merge_keyed(
    rel: str,
    base: list[dict[str, Any]],
    mine: list[dict[str, Any]],
    theirs: list[dict[str, Any]],
    key: str,
    norm: Callable[[str, dict[str, Any]], object],
) -> list[dict[str, Any]]:
    """``theirs`` with each entry that ``mine`` changed against ``base`` applied.

    ``norm(side, entry)`` is the compared form of an entry (``side`` is ``base``, ``mine``
    or ``theirs``). An entry that both sides changed differently refuses. An added entry
    goes before its next ``mine`` neighbour that the result holds, else at the end.
    """
    sides = {"base": base, "mine": mine, "theirs": theirs}
    index: dict[str, dict[object, dict[str, Any]]] = {}
    for side, items in sides.items():
        keyed: dict[object, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict) or key not in item or item[key] in keyed:
                raise Bad(f"merge_invalid:{rel}")
            keyed[item[key]] = item
        index[side] = keyed

    def form(side: str, name: object) -> object:
        item = index[side].get(name)
        return _ABSENT if item is None else norm(side, item)

    result: dict[object, dict[str, Any]] = dict(index["theirs"])
    order: list[object] = [item[key] for item in theirs]
    names = [item[key] for item in mine] + [
        name for name in index["base"] if name not in index["mine"]
    ]
    for name in names:
        was, now, other = form("base", name), form("mine", name), form("theirs", name)
        if now == was:
            continue
        if other not in (was, now):
            raise _conflict(rel)
        if name not in index["mine"]:
            result.pop(name, None)
            order = [held for held in order if held != name]
            continue
        if name not in result:
            position = [item[key] for item in mine]
            after = position[position.index(name) + 1 :]
            successor = next((held for held in after if held in result), None)
            spot = order.index(successor) if successor is not None else len(order)
            order.insert(spot, name)
        result[name] = index["mine"][name]
    return [result[name] for name in order]


def _yaml(rel: str, data: bytes | None) -> dict[str, Any]:
    if data is None:
        raise _conflict(rel)
    try:
        value: object = yaml.safe_load(data.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise Bad(f"merge_invalid:{rel}") from exc
    if not isinstance(value, dict):
        raise Bad(f"merge_invalid:{rel}")
    return cast(dict[str, Any], value)


def _merge_ssot(base: bytes, mine: bytes, theirs: bytes, receipts: Path) -> bytes:
    """``meu-status.yaml``: the ``theirs`` data with each entry that the clone changed."""
    data = {
        "base": _yaml(SSOT, base),
        "mine": _yaml(SSOT, mine),
        "theirs": _yaml(SSOT, theirs),
    }

    def band_form(side: str, band: dict[str, Any]) -> object:
        # A derived range is recomputed after the merge, so it is not compared.
        if model.derive_band_range(data[side], str(band.get("key"))) is None:
            return band
        return {name: value for name, value in band.items() if name != "range"}

    def whole(_side: str, item: dict[str, Any]) -> object:
        return item

    merged: dict[str, Any] = {}
    keys = list(data["theirs"]) + [
        name for name in data["mine"] if name not in data["theirs"]
    ]
    for name in keys:
        values = [data[side].get(name, _ABSENT) for side in ("base", "mine", "theirs")]
        if name in SSOT_LISTS and all(isinstance(value, list) for value in values):
            norm = band_form if name == "summary_bands" else whole
            merged[name] = _merge_keyed(
                SSOT,
                cast(list[dict[str, Any]], values[0]),
                cast(list[dict[str, Any]], values[1]),
                cast(list[dict[str, Any]], values[2]),
                SSOT_LISTS[name],
                norm,
            )
            continue
        value = _merge_value(SSOT, *values)
        if value is not _ABSENT:
            merged[name] = value
    model.refresh_band_ranges(merged)
    scratch = Path(tempfile.mkdtemp(prefix="pk-ssot-", dir=receipts))
    try:
        target = scratch / "meu-status.yaml"
        try:
            model.save(merged, target)
        except (model.MeuStatusError, KeyError, TypeError, ValueError) as exc:
            raise Bad(f"merge_invalid:{SSOT}") from exc
        return target.read_bytes()
    finally:
        _rm_tree(scratch)


def _merge_baseline(base: bytes | None, mine: bytes, theirs: bytes | None) -> bytes:
    """The temp-citation baseline: ``theirs`` with each key that the clone changed."""
    from tools import check_temp_citations as ctc

    def counts(data: bytes | None) -> dict[str, int]:
        if data is None:
            return {}
        try:
            value: object = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise Bad(f"merge_invalid:{TCB}") from exc
        if not isinstance(value, dict) or not all(
            isinstance(count, int) for count in cast(dict[str, object], value).values()
        ):
            raise Bad(f"merge_invalid:{TCB}")
        return cast(dict[str, int], value)

    was, now, other = counts(base), counts(mine), counts(theirs)
    merged = dict(other)
    for name in sorted(set(was) | set(now)):
        value = _merge_value(
            TCB,
            was.get(name, _ABSENT),
            now.get(name, _ABSENT),
            other.get(name, _ABSENT),
        )
        if value is _ABSENT:
            merged.pop(name, None)
        else:
            merged[name] = cast(int, value)
    return ctc.canonical_baseline_bytes(merged)


def _merge_text(
    clone: Clone, rel: str, base: bytes, mine: bytes, theirs: bytes, receipts: Path
) -> bytes:
    """``git merge-file`` of (clone, parent, rev); a conflict refuses."""
    scratch = Path(tempfile.mkdtemp(prefix="pk-merge-", dir=receipts))
    try:
        names = []
        for label, data in (("mine", mine), ("base", base), ("theirs", theirs)):
            target = scratch / label
            target.write_bytes(data)
            names.append(str(target))
        proc = _run(clone.top, "merge-file", "-p", *names)
    finally:
        _rm_tree(scratch)
    if proc.returncode != 0:
        raise _conflict(rel)
    return proc.stdout


def _merge_rendered(
    clone: Clone,
    rel: str,
    texts: tuple[bytes, bytes, bytes],
    data: dict[str, Any],
    receipts: Path,
) -> bytes:
    """A rendered doc: the text merge without its regions, then each region rendered."""
    regions = RENDERED[rel]
    blanked: list[bytes] = []
    try:
        for raw in texts:
            text = raw.decode("utf-8")
            for region in regions:
                text = render.replace_region(text, region, "")
            blanked.append(text.encode("utf-8"))
        merged = _merge_text(clone, rel, blanked[0], blanked[1], blanked[2], receipts)
        text = merged.decode("utf-8")
        if rel == BUILD_PLAN:
            text = render.replace_region(
                text, "phase-tracker", render.render_phase_tracker(data)
            )
            text = render.replace_region(text, "summary", render.render_summary(data))
        else:
            block = render.render_registry_block(data)
            if block.strip():
                text = render.replace_region(text, "registry", block)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
        raise Bad(f"render:{rel}") from exc
    return text.encode("utf-8")


def _onto_merge(
    clone: Clone, parent: str, files: dict[str, bytes | None], receipts: Path
) -> dict[str, bytes | None]:
    """``files`` (None is a delete) on ``parent``: each path that ``parent`` changed merged."""
    result: dict[str, bytes | None] = {}
    pending: dict[str, tuple[bytes, bytes, bytes]] = {}
    ssot_merged = False
    for rel in sorted(files, key=lambda name: (name in RENDERED, name)):
        mine = files[rel]
        base = _blob(clone, clone.parent, rel)
        theirs = _blob(clone, parent, rel)
        if (
            rel in RENDERED
            and mine is not None
            and base is not None
            and theirs is not None
        ):
            # After a merge of the SSOT, each rendered doc is rendered again from the merged
            # data, even when the two sides rendered equal bytes (R1-F1).
            if ssot_merged or (theirs != mine and theirs != base):
                pending[rel] = (base, mine, theirs)
                continue
        if theirs == base or (mine is not None and theirs == mine):
            result[rel] = mine
            continue
        if mine is None or base is None or theirs is None:
            raise _conflict(rel)
        if rel == SSOT:
            result[rel] = _merge_ssot(base, mine, theirs, receipts)
            ssot_merged = True
        elif rel == TCB:
            result[rel] = _merge_baseline(base, mine, theirs)
        else:
            result[rel] = _merge_text(clone, rel, base, mine, theirs, receipts)
    if pending:
        ssot = result.get(SSOT) if SSOT in result else _blob(clone, parent, SSOT)
        data = _yaml(SSOT, ssot)
        for rel, texts in pending.items():
            result[rel] = _merge_rendered(clone, rel, texts, data, receipts)
    return result


# ---------------------------------------------------------------- packets


def _packet(
    clone: Clone,
    plan: str,
    message: str,
    rels: Sequence[str],
    deleted: Mapping[str, bool],
    onto: str | None,
    receipts: Path,
    fingerprint: str,
) -> dict[str, Any]:
    """One checked ``commit-packet/1`` of ``rels`` (each a path that the clone changed)."""
    if not rels:
        raise Bad("empty")
    parent = _resolve_onto(clone, onto)
    stored = _stored(clone, [rel for rel in rels if not deleted[rel]], receipts)
    files: dict[str, bytes | None] = {
        rel: (None if deleted[rel] else stored[rel]) for rel in rels
    }
    if parent != clone.parent:
        files = _onto_merge(clone, parent, files, receipts)
    entries: list[dict[str, Any]] = []
    for rel in sorted(files):
        data = files[rel]
        if data is None:
            entries.append({"path": rel, "delete": True})
        else:
            entries.append(
                {
                    "path": rel,
                    "mode": _mode(clone, parent, rel),
                    "data": base64.b64encode(data).decode("ascii"),
                }
            )
    packet: dict[str, Any] = {
        "schema": cb.PACKET_SCHEMA,
        "plan": plan,
        "branch": BRANCH,
        "parent": parent,
        "message": message,
        "author": {"name": clone.author[0], "email": clone.author[1]},
        "signing_fingerprint": fingerprint,
        "entries": entries,
    }
    try:
        cb._parse_packet(packet)
    except rp.Refusal as exc:
        raise Bad(f"packet:{exc.reason}") from exc
    return packet


def _dump(value: object) -> bytes:
    return (json.dumps(value, indent=1) + "\n").encode("utf-8")


def _write(receipts: Path, outputs: Sequence[tuple[str, bytes]]) -> None:
    """Write each output by a temp file and a replace, then print its ``packet_ok`` line."""
    temps: list[tuple[Path, Path]] = []
    try:
        for name, data in outputs:
            handle, temp = tempfile.mkstemp(prefix=".pk-", suffix=".tmp", dir=receipts)
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            temps.append((Path(temp), receipts / name))
        for temp, target in temps:
            os.replace(temp, target)
    except OSError as exc:
        for temp, _target in temps:
            temp.unlink(missing_ok=True)
        raise Bad("write") from exc
    for (_name, data), (_temp, target) in zip(outputs, temps, strict=True):
        digest = hashlib.sha256(data).hexdigest()
        print(f"packet_ok {target.as_posix()} sha256={digest}")


def _parked(text: str) -> bool:
    front = FRONT_RE.match(text)
    return front is not None and all(
        pattern.search(front.group(1)) for pattern in PARKED_RES
    )


# ---------------------------------------------------------------- verbs


def cmd_pc(args: argparse.Namespace) -> int:
    """``pc``: the plan packet, its envelope and its path list."""
    receipts = _receipts(Path(args.receipts))
    plan = _check_plan(args.plan)
    clone = _check_clone(Path(args.clone))
    message = _read_message(Path(args.message_file))
    folder = f"{PLANS_DIR}/{plan}/"
    review = f"{HANDOFFS_DIR}/{plan}-plan-critical-review.md"
    needed = [folder + name for name in PLAN_FILES]
    if not args.draft:
        needed.append(review)
    for rel in needed:
        if not (clone.top / rel).is_file():
            raise Bad(f"missing:{rel}")
    if not args.draft:
        for rel in needed[: len(PLAN_FILES)]:
            try:
                text = (clone.top / rel).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise Bad(f"missing:{rel}") from exc
            if not _parked(text):
                raise Bad(f"not_parked:{rel}")
    changed = _changed(clone)
    own = {review, *REG, TCB}
    rels = sorted(rel for rel in changed if rel.startswith(folder) or rel in own)
    extra = sorted(rel for rel in changed if rel not in rels)
    if extra:
        raise Bad(f"clone_extra:{extra[0]}")
    fingerprint = _fingerprint(clone.main)
    packet = _packet(
        clone, plan, message, rels, changed, args.onto, receipts, fingerprint
    )
    envelope = _envelope([packet])
    paths = "".join(f"{entry['path']}\n" for entry in packet["entries"])
    _check_envelope(receipts, envelope)
    _write(
        receipts,
        [
            ("pc-packet-single.json", _dump(packet)),
            ("pc-packet.json", _dump(envelope)),
            ("pc-packet-paths.txt", paths.encode("utf-8")),
        ],
    )
    return EXIT_OK


def _read_paths(path: Path) -> list[str]:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Bad("paths:unreadable") from exc
    rels: list[str] = []
    seen: set[str] = set()
    for line in text.replace("\r", "").split("\n"):
        rel = line.strip()
        if not rel:
            continue
        if not cb._contained(rel):
            raise Bad(f"paths:{rel}")
        if rel.casefold() in seen:
            raise Bad(f"duplicate:{rel}")
        seen.add(rel.casefold())
        rels.append(rel)
    if not rels:
        raise Bad("paths:empty")
    return rels


def cmd_one(args: argparse.Namespace) -> int:
    """``one``: one packet of the listed changed paths."""
    receipts = _receipts(Path(args.receipts))
    plan = _check_plan(args.plan)
    out = _out_name(args.out)
    rels = _read_paths(Path(args.paths_from))
    clone = _check_clone(Path(args.clone))
    message = _read_message(Path(args.message_file))
    changed = _changed(clone)
    for rel in rels:
        if rel not in changed:
            raise Bad(f"unchanged:{rel}")
    fingerprint = _fingerprint(clone.main)
    packet = _packet(
        clone, plan, message, rels, changed, args.onto, receipts, fingerprint
    )
    _write(receipts, [(f"{out}.json", _dump(packet))])
    return EXIT_OK


def _envelope(packets: Sequence[dict[str, Any]]) -> dict[str, Any]:
    first = packets[0]
    return {
        "schema": cb.BATCH_SCHEMA,
        "plan": first.get("plan"),
        "branch": first.get("branch"),
        "count": len(packets),
        "packets": list(packets),
    }


def _check_envelope(receipts: Path, envelope: dict[str, Any]) -> None:
    """Refuse an envelope that ``commit_batch._read_input(batch_ok=True)`` refuses."""
    handle, temp = tempfile.mkstemp(prefix=".pk-batch-", suffix=".json", dir=receipts)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(_dump(envelope))
        try:
            cb._read_input(Path(temp), batch_ok=True)
        except rp.Refusal as exc:
            code = (
                exc.detail
                if exc.reason == "packet_schema" and exc.detail
                else exc.reason
            )
            raise Bad(f"batch:{code}") from exc
    finally:
        Path(temp).unlink(missing_ok=True)


def _check_identity(packet: Mapping[str, Any]) -> None:
    """Refuse a packet that ``PK_IDENTITY`` refuses: a bad author, or an AI trailer.

    Raises:
        Bad: ``author`` when the author name is empty or the email is not a noreply
            address; ``trailer`` when the message holds a ``Co-Authored-By`` or
            ``Generated with`` line.
    """
    author = packet.get("author")
    if not isinstance(author, dict):
        raise Bad("author")
    names = cast(dict[str, Any], author)
    name = names.get("name")
    email = names.get("email")
    if (
        not isinstance(name, str)
        or not name
        or not isinstance(email, str)
        or not cb.NOREPLY_RE.match(email)
    ):
        raise Bad("author")
    message = packet.get("message")
    if not isinstance(message, str):
        raise Bad("packet:message")
    if TRAILER_RE.search(message) or cb.ATTRIBUTION_RE.search(message):
        raise Bad("trailer")


def cmd_wrap(args: argparse.Namespace) -> int:
    """``wrap``: the ``commit-batch/1`` envelope of the given packets, in the order given."""
    receipts = _receipts(Path(args.receipts))
    out = _out_name(args.out)
    packets: list[dict[str, Any]] = []
    for name in args.packets:
        try:
            value: object = json.loads(Path(name).read_bytes().decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise Bad(f"input:{Path(name).name}") from exc
        try:
            cb._parse_packet(value)
        except rp.Refusal as exc:
            raise Bad(f"packet:{exc.reason}") from exc
        packet = cast(dict[str, Any], value)
        _check_identity(packet)
        packets.append(packet)
    envelope = _envelope(packets)
    _check_envelope(receipts, envelope)
    _write(receipts, [(f"{out}.json", _dump(envelope))])
    return EXIT_OK


# ---------------------------------------------------------------- CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plan_packet.py", description=(__doc__ or "").split("\n", 1)[0]
    )
    verbs = parser.add_subparsers(dest="verb", required=True)

    pc = verbs.add_parser("pc", help="the plan packet of a clone")
    pc.add_argument("--clone", required=True, help="the scratch clone folder")
    pc.add_argument("--plan", required=True, help="the plan slug")
    pc.add_argument("--receipts", required=True, help="the output folder")
    pc.add_argument("--message-file", required=True, help="the commit message file")
    pc.add_argument(
        "--draft",
        action="store_true",
        help="no parked check; the review file is optional",
    )
    pc.add_argument(
        "--onto", default=None, help="the packet parent (default: the clone parent)"
    )

    one = verbs.add_parser("one", help="one packet of the listed changed paths")
    one.add_argument("--clone", required=True, help="the scratch clone folder")
    one.add_argument("--plan", required=True, help="the plan slug")
    one.add_argument("--receipts", required=True, help="the output folder")
    one.add_argument(
        "--paths-from", required=True, help="a file of paths, one per line"
    )
    one.add_argument("--message-file", required=True, help="the commit message file")
    one.add_argument("--out", required=True, help="the output name (<out>.json)")
    one.add_argument(
        "--onto", default=None, help="the packet parent (default: the clone parent)"
    )

    wrap = verbs.add_parser("wrap", help="the commit-batch/1 envelope of packets")
    wrap.add_argument("--receipts", required=True, help="the output folder")
    wrap.add_argument("--out", required=True, help="the output name (<out>.json)")
    wrap.add_argument("packets", nargs="+", help="the commit-packet/1 files, in order")
    return parser


VERBS: dict[str, Callable[[argparse.Namespace], int]] = {
    "pc": cmd_pc,
    "one": cmd_one,
    "wrap": cmd_wrap,
}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry; argparse exits 2 on a usage error."""
    args = _build_parser().parse_args(argv)
    try:
        return VERBS[args.verb](args)
    except Bad as exc:
        print(f"packet_bad:{exc.why}")
        return EXIT_BAD


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    sys.exit(main())
