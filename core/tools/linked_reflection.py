"""Pick the reflections that are linked to one plan (LINKED_PICK).

Usage::

    python tools/linked_reflection.py pick --plan <plan dir> [--repo <root>]
    python tools/linked_reflection.py pick --slug <slug> [--meu <id>]... [--grouping <file>]
        [--repo <root>]

The tool reads the frontmatter of each ``docs/execution/reflections/*-reflection.md``
file under ``<root>`` (default: the current folder). It never reads a file time, so
``TEMPLATE.md``, ``EXAMPLE-v3.md`` and the other files without the ``-reflection.md``
suffix never print.

A reflection links to the plan by the first key that applies (``LINK_ORDER``):

1. ``key=plan``: its ``project`` is the slug, or its ``plan_source`` is in the plan folder.
2. ``key=meu``: it shares one or more ids with the plan's ``meus``.
3. ``key=grouping``: the plan that its ``plan_source`` names has the same
   ``grouping_source`` as the plan.

The rank is the key in that order, then more shared ids first for ``key=meu``, then the
frontmatter ``date`` descending, then the file name ascending.

With ``--plan``, the slug is the name of the plan folder, and the ``meus`` and the
``grouping_source`` come from the frontmatter of ``<plan dir>/implementation-plan.md``
(also its ``project``). With ``--slug``, the ids come from ``--meu`` and the grouping file
from ``--grouping``; the plan folder is ``docs/execution/plans/<slug>``.

Output: one ``skipped <path> <reason>`` line for each reflection with bad frontmatter,
then at most ``LINK_CAP`` lines ``linked <path> key=<plan|meu|grouping> overlap=<n>`` and
``linked_count <n>``, or the one line ``linked_none``. ``overlap`` is the count of shared
MEU ids. Exit 0. A bad argument prints ``linked_bad:<reason>`` and exits 2.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import NoReturn

import yaml

LINK_CAP = 3
REFLECTIONS_REL = Path("docs") / "execution" / "reflections"
PLANS_REL = Path("docs") / "execution" / "plans"
REFLECTION_GLOB = "*-reflection.md"
PLAN_FILE = "implementation-plan.md"
SLUG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")
MEU_RE = re.compile(r"^MEU-\d+$")
KEY_RANK = {"plan": 0, "meu": 1, "grouping": 2}


class FrontmatterError(Exception):
    """The frontmatter of a file cannot be read; the message is the reason token."""


@dataclass(frozen=True)
class Target:
    """The plan that the reflections link to."""

    slugs: frozenset[str]
    plan_dir: str
    meus: frozenset[str]
    grouping: str | None


@dataclass(frozen=True)
class Reflection:
    """The frontmatter fields of one reflection that the rank reads."""

    path: str
    name: str
    day: date
    project: str | None
    meus: frozenset[str]
    plan_source: str | None


@dataclass(frozen=True)
class Link:
    """One linked reflection with its key and its count of shared MEU ids."""

    reflection: Reflection
    key: str
    overlap: int

    def sort_key(self) -> tuple[int, int, int, str]:
        """Return the ``LINK_ORDER`` sort key (lower sorts first)."""
        shared = -self.overlap if self.key == "meu" else 0
        return (KEY_RANK[self.key], shared, -self.reflection.day.toordinal(), self.reflection.name)

    def line(self) -> str:
        """Return the output line of this link."""
        return f"linked {self.reflection.path} key={self.key} overlap={self.overlap}"


class _Parser(argparse.ArgumentParser):
    """An argument parser that prints ``linked_bad:<reason>`` and exits 2."""

    def error(self, message: str) -> NoReturn:
        """Print the refusal token for a bad argument and exit 2."""
        reason = re.sub(r"\s+", "_", message.strip())
        print(f"linked_bad:args:{reason}", file=sys.stderr)
        raise SystemExit(2)


def norm_path(text: str) -> str:
    """Return ``text`` as a relative ``/`` path with no ``./`` prefix and no end slash."""
    value = text.strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value.rstrip("/")


def read_frontmatter(path: Path) -> dict[str, object]:
    """Return the frontmatter mapping of ``path``; raise ``FrontmatterError`` with a reason."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise FrontmatterError("unreadable") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FrontmatterError("bad_encoding") from exc
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        raise FrontmatterError("no_frontmatter")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration as exc:
        raise FrontmatterError("unclosed_frontmatter") from exc
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise FrontmatterError("bad_yaml") from exc
    if not isinstance(data, dict):
        raise FrontmatterError("not_a_mapping")
    return {str(k): v for k, v in data.items()}


def text_field(data: dict[str, object], key: str) -> str | None:
    """Return the string value of ``key``, or None when it is absent or empty."""
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise FrontmatterError(f"bad_{key}")
    value = value.strip()
    return value or None


def meu_field(data: dict[str, object]) -> frozenset[str]:
    """Return the ``meus`` ids of ``data`` (a list of strings, or absent)."""
    value = data.get("meus")
    if value is None:
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise FrontmatterError("bad_meus")
    return frozenset(v.strip() for v in value if v.strip())


def date_field(data: dict[str, object]) -> date:
    """Return the frontmatter ``date`` as a date (an ISO string or a YAML date)."""
    value = data.get("date")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise FrontmatterError("bad_date") from exc
    raise FrontmatterError("no_date")


