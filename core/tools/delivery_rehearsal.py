"""Rehearse the delivery of a commit packet or a commit batch on its exact bytes (MEU-1070).

Usage::

    uv run python tools/delivery_rehearsal.py run --receipts <dir> --phase plan|exec|finalize
        [--main <dir>] [--precommit-python <exe>] [--registry <file>] <packet-or-batch>

The input is read with the reader of ``tools/commit_batch.py`` (``_read_input``; a batch only
with ``--phase exec``). For packet ``i`` of ``n`` the tool builds the tree that the land makes
(the packets' parent plus packets 1 to ``i``, each path with the packet's exact bytes) in the
scratch repository ``<receipts>/rh-repo``, which borrows the objects of ``--main`` and writes
nothing there. On that tree it runs:

1. the pre-commit hook set of the parent's ``.pre-commit-config.yaml`` (ruff, ruff-format,
   pyright, the temp-citation check, detect-secrets and the file checks) on packet ``i``'s own
   paths, with the tree's own sources first on ``PYTHONPATH`` (``HOOK_PATH``) and
   ``check-model-slugs`` skipped there;
2. ``check_model_slugs.py --project <rh-repo> --enforce --registry <file>`` (``SLUG_RUN``);
3. the secrets scan of the land against the ``.secrets.baseline`` of the parent
   (``PARENT_SCAN``), which reports paths only.

The first failure stops the run. ``<receipts>/rh-repo`` is removed first and at the end. The
last line is ``rehearse_ok packets=<n>`` (exit 0) or ``rehearse_fail:<i>:<reason>`` (exit 1;
``i`` is the 1-based packet number, ``0`` for a setup failure and ``input`` for a refused
input). A usage error exits 2. The logs are ``<receipts>/rh-<i>-hooks.txt`` and
``<receipts>/rh-<i>-slugs.txt``.

The child processes and the scan run through the module functions ``run_hooks``,
``run_slugs`` and ``scan_secrets`` (``RH_SEAMS``).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

if not __package__:
    # Script mode (``python tools/delivery_rehearsal.py``): the repository root holds ``tools``.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import commit_batch as cb  # noqa: E402

DEFAULT_PRECOMMIT_PYTHON = sys.executable
PRECOMMIT_ENV = "{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON"
PRECOMMIT_CONFIG = ".pre-commit-config.yaml"
SLUG_HOOK = "check-model-slugs"
TREE_DIR = "rh-repo"
BUILD_INDEX = "rh-build.index"
CONFIG_COPY = "rh-precommit-config.yaml"
BRANCH = "rehearse"
GIT_CONFIG = ("-c", "core.longpaths=true", "-c", "core.autocrlf=false")
#: The ``.git/info/attributes`` of ``RH_TREE``: no checkout conversion of any path.
NO_CONVERSION = b"* -text -eol -filter -ident -working-tree-encoding\n"
#: Folders whose changes are tool caches, not changes that a hook made to the tree.
CACHE_PARTS = frozenset(
    {"__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache", "node_modules"}
)
_FAILED_LINE = re.compile(r"^(?P<name>.+?)\.{3,}\s*Failed\s*$")
_HOOK_ID = re.compile(r"^- hook id:\s*(?P<id>\S+)\s*$")


class RehearseFail(Exception):
    """A failure of the run: ``rehearse_fail:<where>:<reason>``."""

    def __init__(self, where: int | str, *reasons: str) -> None:
        super().__init__(",".join(reasons))
        self.where = where
        self.reasons = reasons or ("unknown",)

    def tokens(self) -> list[str]:
        """The output tokens, one per reason."""
        return [f"rehearse_fail:{self.where}:{reason}" for reason in self.reasons]


# ---- RH_SEAMS: each child process and the scan run through these functions.


def run_hooks(
    python: str,
    repo: Path,
    paths: list[str],
    env: dict[str, str],
    log: Path,
    config: Path,
) -> int:
    """Run ``<python> -m pre_commit run --config <config> --files <paths>`` in ``repo``.

    The output goes to ``log``; the result is the exit code.
    """
    with log.open("wb") as handle:
        done = subprocess.run(  # noqa: S603 - fixed argv
            [
                python,
                "-m",
                "pre_commit",
                "run",
                "--config",
                str(config),
                "--files",
                *paths,
            ],
            cwd=repo,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return done.returncode


def run_slugs(
    script: Path, repo: Path, registry: Path, env: dict[str, str], log: Path
) -> int:
    """Run the model-slug check on the tree ``repo``; the output goes to ``log``."""
    with log.open("wb") as handle:
        done = subprocess.run(  # noqa: S603 - fixed argv
            [
                sys.executable,
                str(script),
                "--project",
                str(repo),
                "--enforce",
                "--registry",
                str(registry),
            ],
            cwd=repo,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return done.returncode


def scan_secrets(
    main: Path, files: dict[str, bytes], parent: str, scratch_root: Path
) -> list[str]:
    """The paths of ``files`` with a secret that the ``.secrets.baseline`` of ``parent`` lacks.

    This is the scan of the land (``commit_batch.secret_findings``); it raises
    ``rp.Refusal`` (``secret_scan`` or ``containment``) when it cannot scan.
    """
    return cb.secret_findings(main, files, parent, scratch_root=scratch_root)


# ---- Setup.


def precommit_python(argument: str | None) -> str:
    """``--precommit-python``, else ``{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON``, else the host default."""
    chosen = argument or os.environ.get(PRECOMMIT_ENV, "") or DEFAULT_PRECOMMIT_PYTHON
    if not Path(chosen).is_file():
        raise RehearseFail(0, "precommit_python")
    return chosen


def slug_setup(main: Path, registry: str | None) -> tuple[Path, Path]:
    """The slug script and the registry; ``model_slugs_setup`` when one is missing.

    The registry home follows the exclusive order of ``registry_homes`` in
    ``.agent/tools/check_model_slugs.py``: a ``--registry`` file names its folder as the
    home; else ``AGENT_MODEL_REGISTRY`` (a ``.json``, ``.yaml`` or ``.yml`` file names its
    folder, and a ``.json`` file is the registry; any other value is the home); else
    ``AGENT_MODEL_REGISTRY_HOME``; else the ``.agent`` folder of ``USERPROFILE`` (else
    ``HOME``). The script is ``<home>/tools/check_model_slugs.py`` and the registry is the
    named file or ``<home>/model-registry.json``. A configured home or file that is missing
    is ``model_slugs_setup``; no later step is tried. ``main`` is kept for the call form
    only: a sibling ``main.parent / ".agent"`` is never searched.
    """
    del main
    chosen: Path | None = None
    if registry:
        chosen = Path(registry)
        home = chosen.parent
    else:
        configured = os.environ.get("AGENT_MODEL_REGISTRY", "")
        shared = os.environ.get("AGENT_MODEL_REGISTRY_HOME", "")
        user = os.environ.get("USERPROFILE", "") or os.environ.get("HOME", "")
        if configured:
            path = Path(configured)
            suffix = path.suffix.lower()
            if suffix in {".json", ".yaml", ".yml"}:
                home = path.parent
                if suffix == ".json":
                    chosen = path
            else:
                home = path
        elif shared:
            home = Path(shared)
        elif user:
            home = Path(user) / ".agent"
        else:
            raise RehearseFail(0, "model_slugs_setup")
    script = home / "tools" / "check_model_slugs.py"
    # The compiled registry: ``check_model_slugs.py --registry`` reads it with
    # ``resolve_model.load_compiled`` (JSON), not the YAML source.
    if chosen is None:
        chosen = home / "model-registry.json"
    if not script.is_file() or not chosen.is_file():
        raise RehearseFail(0, "model_slugs_setup")
    return script, chosen


def clean_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The process environment without git variables and ``VIRTUAL_ENV``, plus ``extra``."""
    out = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("GIT_") and key.upper() != "VIRTUAL_ENV"
    }
    out["GIT_TERMINAL_PROMPT"] = "0"
    out.update(extra or {})
    return out


