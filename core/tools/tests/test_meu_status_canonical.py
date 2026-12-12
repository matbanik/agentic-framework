"""Tests for MEU-1086 CANON_BYTES and CANON_CHECK: the SSOT canonical-bytes gate.

``model.canonical_bytes`` gives the bytes ``model.save`` writes, and
``tools/meu_status.py render --check`` runs ``check_canonical`` after ``check_drift``:
an SSOT that is not byte-for-byte the ``model.save`` form fails with
``ssot_not_canonical: <path>``.

Every test works on files under ``tmp_path``. Only AC-1086.7 reads the real SSOT,
and it never writes it.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from tools.meu_status import model
from tools.meu_status import render as render_mod
from tools.meu_status.render import (
    _begin,
    _end,
    render_phase_tracker,
    render_registry_block,
    render_summary,
)

# The CLI script tools/meu_status.py shares its name with the package; load it by path.
_CLI_PATH = Path(__file__).parent.parent.parent / "tools" / "meu_status.py"
_spec = importlib.util.spec_from_file_location("meu_status_cli_1086", _CLI_PATH)
assert _spec is not None, f"Could not load spec for {_CLI_PATH}"
assert _spec.loader is not None, "ModuleSpec has no loader"
cli: ModuleType = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

GOLDEN_FIXTURE = Path(__file__).parent / "fixtures" / "golden_meu_status.yaml"
REAL_SSOT = model.DEFAULT_SSOT_PATH

# An unquoted plain scalar that holds a space: "  key: word word".
_PLAIN_LINE = re.compile(
    r"^(?P<indent> *)(?P<key>[a-z_]+): (?P<value>[A-Za-z][^'\"#:]* [^'\"#:]*)$"
)


def _write_docs(build_plan: Path, registry: Path, data: dict[str, Any]) -> None:
    """Write a BUILD_PLAN.md and a meu-registry.md whose AUTOGEN regions match ``data``."""
    build_plan.write_text(
        "# Build plan\n\n"
        f"{_begin('phase-tracker')}\n{render_phase_tracker(data)}\n{_end('phase-tracker')}\n\n"
        f"{_begin('summary')}\n{render_summary(data)}\n{_end('summary')}\n",
        encoding="utf-8",
        newline="\n",
    )
    registry.write_text(
        "# Registry\n\n"
        f"{_begin('registry')}\n{render_registry_block(data)}\n{_end('registry')}\n",
        encoding="utf-8",
        newline="\n",
    )


def _hand_wrap(text: str) -> str:
    """Wrap the first plain two-word scalar onto a continuation line.

    The YAML data stays the same; only the bytes leave the ``model.save`` form.
    """
    lines = text.split("\n")
    for index, line in enumerate(lines):
        match = _PLAIN_LINE.match(line)
        if match is None:
            continue
        head, _, tail = match.group("value").rpartition(" ")
        indent = match.group("indent")
        lines[index] = f"{indent}{match.group('key')}: {head}"
        lines.insert(index + 1, f"{indent}  {tail}")
        return "\n".join(lines)
    raise AssertionError("no plain two-word scalar to wrap in the saved SSOT")


class _Env:
    """A tmp SSOT with in-sync docs, wired in place of the live paths."""

    def __init__(self, root: Path) -> None:
        self.ssot = root / "meu-status.yaml"
        self.build_plan = root / "BUILD_PLAN.md"
        self.registry = root / "meu-registry.md"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Env:
    """Save the golden fixture with model.save into tmp_path and point both checks at it."""
    paths = _Env(tmp_path)
    data = model.load(GOLDEN_FIXTURE)
    model.save(data, paths.ssot)
    _write_docs(paths.build_plan, paths.registry, model.load(paths.ssot))
    monkeypatch.setattr(model, "DEFAULT_SSOT_PATH", paths.ssot)
    monkeypatch.setattr(render_mod, "BUILD_PLAN_PATH", paths.build_plan)
    monkeypatch.setattr(render_mod, "REGISTRY_PATH", paths.registry)
    return paths


def _render_check() -> int:
    """Run ``render --check`` through the CLI parser and handler."""
    args = cli.build_parser().parse_args(["render", "--check"])
    return int(cli.cmd_render(args))


def _wrap_file(path: Path) -> None:
    """Rewrite ``path`` hand-wrapped; assert that the YAML data did not change."""
    saved = path.read_text(encoding="utf-8")
    wrapped = _hand_wrap(saved)
    assert wrapped != saved
    assert yaml.safe_load(wrapped) == yaml.safe_load(saved)
    path.write_bytes(wrapped.encode("utf-8"))


# ─── AC-1086.6: render --check refuses a non-canonical SSOT ──────────────


# ─── AC-1086.7: canonical_bytes is the save form ─────────────────────────


@pytest.mark.unit
def test_f2p_1086_18(tmp_path: Path) -> None:
    """AC-1086.7: canonical_bytes equals the bytes model.save writes for the golden fixture."""
    canonical_bytes = getattr(model, "canonical_bytes")
    data = model.load(GOLDEN_FIXTURE)
    target = tmp_path / "saved.yaml"
    model.save(data, target)
    expected = canonical_bytes(data)
    assert isinstance(expected, bytes)
    assert expected == target.read_bytes()
    assert b"\r" not in expected


@pytest.mark.unit
def test_f2p_1086_19() -> None:
    """AC-1086.7: canonical_bytes keeps the save options: modeline, width 200, unicode, order, block."""
    canonical_bytes = getattr(model, "canonical_bytes")
    long_value = "word " * 30 + "end"
    data: dict[str, Any] = {
        "zeta": 1,
        "long": long_value,
        "mark": "✅ approved",
        "alpha": {"items": [1, 2]},
    }
    text = canonical_bytes(data).decode("utf-8")
    lines = text.split("\n")
    assert lines[0] == model.SSOT_MODELINE.rstrip("\n")
    assert lines[0] == (
        "# yaml-language-server: $schema=../../tools/meu_status/meu-status.schema.json"
    )
    assert f"long: {long_value}" in lines
    assert "mark: ✅ approved" in lines
    assert [line.split(":")[0] for line in lines[1:] if line and line[0].isalpha()] == [
        "zeta",
        "long",
        "mark",
        "alpha",
    ]
    assert "alpha:\n  items:\n  - 1\n  - 2\n" in text
    assert text.endswith("\n") and "\r" not in text
    assert yaml.safe_load(text) == data
    with pytest.raises(TypeError):
        canonical_bytes(["not", "a", "dict"])


# ─── AC-1086.8: both checks run and both print ───────────────────────────
