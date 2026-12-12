"""MEU-1071: the plan packet builder ``tools/plan_packet.py`` (``pc``, ``one``, ``wrap``).

Plan ``2026-12-08-a10-plan-precheck``, AC-1071.1 to AC-1071.7 and AC-1071.9 (AC-1071.8 is in
``test_plan_check_docs.py``). Each test makes a fixture main repository under ``tmp_path`` with
one base commit (a valid ``meu-status.yaml`` from the golden fixture, its rendered
``BUILD_PLAN.md`` and ``meu-registry.md``, a temp-citation baseline, a ``text=auto``
attribute, an executable script and a shared doc) and a scratch clone of it (``git clone
--shared``, a detached ``HEAD`` at the base commit and a ``scratch-clone/1`` marker). The git
global config is a fixture file and the system config is off. The tool runs in-process. No test
reads or writes the live clones root, the live receipts root or the live registry files.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from tools import check_temp_citations as ctc
from tools import commit_batch as cb
from tools import run_parameters as rp
from tools.meu_status import model, render

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "plan_packet.py"
MODULE = "a10t_plan_packet"
GOLDEN = ROOT / "tools" / "tests" / "fixtures" / "golden_meu_status.yaml"
SLUG = "2026-12-08-a10t-fixture"
NOREPLY = "1+a10t@users.noreply.github.com"
SIGNING_KEY = "a10t-signing-key"
SSOT = ".agent/context/meu-status.yaml"
REGISTRY = ".agent/context/meu-registry.md"
BUILD_PLAN = "docs/BUILD_PLAN.md"
TCB = "tools/temp_citation_baseline.json"
SHARED = "docs/shared.md"
SCRIPT = "tools/run.sh"
PLAN_DIR = f"docs/execution/plans/{SLUG}"
REVIEW = f".agent/context/handoffs/{SLUG}-plan-critical-review.md"
OK_RE = re.compile(r"^packet_ok (\S+) sha256=([0-9a-f]{64})$")
PARKED = '---\nstatus: "approved"\nstop_gate: "released:human-gate"\n---\n'
DRAFT = '---\nstatus: "draft"\nstop_gate: ""\n---\n'
# Built from parts, so this file holds no trailer line of its own.
CO_AUTHOR = "Co-" + "Authored-By: a10t <a10t@example.invalid>"
GENERATED = "Generated " + "with a10t-tool"
SHARED_LINES = [f"shared line {number}" for number in range(1, 11)]


def _load_tool() -> ModuleType:
    """Load the tool module from its file (a missing file raises FileNotFoundError)."""
    spec = importlib.util.spec_from_file_location(MODULE, TOOL)
    assert spec is not None and spec.loader is not None, f"cannot load {TOOL}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(MODULE, None)
        raise
    return module


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=True,
    )
    return done.stdout.decode("utf-8").strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(
        repo, "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", message
    )
    return _git(repo, "rev-parse", "HEAD")


def _doc(region_names: tuple[str, ...], title: str) -> str:
    parts = [f"# {title}", "", "Head text of the fixture doc.", ""]
    for region in region_names:
        parts += [render._begin(region), render._end(region), ""]
    parts += ["Tail text of the fixture doc.", ""]
    return "\n".join(parts)


def _write_ssot(root: Path, data: dict[str, Any]) -> None:
    """Write ``data`` as the SSOT of ``root`` and render its two docs, as the routes do."""
    model.refresh_band_ranges(data)
    model.validate_strict(data)
    (root / SSOT).write_bytes(model.canonical_bytes(data))
    build_plan = (root / BUILD_PLAN).read_text(encoding="utf-8")
    build_plan = render.replace_region(
        build_plan, "phase-tracker", render.render_phase_tracker(data)
    )
    build_plan = render.replace_region(
        build_plan, "summary", render.render_summary(data)
    )
    (root / BUILD_PLAN).write_bytes(build_plan.replace("\r\n", "\n").encode("utf-8"))
    registry = (root / REGISTRY).read_text(encoding="utf-8")
    registry = render.replace_region(
        registry, "registry", render.render_registry_block(data)
    )
    (root / REGISTRY).write_bytes(registry.replace("\r\n", "\n").encode("utf-8"))


def _read_ssot(root: Path) -> dict[str, Any]:
    value = yaml.safe_load((root / SSOT).read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _edit_ssot(root: Path, change: Callable[[dict[str, Any]], None]) -> None:
    data = _read_ssot(root)
    change(data)
    _write_ssot(root, data)


def _add_meu(row_key: str, description: str) -> Callable[[dict[str, Any]], None]:
    def change(data: dict[str, Any]) -> None:
        first = dict(data["meus"][0])
        first.update(
            row_key=row_key,
            id=row_key,
            slug=row_key.lower(),
            description=description,
            status="pending",
            status_labels={"registry": "⬜ pending", "build_plan": "⬜"},
            execution_plan=None,
        )
        data["meus"].append(first)

    return change


def _describe(row_key: str, text: str) -> Callable[[dict[str, Any]], None]:
    def change(data: dict[str, Any]) -> None:
        for meu in data["meus"]:
            if meu["row_key"] == row_key:
                meu["description"] = text

    return change


def _set_lines(path: Path, changes: dict[int, str]) -> None:
    lines = path.read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    for number, text in changes.items():
        lines[number - 1] = text
    path.write_bytes("\n".join(lines).encode("utf-8"))


def _add_keys(path: Path, keys: dict[str, int]) -> None:
    counts = json.loads(path.read_bytes().decode("utf-8"))
    counts.update(keys)
    path.write_bytes(ctc.canonical_baseline_bytes(counts))


@dataclass
class Fixture:
    """The fixture main repository, its scratch clone and the folders of one run."""

    main: Path
    clone: Path
    parent: str
    receipts: Path
    message: Path

    def message_file(self, text: str, name: str = "message.txt") -> Path:
        path = self.message.parent / name
        path.write_bytes(text.encode("utf-8"))
        return path

    def paths_file(self, rels: list[str], name: str = "paths.txt") -> Path:
        path = self.message.parent / name
        path.write_bytes("".join(f"{rel}\n" for rel in rels).encode("utf-8"))
        return path


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    config = tmp_path / "a10t-gitconfig"
    config.write_text(
        "[core]\n\tautocrlf = false\n\teol = lf\n"
        "[init]\n\tdefaultBranch = main\n"
        "[user]\n\tname = a10t\n\temail = a10t@example.invalid\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    main = tmp_path / "main"
    main.mkdir()
    _git(tmp_path, "init", "-q", str(main))
    for key, value in (
        ("user.name", "a10t-main"),
        ("user.email", NOREPLY),
        ("user.signingkey", SIGNING_KEY),
        ("gpg.format", "openpgp"),
        ("commit.gpgsign", "false"),
    ):
        _git(main, "config", key, value)
    files = {
        ".gitattributes": "* text=auto\n",
        BUILD_PLAN: _doc(("phase-tracker", "summary"), "Build Plan"),
        REGISTRY: _doc(("registry",), "MEU Registry"),
        SHARED: "\n".join(SHARED_LINES) + "\n",
        SCRIPT: "#!/bin/sh\necho a10t\n",
    }
    for rel, text in files.items():
        target = main / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    (main / TCB).write_bytes(ctc.canonical_baseline_bytes({"docs/base.md": 1}))
    golden = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    _write_ssot(main, golden)
    _git(main, "add", "-A")
    _git(main, "update-index", "--chmod=+x", SCRIPT)
    parent = _commit(main, "a10t base")
    clone = tmp_path / "clones" / "a10t"
    _git(tmp_path, "clone", "-q", "--shared", "--no-checkout", str(main), str(clone))
    _git(clone, "checkout", "-q", "--detach", parent)
    _git(clone, "config", "user.name", "a10t")
    _git(clone, "config", "user.email", NOREPLY)
    (clone / ".git" / "scratch-clone.json").write_text(
        json.dumps({"schema": "scratch-clone/1", "parent": parent, "main": str(main)}),
        encoding="utf-8",
    )
    inputs = tmp_path / "a10t-inputs"
    inputs.mkdir()
    message = inputs / "message.txt"
    message.write_bytes(b"docs(plan): a10t fixture plan\n\nThe fixture body.\n")
    return Fixture(
        main=main,
        clone=clone,
        parent=parent,
        receipts=tmp_path / "a10t-receipts",
        message=message,
    )


@pytest.fixture
def tool() -> ModuleType:
    return _load_tool()


def _run(
    tool: ModuleType, capsys: pytest.CaptureFixture[str], *argv: str
) -> tuple[int, list[str]]:
    code = tool.main(list(argv))
    return code, capsys.readouterr().out.splitlines()


def _written(lines: list[str]) -> dict[str, bytes]:
    """The files of the ``packet_ok`` lines by name; each sha256 must match its bytes."""
    found: dict[str, bytes] = {}
    for line in lines:
        match = OK_RE.match(line)
        assert match is not None, f"not a packet_ok line: {line!r}"
        data = Path(match.group(1)).read_bytes()
        assert hashlib.sha256(data).hexdigest() == match.group(2), line
        found[Path(match.group(1)).name] = data
    return found


def _entries(packet: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["path"]: entry for entry in packet["entries"]}


def _data(entry: dict[str, Any]) -> bytes:
    return base64.b64decode(entry["data"])


def _files(path: Path) -> list[str]:
    if not path.exists():
        return []
    return sorted(item.relative_to(path).as_posix() for item in path.rglob("*"))


def _snapshot(clone: Path) -> tuple[str, dict[str, str]]:
    """The clone's status and the sha256 of each file outside ``.git``."""
    status = _git(
        clone, "status", "--porcelain=v1", "--untracked-files=all", "--ignored"
    )
    digests = {
        item.relative_to(clone).as_posix(): hashlib.sha256(
            item.read_bytes()
        ).hexdigest()
        for item in clone.rglob("*")
        if item.is_file() and ".git" not in item.relative_to(clone).parts
    }
    return status, digests