def hook_env(tree: Path, main: Path) -> dict[str, str]:
    """``HOOK_PATH``: the tree's ``packages/*/src``, then the tree, then ``--main``."""
    sources = [
        str(path) for path in sorted(tree.glob("packages/*/src")) if path.is_dir()
    ]
    return clean_env(
        {
            "PYTHONPATH": os.pathsep.join([*sources, str(tree), str(main)]),
            "UV_PROJECT_ENVIRONMENT": str(main / ".venv"),
            "UV_NO_SYNC": "1",
            "SKIP": SLUG_HOOK,
        }
    )


def remove_tree(path: Path) -> None:
    """Remove a scratch folder; read-only files (git objects) get the write bit first."""
    if not path.exists() and not path.is_symlink():
        return

    def writable(func: Callable[[str], object], name: str, _exc: object) -> None:
        os.chmod(name, stat.S_IWRITE | stat.S_IREAD)
        func(name)

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, onexc=writable)
    else:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()


# ---- RH_TREE.


class Tree:
    """The scratch repository ``<receipts>/rh-repo`` on the objects of ``--main``."""

    def __init__(self, receipts: Path, main: Path, parent: str) -> None:
        self.receipts = receipts
        self.main = main
        self.parent = parent
        self.path = receipts / TREE_DIR
        self.index = receipts / BUILD_INDEX

    def git(
        self,
        *args: str,
        data: bytes | None = None,
        index: bool = False,
        cwd: Path | None = None,
    ) -> str:
        """Run git; a nonzero exit raises ``RehearseFail`` with ``git_<verb>``."""
        extra = {"GIT_INDEX_FILE": str(self.index)} if index else None
        done = subprocess.run(  # noqa: S603 - fixed argv
            ["git", *GIT_CONFIG, *args],
            cwd=cwd or self.path,
            input=data,
            capture_output=True,
            env=clean_env(extra),
            check=False,
        )
        if done.returncode != 0:
            raise RehearseFail(0, f"git_{args[0]}")
        return done.stdout.decode("utf-8", "replace")

    def create(self) -> None:
        """A fresh repository whose ``HEAD`` is the parent, on the objects of ``--main``."""
        try:
            objects = self.git(
                "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=self.main
            ).strip()
        except RehearseFail:
            raise RehearseFail(0, "main") from None
        try:
            self.git("cat-file", "-e", f"{self.parent}^{{commit}}", cwd=self.main)
        except RehearseFail:
            raise RehearseFail(0, "parent") from None
        self.path.mkdir(parents=True)
        self.git("init", "-q", "-b", BRANCH, cwd=self.path)
        alternates = self.path / ".git" / "objects" / "info" / "alternates"
        alternates.write_bytes((Path(objects) / "objects").as_posix().encode() + b"\n")
        # The info attributes outrank each .gitattributes of the tree, so the checkout writes
        # each blob's exact bytes: no end-of-line, filter, ident or encoding change (R1-F3).
        attributes = self.path / ".git" / "info" / "attributes"
        attributes.parent.mkdir(parents=True, exist_ok=True)
        attributes.write_bytes(NO_CONVERSION)
        self.git("update-ref", f"refs/heads/{BRANCH}", self.parent)

    def parent_blob(self, rel: str) -> bytes | None:
        """The bytes of ``rel`` in the parent commit, or None when it is absent."""
        done = subprocess.run(  # noqa: S603 - fixed argv
            ["git", *GIT_CONFIG, "cat-file", "blob", f"{self.parent}:{rel}"],
            cwd=self.path,
            capture_output=True,
            env=clean_env(),
            check=False,
        )
        return done.stdout if done.returncode == 0 else None

    def check_out(self, packets: Sequence[cb.Packet]) -> None:
        """Make the index and the work tree the parent plus ``packets`` in order."""
        self.index.unlink(missing_ok=True)
        try:
            self.git("read-tree", self.parent, index=True)
            for packet in packets:
                records: list[str] = []
                for rel, (mode, data) in packet.files.items():
                    oid = self.git(
                        "hash-object", "-w", "--no-filters", "--stdin", data=data
                    ).strip()
                    records.append(f"{mode} {oid}\t{rel}\0")
                records.extend(f"0 {cb.ZERO_OID}\t{rel}\0" for rel in packet.deletes)
                if records:
                    self.git(
                        "update-index",
                        "-z",
                        "--index-info",
                        data="".join(records).encode("utf-8"),
                        index=True,
                    )
            tree = self.git("write-tree", index=True).strip()
        finally:
            self.index.unlink(missing_ok=True)
        self.git("read-tree", "--reset", "-u", tree)
        self.git("clean", "-fdxq")

    def changed(self) -> list[str]:
        """The paths that differ from the index (changed or new), tool caches left out."""
        out = self.git("status", "--porcelain=v1", "-z", "-uall")
        paths: list[str] = []
        for record in out.split("\0"):
            if len(record) < 4:
                continue
            code, rel = record[:2], record[3:]
            if code[1] == " " and code != "??":
                continue
            if CACHE_PARTS & set(rel.split("/")):
                continue
            paths.append(rel)
        return sorted(set(paths))