def rel_text(path: Path, root: Path) -> str:
    """Return ``path`` relative to ``root`` in the ``/`` form (absolute when outside)."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def load_reflection(path: Path, root: Path) -> Reflection:
    """Read the rank fields of one reflection; raise ``FrontmatterError`` with a reason."""
    data = read_frontmatter(path)
    return Reflection(
        path=rel_text(path, root),
        name=path.name,
        day=date_field(data),
        project=text_field(data, "project"),
        meus=meu_field(data),
        plan_source=text_field(data, "plan_source"),
    )


class GroupingCache:
    """The ``grouping_source`` of each plan file that a reflection names, read once."""

    def __init__(self, root: Path) -> None:
        """Keep ``root``; each plan file path is relative to it."""
        self._root = root
        self._seen: dict[str, str | None] = {}

    def grouping_of(self, plan_source: str) -> str | None:
        """Return the normalized ``grouping_source`` of the plan file, or None."""
        rel = norm_path(plan_source)
        if rel not in self._seen:
            self._seen[rel] = self._read(rel)
        return self._seen[rel]

    def _read(self, rel: str) -> str | None:
        path = self._root / rel
        if not path.is_file():
            return None
        try:
            value = text_field(read_frontmatter(path), "grouping_source")
        except FrontmatterError:
            return None
        return norm_path(value) if value else None


def link_of(item: Reflection, target: Target, groups: GroupingCache) -> Link | None:
    """Return the link of one reflection to ``target`` by ``LINK_ORDER``, or None."""
    overlap = len(item.meus & target.meus)
    source = norm_path(item.plan_source) if item.plan_source else None
    in_plan = source is not None and source.rsplit("/", 1)[0] == target.plan_dir
    if (item.project is not None and item.project in target.slugs) or in_plan:
        return Link(item, "plan", overlap)
    if overlap:
        return Link(item, "meu", overlap)
    if target.grouping and source and groups.grouping_of(source) == target.grouping:
        return Link(item, "grouping", overlap)
    return None


def pick(root: Path, target: Target) -> tuple[list[Link], list[str]]:
    """Return the ranked links (at most ``LINK_CAP``) and the ``skipped`` lines."""
    folder = root / REFLECTIONS_REL
    skipped: list[str] = []
    links: list[Link] = []
    groups = GroupingCache(root)
    for path in sorted(folder.glob(REFLECTION_GLOB), key=lambda p: p.name):
        if not path.is_file():
            continue
        try:
            item = load_reflection(path, root)
        except FrontmatterError as exc:
            skipped.append(f"skipped {rel_text(path, root)} {exc}")
            continue
        link = link_of(item, target, groups)
        if link is not None:
            links.append(link)
    links.sort(key=Link.sort_key)
    return links[:LINK_CAP], skipped


def bad(reason: str) -> int:
    """Print the refusal token of a bad argument and return 2."""
    print(f"linked_bad:{reason}", file=sys.stderr)
    return 2


def target_from_plan(root: Path, plan_arg: str) -> Target | str:
    """Build the target from a plan folder, or return the refusal reason."""
    plan = Path(plan_arg)
    if not plan.is_absolute():
        plan = root / plan
    if not plan.is_dir():
        return "plan_not_a_folder"
    plan_file = plan / PLAN_FILE
    if not plan_file.is_file():
        return "plan_file_missing"
    try:
        data = read_frontmatter(plan_file)
        project = text_field(data, "project")
        meus = meu_field(data)
        grouping = text_field(data, "grouping_source")
    except FrontmatterError as exc:
        return f"plan_frontmatter:{exc}"
    slugs = {plan.name} | ({project} if project else set())
    return Target(
        slugs=frozenset(slugs),
        plan_dir=norm_path(rel_text(plan, root)),
        meus=meus,
        grouping=norm_path(grouping) if grouping else None,
    )


def target_from_slug(
    root: Path, slug: str, meus: Sequence[str], grouping: str | None
) -> Target | str:
    """Build the target from ``--slug``, ``--meu`` and ``--grouping``, or return the reason."""
    if not SLUG_RE.fullmatch(slug):
        return "bad_slug"
    for meu in meus:
        if not MEU_RE.fullmatch(meu):
            return f"bad_meu:{meu}"
    group: str | None = None
    if grouping is not None:
        path = Path(grouping)
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            return "grouping_not_a_file"
        group = norm_path(rel_text(path, root))
    return Target(
        slugs=frozenset({slug}),
        plan_dir=(PLANS_REL / slug).as_posix(),
        meus=frozenset(meus),
        grouping=group,
    )


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line; a bad argument exits 2."""
    parser = _Parser(prog="linked_reflection.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="verb", required=True, parser_class=_Parser)
    p_pick = sub.add_parser("pick", help="print the reflections linked to one plan")
    p_pick.add_argument("--repo", required=True, help="the repository root")
    p_pick.add_argument("--plan", help="the plan folder")
    p_pick.add_argument("--slug", help="the plan slug, when there is no plan folder yet")
    p_pick.add_argument("--meu", action="append", default=[], help="a MEU id of the plan")
    p_pick.add_argument("--grouping", help="the grouping file of the plan")
    return parser.parse_args(list(argv))


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; return the exit code."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.repo)
    if not root.is_dir():
        return bad("repo_not_a_folder")
    if (args.plan is None) == (args.slug is None):
        return bad("need_plan_or_slug")
    if args.plan is not None and (args.meu or args.grouping is not None):
        return bad("plan_takes_no_meu_or_grouping")
    if args.plan is not None:
        target = target_from_plan(root, args.plan)
    else:
        target = target_from_slug(root, args.slug, args.meu, args.grouping)
    if isinstance(target, str):
        return bad(target)
    links, skipped = pick(root, target)
    for line in skipped:
        print(line)
    if not links:
        print("linked_none")
        return 0
    for link in links:
        print(link.line())
    print(f"linked_count {len(links)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