def _plan_files(fx: Fixture, front: str, review: bool) -> None:
    folder = fx.clone / PLAN_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "implementation-plan.md").write_bytes(f"{front}# Plan\n".encode())
    (folder / "task.md").write_bytes(f"{front}# Task\n".encode())
    if review:
        target = fx.clone / REVIEW
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"# Review\n")


def _pc(
    tool: ModuleType, capsys: pytest.CaptureFixture[str], fx: Fixture, *extra: str
) -> tuple[int, list[str]]:
    return _run(
        tool,
        capsys,
        "pc",
        "--clone",
        str(fx.clone),
        "--plan",
        SLUG,
        "--receipts",
        str(fx.receipts),
        "--message-file",
        str(fx.message),
        *extra,
    )


def _one(
    tool: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fx: Fixture,
    rels: list[str],
    out: str,
    *extra: str,
    message: Path | None = None,
) -> tuple[int, list[str]]:
    return _run(
        tool,
        capsys,
        "one",
        "--clone",
        str(fx.clone),
        "--plan",
        SLUG,
        "--receipts",
        str(fx.receipts),
        "--paths-from",
        str(fx.paths_file(rels, f"{out}-paths.txt")),
        "--message-file",
        str(message or fx.message),
        "--out",
        out,
        *extra,
    )