def failed_hooks(log: str) -> list[str]:
    """The ids of the hooks that a pre-commit log marks ``Failed`` (the name when no id)."""
    ids: list[str] = []
    pending: str | None = None
    for raw in log.splitlines():
        line = raw.strip()
        failed = _FAILED_LINE.match(line)
        if failed:
            if pending is not None:
                ids.append(pending)
            pending = failed.group("name").strip().replace(" ", "-").casefold()
            continue
        hook_id = _HOOK_ID.match(line)
        if hook_id and pending is not None:
            ids.append(hook_id.group("id"))
            pending = None
    if pending is not None:
        ids.append(pending)
    return list(dict.fromkeys(ids))


# ---- The run.


def rehearse(
    packets: Sequence[cb.Packet],
    receipts: Path,
    main: Path,
    python: str,
    script: Path,
    registry: Path,
) -> int:
    """Rehearse each packet in order; the number of packets, or ``RehearseFail``."""
    tree = Tree(receipts, main, packets[0].parent)
    try:
        remove_tree(tree.path)
    except OSError:
        raise RehearseFail(0, "stale_tree") from None
    try:
        tree.create()
        config_bytes = tree.parent_blob(PRECOMMIT_CONFIG)
        if config_bytes is None:
            raise RehearseFail(0, "precommit_config")
        config = receipts / CONFIG_COPY
        config.write_bytes(config_bytes)
        for number, packet in enumerate(packets, start=1):
            try:
                tree.check_out(packets[:number])
            except RehearseFail as fail:
                raise RehearseFail(number, *fail.reasons) from None
            env = hook_env(tree.path, main)
            paths = list(packet.files)
            log = receipts / f"rh-{number}-hooks.txt"
            code = run_hooks(python, tree.path, paths, env, log, config) if paths else 0
            reasons: list[str] = []
            if code != 0:
                hooks = failed_hooks(log.read_text(encoding="utf-8", errors="replace"))
                reasons.extend(f"hook:{hook}" for hook in hooks or [f"exit_{code}"])
            reasons.extend(f"hook_changed:{rel}" for rel in tree.changed())
            print(f"packet {number} paths={len(paths)} hooks_exit={code}")
            if reasons:
                raise RehearseFail(number, *reasons)
            slug_log = receipts / f"rh-{number}-slugs.txt"
            if run_slugs(script, tree.path, registry, env, slug_log) != 0:
                raise RehearseFail(number, "model_slugs")
            files = {rel: data for rel, (_mode, data) in packet.files.items()}
            try:
                found = scan_secrets(main, files, packet.parent, receipts)
            except cb.rp.Refusal as refusal:
                raise RehearseFail(number, f"secret_scan:{refusal.reason}") from None
            if found:
                raise RehearseFail(
                    number, *(f"secret_parent_baseline:{rel}" for rel in sorted(found))
                )
        return len(packets)
    finally:
        try:
            remove_tree(tree.path)
        except OSError:
            print(f"rehearse_note:tree_left:{tree.path.as_posix()}")


