"""Tests for the packet author of ``tools/plan_packet.py`` (AC-1187.9).

The author of a packet is ``user.name`` and ``user.email`` of the scratch clone, each read
with ``commit_batch._git_config``; the email must be a noreply address and the name must not
be empty, else ``packet_bad:author``. The signing fingerprint comes from the main repository,
so the clone needs no ``user.signingkey``. Each test makes a fixture main repository and a
scratch clone under ``tmp_path``; the git global config is a fixture file and the system
config is off. The tool runs in-process.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools import plan_packet

SLUG = "2026-12-08-a10t-fixture"
CLONE_NAME = "a10t"
CLONE_EMAIL = "1+a10t@users.noreply.github.com"
MAIN_NAME = "a10t-main"
MAIN_EMAIL = "a10t@example.invalid"
SIGNING_KEY = "a10t-signing-key"
NEW_FILE = "tools/a10t_new.py"
OK_RE = re.compile(r"^packet_ok (\S+) sha256=([0-9a-f]{64})$")


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=True
    )
    return done.stdout.decode("utf-8").strip()


@dataclass
class Fixture:
    """The fixture main repository, its scratch clone and the input and output folders."""

    main: Path
    clone: Path
    receipts: Path
    inputs: Path


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    config = tmp_path / "a10t-gitconfig"
    config.write_text(
        "[core]\n\tautocrlf = false\n\teol = lf\n[init]\n\tdefaultBranch = main\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    main = tmp_path / "main"
    main.mkdir()
    _git(tmp_path, "init", "-q", str(main))
    for key, value in (
        ("user.name", MAIN_NAME),
        ("user.email", MAIN_EMAIL),
        ("user.signingkey", SIGNING_KEY),
        ("gpg.format", "openpgp"),
        ("commit.gpgsign", "false"),
    ):
        _git(main, "config", key, value)
    (main / "tools").mkdir()
    (main / "tools" / "base.py").write_bytes(b'"""Base."""\n')
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "--no-verify", "-m", "a10t base")
    parent = _git(main, "rev-parse", "HEAD")
    clone = tmp_path / "clones" / "a10t"
    _git(tmp_path, "clone", "-q", "--shared", "--no-checkout", str(main), str(clone))
    _git(clone, "checkout", "-q", "--detach", parent)
    _git(clone, "config", "user.name", CLONE_NAME)
    _git(clone, "config", "user.email", CLONE_EMAIL)
    (clone / ".git" / "scratch-clone.json").write_text(
        json.dumps({"schema": "scratch-clone/1", "parent": parent, "main": str(main)}),
        encoding="utf-8",
    )
    (clone / NEW_FILE).write_bytes(b'"""New."""\n')
    inputs = tmp_path / "a10t-inputs"
    inputs.mkdir()
    (inputs / "message.txt").write_bytes(
        b"docs(plan): a10t fixture plan\n\nThe fixture body.\n"
    )
    (inputs / "paths.txt").write_bytes(f"{NEW_FILE}\n".encode())
    return Fixture(
        main=main, clone=clone, receipts=tmp_path / "a10t-receipts", inputs=inputs
    )


def _one(fx: Fixture, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    code = plan_packet.main(
        [
            "one",
            "--clone",
            str(fx.clone),
            "--plan",
            SLUG,
            "--receipts",
            str(fx.receipts),
            "--paths-from",
            str(fx.inputs / "paths.txt"),
            "--message-file",
            str(fx.inputs / "message.txt"),
            "--out",
            "pk-author",
        ]
    )
    return code, capsys.readouterr().out.splitlines()


def _files(path: Path) -> list[str]:
    if not path.exists():
        return []
    return sorted(item.relative_to(path).as_posix() for item in path.rglob("*"))


def test_f2p_1187_9_author_is_the_clone_identity(
    repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    assert _git(fx.clone, "config", "--local", "--get-all", "user.name") == CLONE_NAME
    done = subprocess.run(
        ["git", "-C", str(fx.clone), "config", "--get", "user.signingkey"],
        capture_output=True,
        check=False,
    )
    assert done.returncode == 1, "the clone must have no user.signingkey"
    code, lines = _one(fx, capsys)
    assert code == 0, lines
    assert len(lines) == 1
    match = OK_RE.match(lines[0])
    assert match is not None, lines
    packet = json.loads(Path(match.group(1)).read_bytes())
    assert packet["author"] == {"name": CLONE_NAME, "email": CLONE_EMAIL}
    assert packet["signing_fingerprint"] == SIGNING_KEY


def test_f2p_1187_9_empty_clone_name_is_refused(
    repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _git(fx.clone, "config", "user.name", "")
    code, lines = _one(fx, capsys)
    assert (code, lines) == (1, ["packet_bad:author"])
    assert _files(fx.receipts) == []


def test_f2p_1187_9_clone_email_that_is_not_noreply_is_refused(
    repo: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = repo
    _git(fx.clone, "config", "user.email", MAIN_EMAIL)
    code, lines = _one(fx, capsys)
    assert (code, lines) == (1, ["packet_bad:author"])
    assert _files(fx.receipts) == []