# ---------------------------------------------------------------- AC-1071.1


def test_f2p_1071_1_plan_packet_of_a_clone(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _plan_files(fx, PARKED, review=True)
    _edit_ssot(fx.clone, _add_meu("MEU-9001", "a10t mine"))
    _add_keys(fx.clone / TCB, {"docs/a10t-mine.md": 2})
    code, lines = _pc(tool, capsys, fx)
    assert code == 0, lines
    written = _written(lines)
    assert sorted(written) == [
        "pc-packet-paths.txt",
        "pc-packet-single.json",
        "pc-packet.json",
    ]
    packet = json.loads(written["pc-packet-single.json"])
    expected = sorted(
        [
            f"{PLAN_DIR}/implementation-plan.md",
            f"{PLAN_DIR}/task.md",
            REVIEW,
            SSOT,
            BUILD_PLAN,
            REGISTRY,
            TCB,
        ]
    )
    assert [entry["path"] for entry in packet["entries"]] == expected
    assert packet["parent"] == fx.parent
    assert packet["plan"] == SLUG
    envelope = json.loads(written["pc-packet.json"])
    assert envelope["schema"] == "commit-batch/1"
    assert envelope["count"] == 1
    assert envelope["packets"] == [packet]
    assert written["pc-packet-paths.txt"].decode("utf-8").splitlines() == expected


def test_f2p_1071_1_clone_extra_path_is_refused(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _plan_files(fx, PARKED, review=True)
    (fx.clone / "tools" / "x.py").write_bytes(b'"""Extra."""\n')
    code, lines = _pc(tool, capsys, fx)
    assert (code, lines) == (1, ["packet_bad:clone_extra:tools/x.py"])
    assert _files(fx.receipts) == []


# ---------------------------------------------------------------- AC-1071.2


def test_f2p_1071_2_draft_plan_needs_the_draft_flag(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _plan_files(fx, DRAFT, review=False)
    code, lines = _pc(tool, capsys, fx)
    assert (code, lines) == (1, [f"packet_bad:missing:{REVIEW}"])
    (fx.clone / REVIEW).parent.mkdir(parents=True, exist_ok=True)
    (fx.clone / REVIEW).write_bytes(b"# Review\n")
    code, lines = _pc(tool, capsys, fx)
    assert (code, lines) == (
        1,
        [f"packet_bad:not_parked:{PLAN_DIR}/implementation-plan.md"],
    )
    assert _files(fx.receipts) == []


def test_f2p_1071_2_draft_flag_skips_parked_and_review(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _plan_files(fx, DRAFT, review=False)
    code, lines = _pc(tool, capsys, fx, "--draft")
    assert code == 0, lines
    packet = json.loads(_written(lines)["pc-packet-single.json"])
    assert [entry["path"] for entry in packet["entries"]] == [
        f"{PLAN_DIR}/implementation-plan.md",
        f"{PLAN_DIR}/task.md",
    ]


# ---------------------------------------------------------------- AC-1071.3


def test_f2p_1071_3_one_packet_of_the_listed_paths(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _set_lines(fx.clone / SHARED, {2: "a10t mine line 2"})
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    (fx.clone / "tools" / "a10t_other.py").write_bytes(b'"""Not listed."""\n')
    code, lines = _one(tool, capsys, fx, [SHARED, "tools/a10t_new.py"], "pk-one")
    assert code == 0, lines
    written = _written(lines)
    assert list(written) == ["pk-one.json"]
    packet = json.loads(written["pk-one.json"])
    assert [entry["path"] for entry in packet["entries"]] == [
        SHARED,
        "tools/a10t_new.py",
    ]
    assert packet["parent"] == fx.parent


def test_f2p_1071_3_unchanged_path_is_refused(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    code, lines = _one(tool, capsys, fx, ["tools/a10t_new.py", SHARED], "pk-one")
    assert (code, lines) == (1, [f"packet_bad:unchanged:{SHARED}"])
    assert _files(fx.receipts) == []


# ---------------------------------------------------------------- AC-1071.4


def test_f2p_1071_4_wrap_writes_a_checked_envelope_in_order(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    (fx.clone / "tests").mkdir()
    (fx.clone / "tests" / "test_a10t.py").write_bytes(b'"""Test."""\n')
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    first = fx.message_file("test(tools): a10t tests\n", "m1.txt")
    second = fx.message_file("feat(tools): a10t tool\n", "m2.txt")
    assert _one(tool, capsys, fx, ["tests/test_a10t.py"], "p1", message=first)[0] == 0
    assert _one(tool, capsys, fx, ["tools/a10t_new.py"], "p2", message=second)[0] == 0
    p1, p2 = fx.receipts / "p1.json", fx.receipts / "p2.json"
    code, lines = _run(
        tool,
        capsys,
        "wrap",
        "--receipts",
        str(fx.receipts),
        "--out",
        "batch",
        str(p1),
        str(p2),
    )
    assert code == 0, lines
    batch = json.loads(_written(lines)["batch.json"])
    assert list(batch) == ["schema", "plan", "branch", "count", "packets"]
    assert (batch["schema"], batch["plan"], batch["branch"], batch["count"]) == (
        "commit-batch/1",
        SLUG,
        "main",
        2,
    )
    assert batch["packets"] == [
        json.loads(p1.read_bytes()),
        json.loads(p2.read_bytes()),
    ]
    parsed, is_batch = cb._read_input(fx.receipts / "batch.json", batch_ok=True)
    assert is_batch and len(parsed) == 2


def test_f2p_1071_4_members_with_two_parents_are_refused(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    (fx.main / "docs" / "other.md").write_bytes(b"other plan\n")
    newer = _commit(fx.main, "a10t other plan")
    (fx.clone / "tests").mkdir()
    (fx.clone / "tests" / "test_a10t.py").write_bytes(b'"""Test."""\n')
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    first = fx.message_file("test(tools): a10t tests\n", "m1.txt")
    second = fx.message_file("feat(tools): a10t tool\n", "m2.txt")
    assert _one(tool, capsys, fx, ["tests/test_a10t.py"], "p1", message=first)[0] == 0
    assert (
        _one(
            tool,
            capsys,
            fx,
            ["tools/a10t_new.py"],
            "p2",
            "--onto",
            newer,
            message=second,
        )[0]
        == 0
    )
    before = _files(fx.receipts)
    code, lines = _run(
        tool,
        capsys,
        "wrap",
        "--receipts",
        str(fx.receipts),
        "--out",
        "batch",
        str(fx.receipts / "p1.json"),
        str(fx.receipts / "p2.json"),
    )
    assert (code, lines) == (1, ["packet_bad:batch:batch_member"])
    assert _files(fx.receipts) == before


def test_f2p_1071_4_usage_error_exits_2(tool: ModuleType) -> None:
    with pytest.raises(SystemExit) as raised:
        tool.main(["wrap", "--receipts", "x"])
    assert raised.value.code == 2


# ---------------------------------------------------------------- AC-1071.5


def test_f2p_1071_5_stored_bytes_and_modes(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    (fx.clone / "docs" / "a10t-crlf.md").write_bytes(b"one\r\ntwo\r\n")
    (fx.clone / SCRIPT).write_bytes(b"#!/bin/sh\necho a10t changed\n")
    code, lines = _one(tool, capsys, fx, ["docs/a10t-crlf.md", SCRIPT], "pk-blobs")
    assert code == 0, lines
    packet = json.loads(_written(lines)["pk-blobs.json"])
    entries = _entries(packet)
    assert _data(entries["docs/a10t-crlf.md"]) == b"one\ntwo\n"
    assert entries["docs/a10t-crlf.md"]["mode"] == "100644"
    assert entries[SCRIPT]["mode"] == "100755"
    assert _data(entries[SCRIPT]) == b"#!/bin/sh\necho a10t changed\n"
    cb._parse_packet(packet)


def test_f2p_1071_5_refused_packet_is_not_written(
    tool: ModuleType,
    repo: Fixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fx = repo
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')

    def refuse(_value: object) -> object:
        raise rp.Refusal("packet_schema", "a10t")

    monkeypatch.setattr(tool.cb, "_parse_packet", refuse)
    code, lines = _one(tool, capsys, fx, ["tools/a10t_new.py"], "pk-bad")
    assert (code, lines) == (1, ["packet_bad:packet:packet_schema"])
    assert _files(fx.receipts) == []


# ---------------------------------------------------------------- AC-1071.6


def test_f2p_1071_6_author_and_signing_identity(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    code, lines = _one(tool, capsys, fx, ["tools/a10t_new.py"], "pk-id")
    assert code == 0, lines
    packet = json.loads(_written(lines)["pk-id.json"])
    assert packet["author"] == {"name": "a10t", "email": NOREPLY}
    _identity, fingerprint = cb._signing_identity(rp._open_repo(fx.main))
    assert packet["signing_fingerprint"] == fingerprint == SIGNING_KEY


@pytest.mark.parametrize("line", [CO_AUTHOR, GENERATED])
def test_f2p_1071_6_ai_trailer_is_refused(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str], line: str
) -> None:
    fx = repo
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    message = fx.message_file(
        f"feat(tools): a10t tool\n\nBody.\n\n{line}\n", "trailer.txt"
    )
    code, lines = _one(
        tool, capsys, fx, ["tools/a10t_new.py"], "pk-tr", message=message
    )
    assert (code, lines) == (1, ["packet_bad:trailer"])
    assert _files(fx.receipts) == []


def test_f2p_1071_6_other_clone_email_is_refused(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _git(fx.clone, "config", "user.email", "a10t@example.invalid")
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    code, lines = _one(tool, capsys, fx, ["tools/a10t_new.py"], "pk-au")
    assert (code, lines) == (1, ["packet_bad:author"])
    assert _files(fx.receipts) == []


# ---------------------------------------------------------------- AC-1071.7

MERGED = [SSOT, BUILD_PLAN, REGISTRY, TCB, SHARED]


def _mine(fx: Fixture) -> None:
    _edit_ssot(fx.clone, _add_meu("MEU-9001", "a10t mine"))
    _add_keys(fx.clone / TCB, {"docs/a10t-mine.md": 2})
    _set_lines(fx.clone / SHARED, {2: "a10t mine line 2"})


def test_f2p_1071_7_onto_merges_the_other_plan(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _mine(fx)
    _edit_ssot(fx.main, _add_meu("MEU-9002", "a10t theirs"))
    _add_keys(fx.main / TCB, {"docs/a10t-theirs.md": 3})
    _set_lines(fx.main / SHARED, {8: "a10t theirs line 8"})
    newer = _commit(fx.main, "a10t other plan")
    code, lines = _one(tool, capsys, fx, MERGED, "pk-onto", "--onto", newer)
    assert code == 0, lines
    packet = json.loads(_written(lines)["pk-onto.json"])
    assert packet["parent"] == newer
    entries = _entries(packet)
    data = yaml.safe_load(_data(entries[SSOT]).decode("utf-8"))
    model.validate_strict(data)
    keys = [meu["row_key"] for meu in data["meus"]]
    assert "MEU-9001" in keys and "MEU-9002" in keys
    assert _data(entries[SSOT]) == model.canonical_bytes(data)
    build_plan = _data(entries[BUILD_PLAN]).decode("utf-8")
    summary = render.render_summary(data)
    assert "**Total**" in summary
    assert render.replace_region(build_plan, "summary", summary) == build_plan
    assert (
        render.replace_region(
            build_plan, "phase-tracker", render.render_phase_tracker(data)
        )
        == build_plan
    )
    registry = _data(entries[REGISTRY]).decode("utf-8")
    block = render.render_registry_block(data)
    assert "MEU-9001" in block and "MEU-9002" in block
    assert render.replace_region(registry, "registry", block) == registry
    assert json.loads(_data(entries[TCB])) == {
        "docs/base.md": 1,
        "docs/a10t-mine.md": 2,
        "docs/a10t-theirs.md": 3,
    }
    shared = _data(entries[SHARED]).decode("utf-8").splitlines()
    assert shared[1] == "a10t mine line 2"
    assert shared[7] == "a10t theirs line 8"


@pytest.mark.parametrize(
    ("rel", "theirs"),
    [
        (SSOT, "entry"),
        (SHARED, "line"),
    ],
)
def test_f2p_1071_7_change_on_both_sides_is_refused(
    tool: ModuleType,
    repo: Fixture,
    capsys: pytest.CaptureFixture[str],
    rel: str,
    theirs: str,
) -> None:
    fx = repo
    _edit_ssot(fx.clone, _describe("MEU-1", "a10t mine text"))
    _set_lines(fx.clone / SHARED, {2: "a10t mine line 2"})
    if theirs == "entry":
        _edit_ssot(fx.main, _describe("MEU-1", "a10t theirs text"))
    else:
        _set_lines(fx.main / SHARED, {2: "a10t theirs line 2"})
    newer = _commit(fx.main, "a10t other plan")
    code, lines = _one(
        tool, capsys, fx, [SSOT, REGISTRY, SHARED], "pk-x", "--onto", newer
    )
    assert (code, lines) == (1, [f"packet_bad:own_merge_conflict:{rel}"])
    assert _files(fx.receipts) == []


# ---------------------------------------------------------------- AC-1071.9


def test_f2p_1071_9_each_verb_writes_into_receipts_only(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _plan_files(fx, PARKED, review=True)
    _edit_ssot(fx.clone, _add_meu("MEU-9001", "a10t mine"))
    _add_keys(fx.clone / TCB, {"docs/a10t-mine.md": 2})
    _edit_ssot(fx.main, _add_meu("MEU-9002", "a10t theirs"))
    _add_keys(fx.main / TCB, {"docs/a10t-theirs.md": 3})
    newer = _commit(fx.main, "a10t other plan")
    before = _snapshot(fx.clone)
    assert _one(tool, capsys, fx, [SHARED], "pk-none")[0] == 1  # unchanged
    assert _pc(tool, capsys, fx, "--onto", newer)[0] == 0
    assert _one(tool, capsys, fx, [TCB], "pk-one", "--onto", newer)[0] == 0
    code, _lines = _run(
        tool,
        capsys,
        "wrap",
        "--receipts",
        str(fx.receipts),
        "--out",
        "batch",
        str(fx.receipts / "pk-one.json"),
    )
    assert code == 0
    assert _snapshot(fx.clone) == before
    assert _files(fx.receipts) == [
        "batch.json",
        "pc-packet-paths.txt",
        "pc-packet-single.json",
        "pc-packet.json",
        "pk-one.json",
    ]


def test_p2p_1071_9_snapshot_sees_a_changed_clone_file(repo: Fixture) -> None:
    before = _snapshot(repo.clone)
    _set_lines(repo.clone / SHARED, {3: "a10t changed by a run"})
    assert _snapshot(repo.clone) != before


# ---------------------------------------------------------------- review round 1


def _pending(row_key: str) -> Callable[[dict[str, Any]], None]:
    def change(data: dict[str, Any]) -> None:
        row = next(meu for meu in data["meus"] if meu["row_key"] == row_key)
        row["status"] = "pending"
        row["status_labels"] = {"registry": "⬜ pending", "build_plan": "⬜"}

    return change


def test_r1_1071_7_equal_rendered_sides_render_from_the_merged_ssot(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """R1-F1: both sides render equal BUILD_PLAN bytes; the packet renders the merged SSOT."""
    fx = repo
    _edit_ssot(fx.clone, _pending("MEU-238"))
    _edit_ssot(fx.main, _pending("MEU-238-edge-liquidity"))
    assert (fx.main / BUILD_PLAN).read_bytes() == (fx.clone / BUILD_PLAN).read_bytes()
    newer = _commit(fx.main, "a10t peer status change")
    code, lines = _one(
        tool, capsys, fx, [SSOT, BUILD_PLAN, REGISTRY], "pk-equal", "--onto", newer
    )
    assert code == 0, lines
    entries = _entries(json.loads(_written(lines)["pk-equal.json"]))
    data = yaml.safe_load(_data(entries[SSOT]))
    changed = {"MEU-238", "MEU-238-edge-liquidity"}
    assert all(
        m["status"] == "pending" for m in data["meus"] if m["row_key"] in changed
    )
    doc = _data(entries[BUILD_PLAN]).decode("utf-8")
    expected = render.replace_region(doc, "summary", render.render_summary(data))
    expected = render.replace_region(
        expected, "phase-tracker", render.render_phase_tracker(data)
    )
    assert doc == expected, "BUILD_PLAN regions do not match the merged SSOT"


@pytest.mark.parametrize("case", ["author", "trailer"])
def test_r1_1071_6_wrap_refuses_a_member_with_a_wrong_identity(
    tool: ModuleType, repo: Fixture, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """R1-F2: ``wrap`` applies the PK_IDENTITY author and trailer rules to each member."""
    fx = repo
    (fx.clone / "tools" / "a10t_new.py").write_bytes(b'"""New."""\n')
    assert _one(tool, capsys, fx, ["tools/a10t_new.py"], "p1")[0] == 0
    member = fx.receipts / "p1.json"
    packet = json.loads(member.read_bytes())
    if case == "author":
        packet["author"] = {"name": "a10t", "email": "a10t@example.invalid"}
    else:
        packet["message"] = f"{packet['message'].rstrip()}\n\n{GENERATED}\n"
    cb._parse_packet(packet)
    member.write_text(json.dumps(packet), encoding="utf-8")
    before = _files(fx.receipts)
    code, lines = _run(
        tool,
        capsys,
        "wrap",
        "--receipts",
        str(fx.receipts),
        "--out",
        "batch",
        str(member),
    )
    assert (code, lines) == (1, [f"packet_bad:{case}"])
    assert _files(fx.receipts) == before