def run_command(args: argparse.Namespace) -> int:
    """The ``run`` verb."""
    receipts = Path(args.receipts)
    main = Path(args.main) if args.main else Path(__file__).resolve().parent.parent
    try:
        packets, _batch = cb._read_input(  # pyright: ignore[reportPrivateUsage]
            Path(args.input), batch_ok=(args.phase == "exec")
        )
    except cb.rp.Refusal as refusal:
        # A schema refusal names its rule in the detail (``batch_phase``, ``packet_file``);
        # the detail of every other refusal can hold a path or text, so only the code shows.
        schema = refusal.reason == "packet_schema" and refusal.detail
        print(f"rehearse_fail:input:{refusal.detail if schema else refusal.reason}")
        return 1
    try:
        python = precommit_python(args.precommit_python)
        script, registry = slug_setup(main, args.registry)
        receipts.mkdir(parents=True, exist_ok=True)
        count = rehearse(packets, receipts, main, python, script, registry)
    except RehearseFail as fail:
        for token in fail.tokens():
            print(token)
        return 1
    except OSError as exc:
        print(f"rehearse_fail:0:os_error:{type(exc).__name__}")
        return 1
    print(f"rehearse_ok packets={count}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="delivery_rehearsal.py", description=(__doc__ or "").split("\n", 1)[0]
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    run = verbs.add_parser("run", help="rehearse one packet or batch")
    run.add_argument(
        "--receipts", required=True, help="the receipts folder (made when absent)"
    )
    run.add_argument(
        "--phase",
        required=True,
        choices=("plan", "exec", "finalize"),
        help="the land phase",
    )
    run.add_argument(
        "--main",
        default=None,
        help="the repository (default: the one that holds the tool)",
    )
    run.add_argument(
        "--precommit-python", default=None, help="the Python of pre-commit"
    )
    run.add_argument(
        "--registry", default=None, help="the model registry of the slug check"
    )
    run.add_argument("input", help="the commit-packet/1 or commit-batch/1 file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry; argparse exits 2 on a usage error."""
    args = _build_parser().parse_args(argv)
    return run_command(args)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    sys.exit(main())
